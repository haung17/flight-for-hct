"""Quota-limited Google Flights search and booking evidence via SerpAPI."""
import datetime as dt
import math
import os
import re
import urllib.parse

from runtime import ServiceError, load_json, save_json, request_json
from verification import booking_quote
from check_history import CheckHistory
from destination_search import BAG_AIRLINES, DestinationQueue, label_fare, fare_identity, read_rotation, route_slot, coverage, BY_CODE, STATUS_TEXT

NO_RESULTS = re.compile(r"Google(?: Flights)? hasn't returned any results for this query\.?")

CITY_AIRPORTS = {'TYO': ['NRT', 'HND'], 'OSA': ['KIX', 'ITM'], 'SPK': ['CTS', 'OKD'],
                 'SEL': ['ICN', 'GMP'], 'BKK': ['BKK', 'DMK'], 'JKT': ['CGK', 'HLP'],
                 'NYC': ['JFK', 'EWR', 'LGA'], 'CHI': ['ORD', 'MDW'], 'YTO': ['YYZ', 'YTZ'],
                 'LON': ['LHR', 'LGW', 'STN', 'LTN', 'LCY', 'SEN'], 'PAR': ['CDG', 'ORY'],
                 'MIL': ['MXP', 'LIN', 'BGY'], 'ROM': ['FCO', 'CIA']}


class QuotaError(ServiceError):
    pass


class Provider:
    def __init__(self, directory, config, request=request_json):
        self.directory, self.config, self.request = directory, config, request
        self.key = os.environ.get('SERPAPI_KEY', '').strip()
        if not self.key:
            raise ServiceError('缺少 SERPAPI_KEY；已停止未驗證票價推播')
        self.now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
        self.day = self.now.date().isoformat()
        self.path = directory / 'verification_budget.json'
        self.ledger = load_json(self.path, {})
        self.used, self.flights = 0, []
        self.account = self.request('https://serpapi.com/account.json?' + urllib.parse.urlencode({'api_key': self.key}), attempts=1)
        account = self.account
        if not isinstance(account, dict) or type(account.get('plan_monthly_price')) not in (int, float) or account['plan_monthly_price'] != 0:
            raise ServiceError('無法確認 SerpAPI 免費方案，已停止查詢；不會更改帳務方案')
        for key in ('total_searches_left', 'this_month_usage', 'searches_per_month'):
            if type(account.get(key)) is not int or account[key] < 0:
                raise ServiceError('SerpAPI 額度資料不完整，已停止查詢')
        cycle = str(account.get('plan_renewal_date', ''))
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', cycle):
            raise ServiceError('SerpAPI 額度重置日期不明，已停止查詢')
        if self.ledger.get('cycle') != cycle:
            self.ledger = {'cycle': cycle, 'used': 0, 'days': {}}
        if type(self.ledger.get('used')) is not int or not isinstance(self.ledger.get('days'), dict):
            raise ServiceError('查詢額度紀錄無法驗證，已保留原檔')
        if self.ledger['used'] < 0 or any(not re.fullmatch(r'\d{4}-\d{2}-\d{2}', k)
                or type(v) is not int or v < 0 for k, v in self.ledger['days'].items()):
            raise ServiceError('查詢額度紀錄無法驗證，已保留原檔')
        self.ledger['used'] = max(self.ledger['used'], account['this_month_usage'])
        self.server_left = account['total_searches_left']

    def available(self):
        return max(0, min(self.config['run_limit'] - self.used,
                          self.config['day_limit'] - self.ledger['days'].get(self.day, 0),
                          self.config['month_limit'] - self.ledger['used'], self.server_left - 10))

    def search(self, params):
        if self.available() < 1:
            raise QuotaError('免費查詢預算已達上限，保留未驗證狀態')
        # Charge conservatively BEFORE the request, including timeout/failure. No retries.
        self.used += 1
        self.server_left -= 1
        self.ledger['used'] += 1
        self.ledger['days'][self.day] = self.ledger['days'].get(self.day, 0) + 1
        save_json(self.path, self.ledger)
        query = {**params, 'engine': 'google_flights', 'api_key': self.key, 'no_cache': 'true'}
        payload = self.request('https://serpapi.com/search.json?' + urllib.parse.urlencode(query), attempts=1, timeout=60)
        # A completed search without flights is an answer about this route, not an outage.
        if (isinstance(payload, dict) and isinstance(payload.get('error'), str) and NO_RESULTS.fullmatch(payload['error'])
                and isinstance(payload.get('search_metadata'), dict) and payload['search_metadata'].get('status') == 'Success'):
            return {'search_metadata': payload['search_metadata']}
        if (not isinstance(payload, dict) or payload.get('error')
                or not isinstance(payload.get('search_metadata'), dict)
                or payload['search_metadata'].get('status') != 'Success'):
            raise ServiceError('SerpAPI 查價失敗或結果未完成（已隱藏回應內容）')
        return payload

    def verify(self, candidate):
        self.flights = []
        airports = candidate.get('search_airports') or CITY_AIRPORTS.get(candidate['dest_airport'], [candidate['dest_airport']])
        params = {'departure_id': candidate['origin_airport'], 'arrival_id': ','.join(airports),
                  'outbound_date': candidate['depart'], 'return_date': candidate['return'],
                  'type': 1, 'travel_class': 1, 'adults': 1, 'children': 0,
                  'currency': 'TWD', 'hl': 'en', 'gl': 'tw', 'stops': 1}
        def choices(payload, token):
            groups = [payload.get('best_flights', []), payload.get('other_flights', [])]
            if any(not isinstance(g, list) for g in groups):
                raise ServiceError('SerpAPI 航班欄位格式不符，已停止此組查核')
            rows = groups[0] + groups[1]
            return sorted((r for r in rows if isinstance(r, dict) and r.get(token)
                           and type(r.get('price')) in (int, float) and r['price'] > 0
                           and isinstance(r.get('flights'), list) and len(r['flights']) == 1
                           and isinstance(r['flights'][0], dict)), key=lambda r: r['price'])
        outbound = choices(self.search(params), 'departure_token')
        if not outbound:
            return None, 'no-outbound-results'
        # Rotate flight selections on later visits; cheapest basic fare cannot starve all others.
        index = candidate.get('_visit', 0)
        preferred = candidate.get('_preferred_flights', [])
        def number(option):
            return str(option['flights'][0].get('flight_number') or '')
        # The list only decides which flight is checked first; its booking option must still prove the bag.
        first = candidate.get('_first', BAG_AIRLINES)
        outbound.sort(key=lambda o: number(o)[:2] not in first)
        outgoing = next((o for o in outbound if preferred and number(o) == preferred[0]), outbound[index % len(outbound)])
        self.flights.append(number(outgoing))
        returning = choices(self.search({**params, 'departure_token': outgoing['departure_token']}), 'booking_token')
        # Cities with several airports can offer returns from another one; those never qualify.
        landed = outgoing['flights'][0].get('arrival_airport', {}).get('id')
        returning = [o for o in returning if not landed
                     or o['flights'][0].get('departure_airport', {}).get('id') in (None, landed)]
        if not returning:
            return None, 'no-return-results'
        same = [o for o in returning if number(o)[:2] == number(outgoing)[:2]]
        if not same:
            return None, 'no-same-airline-return'
        incoming = next((o for o in same if len(preferred) == 2 and number(o) == preferred[1]), same[index % len(same)])
        self.flights.append(number(incoming))
        booking = self.search({**params, 'booking_token': incoming['booking_token']})
        return booking_quote(booking, candidate, set(airports))


