"""Destination price observations. These are cached route minima, not identical fares."""
import copy
import datetime as dt
import hashlib
import json
import math
import re

from runtime import ServiceError

SCOPE = 'Travelpayouts cache / TWD / 1 adult / economy / nonstop / baggage unconfirmed'
ROUTE = re.compile(r'(TPE|RMQ|KHH|TSA)\|[A-Z]{3}')
STATUS = {'first':'首次紀錄', 'new-low':'創觀測新低', 'equal':'持平歷史最低', 'higher':'高於歷史最低'}


def valid_price(value):
    return type(value) in (int,float) and math.isfinite(value) and value > 0


def timestamp(value):
    stamp = dt.datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError('missing time zone')
    return stamp


def validate(history):
    if not history:
        return
    try:
        if history['version'] != 1 or history['scope'] != SCOPE or not isinstance(history['routes'],dict):
            raise ValueError()
        for key, route in history['routes'].items():
            if not ROUTE.fullmatch(key) or not valid_price(route['best']['price']):
                raise ValueError()
            timestamp(route['first_at'])
            timestamp(route['last_at'])
            timestamp(route['best']['at'])
            dt.date.fromisoformat(route['best']['depart'])
            dt.date.fromisoformat(route['best']['return'])
            for day, point in route['daily'].items():
                dt.date.fromisoformat(day)
                if not valid_price(point['price']):
                    raise ValueError()
            if not isinstance(route['receipts'],dict):
                raise ValueError()
            for result in route['receipts'].values():
                if result['status'] not in STATUS or not valid_price(result['current']['price']):
                    raise ValueError()
    except (ValueError,KeyError,TypeError,AttributeError):
        raise ServiceError('目的地歷史紀錄格式錯誤，已保留原檔；不重設最低價') from None


def airport_cities(history):
    """Airport to city codes seen in cached fares, for cities outside the catalog."""
    return {point['destination']:point['city_id'] for route in history.get('routes', {}).values()
            for point in (route['best'], route.get('latest', {})) if point.get('destination') and point.get('city_id')}


def cache_all_time_low(history, key):
    """The lifetime cached minimum. `best` stays the only stored copy."""
    best = history.get('routes', {}).get(key, {}).get('best')
    return best and {'price_twd':best['price'], 'observed_at':best['at'],
                     'depart_date':best['depart'], 'return_date':best['return']}


def mark_suspected(report, day, min_drop, checked=()):
    """Flag cached prices below every earlier day's low, until the route is checked today."""
    lows = {}
    for route in report['history_routes']:
        earlier = [p['price'] for d,p in route['daily'].items() if d < day]
        if timestamp(route['best']['at']).astimezone(dt.timezone(dt.timedelta(hours=8))).date().isoformat() < day:
            earlier.append(route['best']['price'])
        if earlier and route['key'] not in checked:
            lows[route['key']] = min(earlier)
    quotes = [(c['id'],o) for c in report['cities'] for o in c['options']]
    quotes += [(q['city_id'],q) for q in report['route_quotes']]
    quotes += [(c['city_id'],c['current']) for c in report['route_comparisons']]
    for city,item in quotes:
        low = lows.get(item['origin']+'|'+city)
        item['suspected_record_low'] = low is not None and item['price'] <= low-min_drop


def quotes_from(report):
    # New reports include every origin's minimum before the three-date display cut.
    # Older reports can only seed the actual selected options that were saved.
    if 'route_quotes' in report:
        return report['route_quotes']
    return [{'city_id':c['id'],'city_name':c['name'],**o} for c in report.get('cities',[]) for o in c['options']]


