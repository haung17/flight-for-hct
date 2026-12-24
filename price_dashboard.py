"""Portable interactive report with embedded public fare observations only."""
import copy
import datetime as dt
import json
from pathlib import Path

from destination_search import BY_CODE, FALLBACK_GROUP, GROUPS, group_of
import trip_tags

TZ = dt.timezone(dt.timedelta(hours=8))


def price_stats(daily, price, day):
    """Where a price sits between the lowest and highest daily low of the last 90 days."""
    since = (dt.date.fromisoformat(day)-dt.timedelta(days=89)).isoformat()
    prices = [point['price'] for d, point in sorted(daily.items()) if since <= d <= day]
    low, high = (min(prices), max(prices)) if prices else (None, None)
    position = tier = None
    if len(prices) >= 2:
        # A flat history has no bargain to point at, so it sits in the middle.
        position = 50 if low == high else round(max(0, min(1, (price-low)/(high-low)))*100)
        tier = '低檔' if position <= 25 else ('合理' if position <= 75 else '偏高')
    return {'hist_min_90d': low, 'hist_max_90d': high, 'hist_percentile': position, 'price_tier': tier,
            'trend_points': ','.join(str(p) for p in prices[-30:])}


def prepare(report):
    """Add every derived display field; also upgrades reports saved by older versions."""
    report = trip_tags.annotate(copy.deepcopy(report))
    day = dt.datetime.fromisoformat(report['at']).astimezone(TZ).date().isoformat()
    history = {route['key']: route['daily'] for route in report['history_routes']}
    items = [(c['id'], o) for c in report['cities'] for o in c['options']]
    items += [(q['city_id'], q) for q in report['route_quotes']]
    items += [(c['city_id'], c['current']) for c in report['route_comparisons']]
    items += [(r['key'].split('|')[1], r['best']) for r in report['history_routes']]
    for city_id, item in items:
        item.update(price_stats(history.get(item['origin']+'|'+city_id, {}), item['price'], day))
    report.setdefault('verified_deals', [])
    report.setdefault('verified_fares', [])
    report.setdefault('verified_checks', [])
    report.setdefault('bag_dates', [])
    verified = report['verified_deals']+report['verified_fares']+report['verified_checks']+report['bag_dates']
    for deal in verified:
        deal.update(trip_tags.public_fields(deal['depart'], deal['return'], deal.get('departure_time'), deal.get('return_time')))
    for city_id, item in items+[(d['city_id'], d) for d in verified]:
        city = BY_CODE.get(city_id)
        item['group_id'] = group_of(city['country'], city) if city else FALLBACK_GROUP
    report['groups'] = [{'id': key, 'name': name} for key, name in GROUPS.items()]
    return report


def render(report):
    payload = json.dumps(report,ensure_ascii=False,allow_nan=False)
    for value, escaped in [('&','\\u0026'),('<','\\u003c'),('>','\\u003e'),('\u2028','\\u2028'),('\u2029','\\u2029')]:
        payload = payload.replace(value,escaped)
    template = Path(__file__).with_name('dashboard_template.html').read_text(encoding='utf-8')
    return template.replace('<!--REPORT_DATA-->',payload)