def verify_candidates(fares, directory, config, lows=None, bag_lows=None):
    audit_path = directory / 'verification_audit.json'
    previous = load_json(audit_path, {})
    visits = previous.get('visits', {})
    watchlist = previous.get('watchlist', {})
    def valid_key(key):
        return isinstance(key, str) and bool(re.fullmatch(r'(?:TPE|RMQ)\|[A-Z]{3}\|\d{4}-\d{2}-\d{2}\|\d{4}-\d{2}-\d{2}', key))
    if (not isinstance(visits, dict) or not isinstance(watchlist, dict)
            or any(not valid_key(k) or not isinstance(v, dict) or type(v.get('count')) is not int
                   or v['count'] < 0 or not isinstance(v.get('at'), str) for k,v in visits.items())
            or any(not valid_key(k) or not isinstance(v, dict) or type(v.get('price')) not in (int,float)
                   or not math.isfinite(v['price']) or v['price'] <= 0 or not isinstance(v.get('flights'), list)
                   or len(v['flights']) != 2 or not all(isinstance(x,str) for x in v['flights']) for k,v in watchlist.items())):
        raise ServiceError('查核輪替紀錄結構不符，已保留原檔')
    records, verified, failures = [], [], 0
    unique = {}
    def priority(f):
        return (f.get('candidate_kind') != 'cache', f['price'] if type(f.get('price')) in (int,float) else math.inf)
    for fare in fares:
        f = fare if 'destination_group' in fare else label_fare(fare)
        if f['origin_airport'] in {'TPE','RMQ'}:
            # A cheaper airline on the same dates must not hide one whose fares include a bag.
            key = (fare_identity(f), f.get('airline') in BAG_AIRLINES)
            if key not in unique or priority(f) < priority(unique[key]):
                unique[key] = f
    if 'watchlist' not in previous:
        try:
            for quote in previous.get('quotes', []):
                key = fare_identity(quote)
                if (key, True) in unique or (key, False) in unique:
                    watchlist[key] = {'price': quote['price'], 'at': quote['verification']['checked_at'],
                                      'flights': [s['flight_number'] for s in quote['verification']['itinerary']]}
        except (KeyError, TypeError, ValueError):
            raise ServiceError('舊版查核紀錄無法轉為監控清單，已保留原檔') from None
    plans = list(unique.values())
    # A damaged file must stop the run before the first request.
    rotation = read_rotation(previous)
    provider = Provider(directory, config)
    queue = DestinationQueue(plans, {'rotation':rotation, 'watchlist':watchlist}, CheckHistory(visits, config, provider.day))
    queue.prioritize(lows or {}, config, bag_lows)
    while queue.remaining and provider.available() >= 3:
        candidate = queue.choose()
        tier, lowest = candidate.pop('_tier'), candidate.pop('_lowest')
        key = fare_identity(candidate)
        old = visits.get(key, {})
        # A later visit on the same day must not hand back the daily jump allowance.
        spent = 'jump' if old.get('day') == provider.day and old.get('tier') == 'jump' else tier
        stamp = dt.datetime.now(dt.timezone.utc).isoformat()
        visits[key] = {'at': stamp, 'day':provider.day, 'count':old.get('count',0)+1, 'tier':spent,
                       'slot':route_slot(candidate), 'passed':False, 'answered':False, **lowest}
        # Rotation and visit progress survive a timeout or interrupted request.
        save_json(audit_path, {'visits':visits, 'watchlist':watchlist, 'rotation':queue.rotation})
        try:
            # A jump checks the airline whose price caused it, even if another flight is next in turn on these dates.
            turn = {'_first':{candidate.get('airline')}} if tier == 'jump' else {
                '_first':BAG_AIRLINES, '_visit':old.get('count',0), '_preferred_flights':watchlist.get(key, {}).get('flights', [])}
            quote, reason = provider.verify({**candidate, **turn})
            visits[key]['answered'] = True
        except ServiceError as exc:
            quote, reason = None, str(exc)
            failures += 1
        records.append({'candidate':key, 'at':stamp, 'status':reason, 'status_text':STATUS_TEXT.get(reason,reason),
                        'group':candidate['destination_group'], 'city':candidate['destination_city'],
                        'city_name':candidate['destination_label'], 'origin':candidate['origin_airport'],
                        'kind':candidate['candidate_kind'], 'tier':tier, 'flights':provider.flights})
        if quote:
            quote = {k:v for k,v in quote.items() if not k.startswith('_')}
            verified.append(quote)
            visits[key]['passed'] = True
            watchlist[fare_identity(quote)] = {'price':quote['price'], 'at':stamp, 'slot':route_slot(candidate),
                              'flights':[s['flight_number'] for s in quote['verification']['itinerary']]}
    # Retain a monitor for EACH city/origin, without giving it priority over other cities.
    keep = {}
    for key,value in watchlist.items():
        if key.split('|')[2] < provider.day:
            continue
        airport = key.split('|')[1]
        city = BY_CODE.get(airport,{}).get('id',airport)
        slot = key.split('|')[0]+'|'+city
        if slot not in keep or value['price'] < keep[slot][1]['price']:
            keep[slot] = (key,value)
    watchlist = dict(keep.values())
    # Visits for past departures do not affect future rotation; prune them.
    visits = {k:v for k,v in visits.items() if k.split('|')[2] >= provider.day}
    audit = {'at':dt.datetime.now(dt.timezone.utc).isoformat(), 'visits':visits,
             'candidate_count':len(plans), 'cache_candidates':sum(p['candidate_kind']=='cache' for p in plans),
             'attempted':len(records), 'verified':len(verified), 'queries':provider.used,
             'remaining_run_budget':provider.available(), 'failed':failures, 'quotes':verified,
             'watchlist':watchlist, 'rotation':queue.rotation, 'groups':coverage(plans,records),
             'unverified_candidates':len(plans)-len(verified), 'records':records,
             'skip_reason':'不足完整三次查核額度，保留待查計畫' if not records and plans else '',
             'coverage':'疑似破紀錄優先、核心城市次之，其餘依群組與城市輪替；搜尋計畫沒有票價，未核對不推票'}
    save_json(audit_path,audit)
    return verified,audit
