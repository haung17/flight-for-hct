"""One-off trial of SearchAPI.io: does its bag filter really return bag-inclusive prices?

Spends at most two searches, saves nothing, and never prints the key."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request

from runtime import ServiceError, load_env


def fetch(url, headers):
    """One attempt only: a retry could spend another search."""
    key = headers['Authorization'].removeprefix('Bearer ')
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        reason = exc.read(500).decode('utf-8', 'replace').replace(key, '***')
        raise ServiceError(f'HTTP {exc.code}：{reason}') from None
    except (OSError, ValueError):
        raise ServiceError('連線失敗或回傳內容無法解析') from None


def run(request=fetch, today=None, out=print):
    key = os.environ.get('SEARCHAPI_KEY', '').strip()
    if not key:
        raise ServiceError('缺少 SEARCHAPI_KEY')
    today, used = today or dt.date.today(), 0
    day = lambda n: (today+dt.timedelta(days=n)).isoformat()
    route = {'departure_id': 'TPE', 'arrival_id': 'KIX', 'flight_type': 'round_trip', 'stops': 'nonstop', 'currency': 'TWD', 'gl': 'tw'}

    def search(label, **params):
        nonlocal used
        used += 1
        data = request('https://www.searchapi.io/api/v1/search?'+urllib.parse.urlencode({**route, **params}),
                       headers={'Authorization': 'Bearer '+key, 'User-Agent': 'Taiwan-Flight-Watch/1.0'})
        if not isinstance(data, dict) or data.get('error'):
            raise ServiceError(f'{label}：來源回報錯誤')
        out(f'== {label}｜回應欄位：{sorted(data)}')
        return data

    # 10 outbound x 20 return dates: the documented limit of 200 combinations per search.
    rows = search('日曆：含 1 件托運', engine='google_flights_calendar', checked_bags=1, outbound_date=day(60), return_date=day(65),
                  outbound_date_start=day(60), outbound_date_end=day(69), return_date_start=day(63), return_date_end=day(82)).get('calendar') or []
    bag = {(r['departure'], r['return']): r['price'] for r in rows if type(r.get('price')) in (int, float) and r.get('departure') and r.get('return')}
    out(f'日期組合 {len(rows)}，有價格 {len(bag)}，去程 {len({k[0] for k in bag})} 天，最低 {min(bag.values(), default=None)}，最高 {max(bag.values(), default=None)}')
    out(f'單筆範例：{rows[:2]}')
    if bag:
        trip = min(bag, key=bag.get)
        data = search(f'航班：{trip[0]} → {trip[1]}，不限托運', engine='google_flights', outbound_date=trip[0], return_date=trip[1])
        flights = [f for f in (data.get('best_flights') or [])+(data.get('other_flights') or []) if type(f.get('price')) in (int, float)]
        for f in sorted(flights, key=lambda f: f['price']):
            leg = (f.get('flights') or [{}])[0]
            out(f"{leg.get('airline')} {leg.get('flight_number')}｜{f['price']}｜{f.get('baggage')}")
        plain = min((f['price'] for f in flights), default=None)
        out(f'含托運日曆價 {bag[trip]}，同日期不限托運最低 {plain}，差 {bag[trip]-plain if plain is not None else None}')
    out(f'共用 {used} 次查詢')
    return used


if __name__ == '__main__':
    load_env(Path(__file__).with_name('.env'))
    try:
        run()
    except ServiceError as exc:
        print(f'試查失敗：{exc}', file=sys.stderr)
        sys.exit(1)
