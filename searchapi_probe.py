"""One-off trial of SearchAPI.io: does its bag filter really return bag-inclusive prices?

Spends at most three searches, saves nothing, and never prints the key."""
import collections
import datetime as dt
import os
from pathlib import Path
import sys
import urllib.parse

from runtime import ServiceError, load_env, request_json

LIMIT = 3


def run(request=request_json, today=None, out=print):
    key = os.environ.get('SEARCHAPI_KEY', '').strip()
    if not key:
        raise ServiceError('缺少 SEARCHAPI_KEY')
    today, used = today or dt.date.today(), 0
    day = lambda n: (today+dt.timedelta(days=n)).isoformat()
    route = {'departure_id': 'TPE', 'arrival_id': 'KIX', 'flight_type': 'round_trip', 'stops': 'nonstop', 'currency': 'TWD', 'gl': 'tw',
             'outbound_date': day(60), 'return_date': day(65)}

    def search(label, **params):
        nonlocal used
        if used >= LIMIT:
            raise ServiceError('試查已達 3 次上限')
        used += 1
        url = 'https://www.searchapi.io/api/v1/search?'+urllib.parse.urlencode({**route, **params})
        data = request(url, headers={'Authorization': 'Bearer '+key}, attempts=1, timeout=60)
        if not isinstance(data, dict) or data.get('error'):
            raise ServiceError(f'{label}：來源回報錯誤（已隱藏內容）')
        out(f'== {label}｜回應欄位：{sorted(data)}')
        return data

    def calendar(label, **params):
        rows = search(label, engine='google_flights_calendar', outbound_date_start=day(60), outbound_date_end=day(73),
                      return_date_start=day(63), return_date_end=day(80), **params).get('calendar') or []
        prices = {(r.get('departure'), r.get('return')): r['price'] for r in rows if type(r.get('price')) in (int, float)}
        out(f'日期組合 {len(rows)}，有價格 {len(prices)}，最低 {min(prices.values(), default=None)}')
        return prices

    bag = calendar('日曆：只要含托運', has_checked_bag='true')
    plain = calendar('日曆：不限托運')
    both = bag.keys() & plain.keys()
    out(f'同日期可比 {len(both)} 組；含托運較貴 {sum(bag[k] > plain[k] for k in both)}、相同 {sum(bag[k] == plain[k] for k in both)}、較便宜 {sum(bag[k] < plain[k] for k in both)}')
    trip = min(both or bag, key=lambda k: bag[k], default=None)
    if trip:
        data = search(f'航班：{trip[0]} → {trip[1]}，1 件托運', engine='google_flights', outbound_date=trip[0], return_date=trip[1], checked_bags=1)
        out(f'日曆含托運價 {bag[trip]}，不限托運價 {plain.get(trip)}')
        seen = collections.Counter()
        for flight in (data.get('best_flights') or [])+(data.get('other_flights') or []):
            legs = flight.get('flights') or [{}]
            seen[legs[0].get('airline')] += 1
            out(f"{legs[0].get('airline')} {legs[0].get('flight_number')}｜{flight.get('price')}｜{flight.get('baggage')}｜{flight.get('extensions')}")
        out(f'航空公司：{dict(seen)}')
    out(f'共用 {used} 次查詢')
    return used


if __name__ == '__main__':
    load_env(Path(__file__).with_name('.env'))
    try:
        run()
    except ServiceError as exc:
        print(f'試查失敗：{exc}', file=sys.stderr)
        sys.exit(1)