def observe(history, report):
    validate(history)
    state = copy.deepcopy(history) if history else {'version':1,'scope':SCOPE,'routes':{}}
    report = copy.deepcopy(report)
    try:
        now = timestamp(report['at'])
        minima = {}
        for item in quotes_from(report):
            key = item['origin']+'|'+item['city_id']
            if not ROUTE.fullmatch(key) or not valid_price(item['price']):
                raise ValueError()
            if item.get('baggage_status') != 'unconfirmed':
                raise ValueError()
            dt.date.fromisoformat(item['depart'])
            dt.date.fromisoformat(item['return'])
            if key not in minima or (item['price'],item['depart'],item['return']) < (minima[key]['price'],minima[key]['depart'],minima[key]['return']):
                minima[key] = item
    except (KeyError,TypeError,ValueError):
        raise ServiceError('目的地價格觀測格式錯誤，未更新歷史') from None
    identity = ('github|'+report['run_id']+'|'+report.get('run_attempt','') if report.get('run_id') else
                'local|'+report['at']+'|'+json.dumps(minima,sort_keys=True,ensure_ascii=False))
    # Stable for a replay of the same cloud run; local observations include time.
    event_id = hashlib.sha256(identity.encode()).hexdigest()[:24]
    results = []
    for key, item in sorted(minima.items()):
        current = {k:item.get(k) for k in ('origin','origin_name','city_id','city_name','destination','depart','return',
                                         'price','airline','outbound_flight','source_observed_at')}
        current['at'] = report['at']
        route = state['routes'].get(key)
        if route and event_id in route['receipts']:
            results.append(copy.deepcopy(route['receipts'][event_id]))
            continue
        if route and now < timestamp(route['last_at']):
            raise ServiceError('新觀測時間早於既有歷史，已停止覆寫；請使用最新雲端狀態')
        previous = copy.deepcopy(route['best']) if route else None
        delta = current['price'] - previous['price'] if previous else None
        status = 'first' if previous is None else ('new-low' if delta < 0 else ('equal' if delta == 0 else 'higher'))
        result = {'key':key,'origin':item['origin'],'city_id':item['city_id'],'city_name':item['city_name'],
                  'current':current,'previous_low':previous,'delta':delta,'status':status,'label':STATUS[status]}
        if route is None:
            route = {'first_at':report['at'],'best':copy.deepcopy(current),'daily':{},'receipts':{}}
            state['routes'][key] = route
        if current['price'] < route['best']['price']:
            route['best'] = copy.deepcopy(current)
        route['last_at'] = report['at']
        route['latest'] = copy.deepcopy(current)
        day = now.astimezone(dt.timezone(dt.timedelta(hours=8))).date()
        point = route['daily'].get(day.isoformat())
        if point is None or current['price'] < point['price']:
            route['daily'][day.isoformat()] = {'price':current['price'],'depart':current['depart'],'return':current['return']}
        cutoff = (day-dt.timedelta(days=364)).isoformat()
        route['daily'] = {d:p for d,p in route['daily'].items() if d >= cutoff}
        route['receipts'][event_id] = copy.deepcopy(result)
        # Retain recent idempotency receipts; lifetime minimum is never pruned.
        route['receipts'] = dict(list(route['receipts'].items())[-64:])
        results.append(result)
    report['route_comparisons'] = sorted(results,key=lambda r:(r['current']['price'],r['key']))
    report['history_routes'] = [
        {'key':key,'best':route['best'],'first_at':route['first_at'],'last_at':route['last_at'],
         'daily':route['daily'],'present':key in minima}
        for key,route in sorted(state['routes'].items(),key=lambda kv:(kv[1]['best']['price'],kv[0]))]
    report['history_scope'] = '同出發機場 → 同城市；跨日期／航空的快取參考價，不代表同航班含托運票降價。'
    report['history_new_lows'] = sum(r['status']=='new-low' for r in results)
    return state, report


def with_history(history, report, previous_report=None):
    if not history and previous_report and previous_report.get('cities'):
        try:
            earlier = timestamp(previous_report['at']) < timestamp(report['at'])
        except (KeyError,TypeError,ValueError):
            raise ServiceError('上輪比價報告時間無效，無法匯入歷史') from None
        if earlier:
            history,_ = observe({},previous_report)
    return observe(history,report)


def table_markdown(report):
    rows = report.get('route_comparisons',[])
    if not rows:
        return ''
    lines = ['## 目的地價格總覽', '', report['history_scope'], '',
             '| 出發 → 目的地 | 本輪最低 | 先前歷史最低 | 差額 | 比較 | 本輪去回日期 |',
             '|---|---:|---:|---:|---|---|']
    for row in rows:
        previous = row['previous_low']
        low = f"NT${previous['price']:,}" if previous else '尚無'
        delta = f"{row['delta']:+,}" if row['delta'] is not None else '—'
        label = row['city_name'].replace('|','／').replace('\n',' ')
        lines.append(f"| {row['origin']} → {label} | NT${row['current']['price']:,} | {low} | {delta} | {row['label']} | {row['current']['depart']} ～ {row['current']['return']} |")
    return '\n'.join(lines)+'\n'
