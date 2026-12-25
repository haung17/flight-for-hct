"""Destination coverage, unpriced query plans, and persistent fair selection."""
import datetime as dt
import math
from pathlib import Path
import re

from runtime import ServiceError, load_json

DESTINATIONS = load_json(Path(__file__).with_name('destinations.json'), {})
GROUPS = DESTINATIONS['groups']
FALLBACK_GROUP = DESTINATIONS.get('fallback_group', 'OTHER')
CITIES = DESTINATIONS['cities']
BAG_AIRLINES = set(load_json(Path(__file__).with_name('baggage_rules.json'), {})['airlines'])
AIRPORT_NAMES = DESTINATIONS.get('airport_names',{})
BY_CODE = {code: city for city in CITIES for code in [city['id'], *city['airports']]}
STATUS_TEXT = {'verified':'已核對含雙向托運', 'no-outbound-results':'這組日期未取得直飛去程',
               'no-return-results':'這組日期未取得直飛回程', 'no-same-airline-return':'找不到同航空的直飛回程，已提早停止',
               'mixed-airlines':'去回程不同航空，無法確認雙向托運',
               'itinerary-unconfirmed':'去回航班或機場無法核對',
               'currency-or-passengers-unconfirmed':'幣別或旅客數無法核對',
               'booking-context-missing':'缺少可核對的訂票行程連結',
               'no-option-with-included-checked-bag':'未找到明確含雙向托運的訂票選項',
               'stale-source-response':'來源報價時間過舊', 'source-time-unconfirmed':'來源報價時間不明',
               'invalid-source-schema':'來源資料格式不完整'}


def group_of(country, city=None):
    group = (city or {}).get('group', country)
    return group if group in GROUPS else FALLBACK_GROUP


def validate_catalog(config):
    seen = set()
    if (not isinstance(GROUPS, dict) or not GROUPS or FALLBACK_GROUP not in GROUPS
            or any(not re.fullmatch(r'[A-Z]{2,10}', k) or not isinstance(v, str) or not v for k, v in GROUPS.items())):
        raise ServiceError('目的地群組設定不可為空，且須包含 fallback_group')
    for city in CITIES:
        if 'group' in city and city['group'] not in GROUPS:
            raise ServiceError('目的地城市指定了不存在的群組')
        if (not re.fullmatch(r'[A-Z]{3}', city.get('id', '')) or not city.get('name')
                or not re.fullmatch(r'[A-Z]{2}',city.get('country','')) or city.get('country')=='TW'
                or city.get('region') not in config['regions']
                or not isinstance(city.get('airports'), list) or not city['airports']):
            raise ServiceError('目的地城市設定不完整')
        for code in set([city['id'], *city['airports']]):
            if not re.fullmatch(r'[A-Z]{3}', code) or code in seen or code in {'TPE','RMQ','TSA','KHH','ITM','OKD'}:
                raise ServiceError('目的地城市／機場代碼重複或不支援')
            seen.add(code)


def label_fare(fare):
    city = BY_CODE.get(fare['dest_airport']) or BY_CODE.get(fare['dest'])
    nation = city['country'] if city else fare.get('country_code', '')
    return {**fare, 'destination_group': group_of(nation, city),
            'destination_city': city['id'] if city else fare['dest'],
            'destination_label': city['name'] if city else fare.get('destination_label',fare['dest']),
            # Search all configured airports in the same city; the quote must
            # subsequently identify the actual airport and use it both ways.
            'search_airports': city['airports'] if city else [fare['dest_airport']],
            'candidate_kind': fare.get('candidate_kind', 'cache')}


def route_slot(fare):
    return fare['origin_airport'] + '|' + fare['destination_city']


def fare_identity(fare):
    return '|'.join(fare[k] for k in ('origin_airport','dest_airport','depart','return'))


def slot_of(identity, saved=None):
    """Route slot of a saved identity: airports of one city share a slot.

    Cities outside the catalog can only be resolved from the slot stored with the record."""
    if saved and saved.get('slot'):
        return saved['slot']
    origin, airport = identity.split('|')[:2]
    return origin+'|'+BY_CODE.get(airport, {}).get('id', airport)


