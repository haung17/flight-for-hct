"""Cached fares of airlines whose cheapest economy fare officially includes a checked bag.

These stay cached prices: they are never merged into verified fares, lows or alerts."""
import copy
import datetime as dt
from pathlib import Path
import re

from destination_search import label_fare
from manual_review import source_time
from price_history import timestamp, valid_price
from runtime import ServiceError, load_json

RULES = load_json(Path(__file__).with_name('baggage_rules.json'), {})['airlines']
SOURCES = {rule['source'] for rule in RULES.values()}
TZ = dt.timezone(dt.timedelta(hours=8))
SEEN_DAYS, KEEP_DAYS = 30, 365
# The source itself only keeps prices found within 48 hours.
FRESH = dt.timedelta(hours=48)


def day_of(at):
    return timestamp(at).astimezone(TZ).date()


def identity(row):
    return tuple(row[k] for k in ('origin', 'city_id', 'destination', 'depart', 'return'))


def rows(fares, at, *, name, airline_name):
    """The cheapest cached fare of each date pair, among airlines with a rule."""
    best = {}
    for fare in fares:
        code = fare.get('airline', '')
        if code not in RULES or fare.get('candidate_kind', 'cache') != 'cache' or not valid_price(fare.get('price')):
            continue
        rule, labelled = RULES[code], label_fare({'destination_label': name(fare['dest']), **fare})
        row = {'origin': fare['origin_airport'], 'origin_name': name(fare['origin_airport']),
               'city_id': labelled['destination_city'], 'city_name': labelled['destination_label'],
               'destination': fare['dest_airport'], 'depart': fare['depart'], 'return': fare['return'], 'price': fare['price'],
               'airline': airline_name(code), 'flight': f"{code} {fare.get('flight', '')}".strip(),
               'departure_time': source_time(fare.get('departure_at'), fare['depart']),
               'return_time': source_time(fare.get('return_at'), fare['return']),
               'bag_text': f"每程至少 {rule['pieces']} 件 {rule['kg']} 公斤", 'rule_source': rule['source'], 'observed_at': at}
        key = identity(row)
        if key not in best or row['price'] < best[key]['price']:
            best[key] = row
    return sorted(best.values(), key=lambda r: (r['price'], r['depart']))


def validate(state):
    try:
        if state == {}:
            return
        if state['version'] != 1:
            raise ValueError()
        for route, days in state['daily'].items():
            if not re.fullmatch(r'[A-Z]{3}\|[A-Z]{3}', route) or not all(map(valid_price, days.values())):
                raise ValueError()
            for day in days:
                dt.date.fromisoformat(day)
        for row in state['seen']:
            identity(row)
            timestamp(row['observed_at'])
            dt.date.fromisoformat(row['depart'])
            dt.date.fromisoformat(row['return'])
            if not valid_price(row['price']):
                raise ValueError()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ServiceError('含托運快取價紀錄格式錯誤，已保留原檔') from None


def observe(state, found, at):
    """Add this run: each route's daily low, and the latest price of every upcoming trip."""
    validate(state)
    daily, day = copy.deepcopy(state.get('daily', {})), day_of(at)
    # Older states hold one row per airline: the latest wins, then the cheapest.
    seen = {identity(r): r for r in sorted(state.get('seen', []), key=lambda r: (timestamp(r['observed_at']), -r['price']))}
    for row in found:
        lows = daily.setdefault(row['origin']+'|'+row['city_id'], {})
        lows[day.isoformat()] = min(row['price'], lows.get(day.isoformat(), row['price']))
        seen[identity(row)] = row
    since = (day-dt.timedelta(days=KEEP_DAYS)).isoformat()
    daily = {route: {d: p for d, p in lows.items() if d >= since} for route, lows in daily.items()}
    recent = [r for r in seen.values() if r['depart'] >= day.isoformat()
              and day_of(r['observed_at']) >= day-dt.timedelta(days=SEEN_DAYS)]
    return {'version': 1, 'daily': {route: lows for route, lows in daily.items() if lows},
            'seen': sorted(recent, key=lambda r: (r['price'], identity(r)))}


def lows(state):
    """The lowest price seen on each route, among airlines with a rule."""
    validate(state)
    return {route: min(days.values()) for route, days in state.get('daily', {}).items()}


def published(state, at):
    from price_dashboard import price_stats
    result = []
    for row in state['seen']:
        lows = state['daily'].get(row['origin']+'|'+row['city_id'], {})
        stats = price_stats({d: {'price': p} for d, p in lows.items()}, row['price'], day_of(at).isoformat())
        stats.pop('trend_points')
        low_day = min(lows, key=lambda d: (lows[d], d))
        others = [p for d, p in lows.items() if d != day_of(row['observed_at']).isoformat()]
        price, low = row['price'], lows[low_day]
        status = 'higher' if price > low else 'first' if not others else 'new-low' if price < min(others) else 'equal'
        result.append({**row, **stats, 'hist_low_price': low, 'hist_low_day': low_day, 'hist_status': status})
    return result


def cheapest(report):
    """The best recent cached fare of each route, cheapest first."""
    best, now = {}, timestamp(report['at'])
    for row in report.get('bag_dates', []):
        route = row['origin']+'|'+row['city_id']
        if now-timestamp(row['observed_at']) <= FRESH and (route not in best or row['price'] < best[route]['price']):
            best[route] = row
    return sorted(best.values(), key=lambda r: r['price'])
