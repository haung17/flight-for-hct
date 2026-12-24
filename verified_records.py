"""All-time lows of baggage-verified fares, kept apart from every cached price."""
import copy
import datetime as dt
import math
import re

from destination_search import label_fare, route_slot, slot_of
from runtime import ServiceError

LOWS = 'verified_all_time_low'
DEALS = 'verified_deals'
SECTIONS = {LOWS, DEALS}


def split(data):
    """verified_baseline.json holds per-itinerary medians plus the sections named here."""
    return ({k: v for k, v in data.items() if k not in SECTIONS},
            {k: v for k, v in data.items() if k in SECTIONS})


def aware(value):
    stamp = dt.datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError('missing time zone')
    return stamp


def validate(sections):
    try:
        for key, low in sections.get(LOWS, {}).items():
            price = low['price_twd']
            if (not re.fullmatch(r'(TPE|RMQ)\|[A-Z]{3}', key) or type(price) not in (int, float)
                    or not math.isfinite(price) or price <= 0 or not isinstance(low['airline'], str)):
                raise ValueError()
            aware(low['observed_at'])
            dt.date.fromisoformat(low['depart_date'])
            dt.date.fromisoformat(low['return_date'])
        for deal in sections.get(DEALS, []):
            if type(deal['price']) not in (int, float) or not math.isfinite(deal['price']) or deal['price'] <= 0:
                raise ValueError()
            aware(deal['checked_at'])
            dt.date.fromisoformat(deal['depart'])
            dt.date.fromisoformat(deal['return'])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ServiceError('已驗證最低價紀錄格式錯誤，已保留原檔；不重設最低價') from None


def seed(lows, watchlist, aliases=None):
    """Start from fares that already passed verification instead of discarding them."""
    def by_city(slot):
        origin, code = slot.split('|')
        return origin+'|'+(aliases or {}).get(code, code)
    # Lows once saved under an airport code belong to its city; keep the cheaper one.
    result = {}
    for slot, low in copy.deepcopy(lows).items():
        slot = by_city(slot)
        if slot not in result or low['price_twd'] < result[slot]['price_twd']:
            result[slot] = low
    known = set(result)
    for key, value in watchlist.items():
        slot = by_city(slot_of(key, value))
        if slot in known or (slot in result and result[slot]['price_twd'] <= value['price']):
            continue
        _, _, depart, back = key.split('|')
        result[slot] = {'price_twd': value['price'], 'observed_at': value['at'], 'depart_date': depart,
                        'return_date': back, 'airline': value['flights'][0][:2]}
    return result


def public_deal(quote, *, origin_name, city_name, airline):
    proof, legs = quote['verification'], quote['verification']['itinerary']
    origin, city_id = quote['record_route'].split('|')
    return {'origin': origin, 'origin_name': origin_name, 'city_id': city_id, 'city_name': city_name,
            'destination': quote['dest_airport'], 'depart': quote['depart'], 'return': quote['return'],
            'price': quote['price'], 'airline': airline, 'flight': quote['flight'],
            'departure_time': legs[0]['departure_time'], 'return_time': legs[1]['departure_time'],
            'seller': proof['seller'], 'baggage': proof['outbound_baggage'], 'checked_at': proof['checked_at'],
            'is_new_record': quote['is_new_record'], 'previous_record': quote['previous_record'],
            'record_saving': quote['record_saving'], 'base': quote['base'], 'link': quote['link']}


def keep_deals(saved, found, day, days=14, limit=30):
    """Latest check of each itinerary, while it is recent and has not departed."""
    since = dt.date.fromisoformat(day)-dt.timedelta(days=days)
    latest = {}
    for deal in sorted([*saved, *found], key=lambda d: aware(d['checked_at'])):
        if deal['depart'] >= day and aware(deal['checked_at']).date() >= since:
            latest[tuple(deal[k] for k in ('origin', 'city_id', 'destination', 'depart', 'return', 'flight'))] = deal
    return sorted(latest.values(), key=lambda d: aware(d['checked_at']), reverse=True)[:limit]


def compare(lows, quotes, min_drop):
    """Return updated lows and the quotes marked against the lows before this run."""
    updated, marked = copy.deepcopy(lows), []
    for quote in quotes:
        slot, price = route_slot(label_fare(quote)), quote['price']
        old = lows.get(slot)
        record = bool(old and price <= old['price_twd'] - min_drop)
        marked.append({**quote, 'is_new_record': record, 'record_route': slot,
                       'previous_record': old['price_twd'] if old else None,
                       'record_saving': old['price_twd'] - price if record else 0})
        if slot not in updated or price < updated[slot]['price_twd']:
            updated[slot] = {'price_twd': price, 'observed_at': quote['verification']['checked_at'],
                             'depart_date': quote['depart'], 'return_date': quote['return'], 'airline': quote['airline']}
    return updated, marked