def visited_routes(visits, day):
    return {slot_of(key, visit) for key, visit in visits.items() if visit.get('day') == day}


def trip_of(identity, saved):
    """City and dates. One search covers every airport of a city, so another airport is not another trip."""
    return (slot_of(identity, saved), *identity.split('|')[2:])


def checked_within(visit, day, days):
    return visit.get('day', '') > (dt.date.fromisoformat(day)-dt.timedelta(days=days)).isoformat()


def is_resting(visit, day, settings):
    # Files saved before results were recorded have no 'passed'; at worst such a city is checked once too often.
    return checked_within(visit, day, settings.get('core_recheck_days', 7) if visit.get('passed') else settings.get('core_retry_days', 2))


def price_kind(fare):
    # An airline that includes a bag costs more, so it is compared with its own kind.
    return 'bag_low' if fare.get('airline') in BAG_AIRLINES else 'low'


def read_rotation(previous):
    rotation = previous.get('rotation', {'groups': {}, 'cities': {}, 'routes': {}, 'origins': {}})
    if not isinstance(rotation, dict) or set(rotation) != {'groups','cities','routes','origins'}:
        raise ServiceError('目的地輪替紀錄格式錯誤，已保留原檔')
    for bucket in rotation.values():
        if not isinstance(bucket, dict) or any(not isinstance(k,str) or type(v) is not int or v < 0 for k,v in bucket.items()):
            raise ServiceError('目的地輪替計數錯誤，已保留原檔')
    return rotation


def build_search_plans(fares, config, today, trip_check, previous=None):
    """A probe has price=None. It is a search request, never an available ticket."""
    previous = previous or {}
    rotation = read_rotation(previous)
    # Cache-only origins feed the price board; they never become SerpAPI plans.
    plans = [label_fare(f) for f in fares if f['origin_airport'] in config['origins']]
    requested = set(config.get('destinations', []))
    for plan in plans:
        if requested and plan['destination_city'] not in requested:
            plan['search_airports'] = [a for a in plan['search_airports'] if a in requested]
    plans = [p for p in plans if p['search_airports']]
    def allowed(city):
        return not requested or bool(requested & {city['id'], *city['airports']})
    for city in CITIES:
        if not allowed(city) or city['country'] in config.get('excluded_countries', []):
            continue
        airports = [a for a in city['airports'] if not requested or city['id'] in requested or a in requested]
        for origin in config['origins']:
            count = rotation['routes'].get(origin+'|'+city['id'], 0)
            lo, hi = config['min_days_ahead'], config['max_days_ahead']
            target = max(lo, min(hi, [45,75,105,135,165,15][count % 6]))
            durations = config['regions'][city['region']]['trip_days']
            days = max(durations[0], min(durations[1], [6,8,4,11][count % 4]))
            # Try every eligible departure date around this visit's target, including
            # fixed-date constraints and excluded departure/return dates.
            offsets = sorted(range(lo, hi+1), key=lambda n: (abs(n-target), n))
            for ahead in offsets:
                dep = today+dt.timedelta(days=ahead)
                ret = dep+dt.timedelta(days=days-1)
                f = {'origin': origin, 'origin_airport': origin, 'dest': city['id'], 'dest_airport': airports[0],
                     'region': city['region'], 'depart': dep.isoformat(), 'return': ret.isoformat(), 'days': days,
                     'price': None, 'airline': '', 'flight': '', 'transfers':0, 'return_transfers':0,
                     'cabin':'economy', 'currency':'twd', 'market':'tw', 'airport_confirmed':False,
                     'found_at':None, 'source_search_date':None, 'link':'', 'candidate_kind':'probe',
                     'destination_group':group_of(city['country'], city), 'destination_city':city['id'],
                     'destination_label':city['name'], 'search_airports':airports}
                if trip_check(f)[0]:
                    plans.append(f)
                    break
    # Retain exact dates of previously verified flights without pretending the old
    # price is current. Constraints are checked again before any new API query.
    watchlist = previous.get('watchlist', {})
    if not isinstance(watchlist, dict):
        raise ServiceError('既有查核清單格式錯誤')
    for key in watchlist:
        parts = key.split('|')
        if len(parts) != 4:
            raise ServiceError('既有查核清單航線格式錯誤')
        origin, airport, dep, ret = parts
        template = next((p for p in plans if p['origin_airport']==origin and airport in p['search_airports']), None)
        if template:
            f = {**template, 'dest_airport':airport, 'search_airports':[airport], 'depart':dep,
                 'return':ret, 'price':None, 'candidate_kind':'monitor'}
            ok, days = trip_check(f)
            if ok:
                plans.append({**f, 'days':days})
    return plans


class DestinationQueue:
    def __init__(self, plans, previous):
        self.remaining = list(plans)
        self.rotation = read_rotation(previous)
        self.watchlist = previous.get('watchlist', {})
        self.lows, self.jumps_left, self.checked, self.core_due, self.threshold = {'low': {}, 'bag_low': {}}, 0, set(), [], 1
        self.last_checks, self.recent_visits, self.min_drop = {}, {}, 0

    def prioritize(self, lows, settings, day, visits, bag_lows=None):
        """Enable the jump and core tiers. Their caps keep rotation from starving."""
        self.lows = {'low': lows, 'bag_low': bag_lows or {}}
        self.threshold = settings.get('record_jump_threshold_ratio', 1.05)
        used = sum(v.get('day') == day and v.get('tier') == 'jump' for v in visits.values())
        self.jumps_left = max(0, settings.get('jump_daily_limit', 1)-used)
        self.checked = visited_routes(visits, day)
        # A check that got no answer gives the route no rest. Visits saved before that was recorded count as answered.
        self.recent_visits = {k: v for k, v in visits.items()
                              if v.get('answered', True) and checked_within(v, day, settings.get('jump_recheck_days', 7))}
        self.min_drop = settings.get('jump_min_drop_twd', 300)
        self.last_checks = {trip_of(k, v): v for k, v in sorted(visits.items(), key=lambda item: item[1]['at'])}
        searched = {route_slot(f) for f in self.remaining}
        resting = {slot.split('|')[1] for (slot, *_), visit in self.last_checks.items()
                   if slot in searched and is_resting(visit, day, settings)}
        self.core_due = [c for c in settings.get('core_destinations', []) if c not in resting]

    def jump_ratio(self, fare):
        low = self.lows[price_kind(fare)].get(route_slot(fare))
        if not low or fare['candidate_kind'] != 'cache' or route_slot(fare) in self.checked or not self.is_worth_another_jump(fare):
            return math.inf
        return fare['price']/low

    def is_worth_another_jump(self, fare):
        """Not checked lately, or clearly cheaper than its route was at every recent check."""
        visits = [visit for identity, visit in self.recent_visits.items() if slot_of(identity, visit) == route_slot(fare)]
        own_kind = [visit[price_kind(fare)] for visit in visits if price_kind(fare) in visit]
        whole_route = [visit['low'] for visit in visits if 'low' in visit]
        # Files saved before prices were recorded cannot show a drop.
        return not visits or fare['price'] <= min(own_kind or whole_route, default=-math.inf)-self.min_drop

    def choose(self):
        if not self.remaining:
            return None
        if self.jumps_left:
            near = [f for f in self.remaining if self.jump_ratio(f) <= self.threshold]
            if near:
                jump = min(near, key=lambda f:(f.get('airline') not in BAG_AIRLINES, self.jump_ratio(f), f['price'] or 0, fare_identity(f)))
                self.jumps_left -= 1
                return self.take(jump, 'jump')
        for city in self.core_due:
            pool = [f for f in self.remaining if f['destination_city']==city]
            if pool:
                self.core_due.remove(city)
                pool = self.longest_without_failure(pool)
                # The same itinerary must be seen again for its history to accumulate.
                monitored = [f for f in pool if fare_identity(f) in self.watchlist]
                return self.take(self.select(monitored or pool), 'core')
        return self.take(self.select(self.remaining), 'rotation')

    def longest_without_failure(self, pool):
        """Trips that never failed a check or passed since; if there are none, those that failed longest ago."""
        oldest = min(map(self.last_failure, pool))
        return [f for f in pool if self.last_failure(f) == oldest]

    def last_failure(self, fare):
        """Day of its last check if that failed, else '', which sorts before every day."""
        visit = self.last_checks.get((route_slot(fare), fare['depart'], fare['return']), {})
        return '' if visit.get('passed') else visit.get('day', '')

    def select(self, candidates):
        r = self.rotation
        group = min({f['destination_group'] for f in candidates},
                    key=lambda g:(r['groups'].get(g,0),list(GROUPS).index(g)))
        pool = [f for f in candidates if f['destination_group']==group]
        order = {c['id']:i for i,c in enumerate(CITIES)}
        city = min({f['destination_city'] for f in pool},
                   key=lambda c:(r['cities'].get(c,0),order.get(c,len(order)),c))
        pool = [f for f in pool if f['destination_city']==city]
        origin = min({f['origin_airport'] for f in pool}, key=lambda o:(r['routes'].get(o+'|'+city,0),
                     r['origins'].get(o,0),o != 'TPE'))
        pool = [f for f in pool if f['origin_airport']==origin]
        def priority(f):
            identity = fare_identity(f)
            monitored = identity in self.watchlist
            # Airlines that always include a bag rarely waste a check.
            return (not monitored, f['candidate_kind']!='cache', f.get('airline') not in BAG_AIRLINES,
                    f['price'] if type(f.get('price')) in (int,float) and math.isfinite(f['price']) else math.inf,
                    f['depart'],f['dest_airport'])
        return min(pool, key=priority)

    def take(self, chosen, tier):
        r, origin, city = self.rotation, chosen['origin_airport'], chosen['destination_city']
        lowest = self.lowest_prices(chosen)
        # One route slot per run; dates/airport aliases must not buy extra turns.
        self.remaining = [f for f in self.remaining if route_slot(f)!=route_slot(chosen)]
        for bucket,key in [('groups',chosen['destination_group']),('cities',city),('routes',origin+'|'+city),('origins',origin)]:
            r[bucket][key] = r[bucket].get(key,0)+1
        return {**chosen, '_tier':tier, '_lowest':lowest}

    def lowest_prices(self, chosen):
        """What the route costs now, with any airline and with one that includes a bag, to tell a later drop from the same price."""
        offers = [f for f in self.remaining if route_slot(f) == route_slot(chosen) and f['candidate_kind'] == 'cache']
        prices = {'low': [f['price'] for f in offers], 'bag_low': [f['price'] for f in offers if price_kind(f) == 'bag_low']}
        # Saving this visit replaces the last one of the same trip, whose lower price must not be forgotten.
        replaced = self.recent_visits.get(fare_identity(chosen), {})
        return {kind: min([*found, replaced.get(kind, math.inf)]) for kind, found in prices.items() if found or kind in replaced}


def describe_checks(records):
    """How each check of a run ended, in the same words for Discord and the Actions summary."""
    return '；'.join(f"{r['origin']}→{r['city_name']}{'（'+' / '.join(r['flights'])+'）' if r['flights'] else ''}：{r.get('status_text',r['status'])}" for r in records)


def coverage(plans, records=None):
    records = records or []
    result = {}
    for group,name in GROUPS.items():
        rows = [f for f in plans if f['destination_group']==group]
        result[group] = {'name':name, 'cache_candidates':sum(f['candidate_kind']=='cache' for f in rows),
                         'cities':sorted({f['destination_city'] for f in rows}),
                         'planned_routes':len({route_slot(f) for f in rows}),
                         'attempted':sum(r.get('group')==group for r in records),
                         'verified':sum(r.get('group')==group and r.get('status')=='verified' for r in records)}
    return result
