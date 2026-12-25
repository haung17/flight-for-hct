"""Conservative, option-specific checked-baggage and itinerary evidence rules."""
import datetime as dt
import math
import re
import urllib.parse


def checked_bag(policy):
    """Return explicit included checked-bag evidence, never airline assumptions."""
    if not isinstance(policy, list) or not all(isinstance(x, str) for x in policy):
        return None
    evidence = []
    for raw in policy:
        text = ' '.join(raw.lower().split())
        if 'checked' not in text:
            continue
        # A fee for a second bag doesn't invalidate a free first bag.
        if re.search(r'\b(?:2nd|second|3rd|third)\b', text):
            continue
        if re.search(r'\b(?:no|not|unknown|may|varies|unavailable)\b', text):
            return None
        positive = (re.fullmatch(r'[1-9]\d* free checked bags?(?: up to \d+(?:\.\d+)?\s*(?:kg|lb|lbs))?', text)
                    or re.fullmatch(r'(?:1st|first|[1-9]\d*) checked bags?(?: up to \d+(?:\.\d+)?\s*(?:kg|lb|lbs))? (?:free|included)', text)
                    or re.fullmatch(r'(?:1st|first) checked bag:\s*(?:(?:twd|usd|nt\$|\$)\s*)?0(?:\.00)?', text))
        if not positive:
            return None
        evidence.append(raw)
    return '; '.join(evidence) if evidence else None


def google_link(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = urllib.parse.urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (parsed.scheme != 'https' or parsed.hostname != 'www.google.com'
            or parsed.username or parsed.password or port not in (None, 443)
            or not parsed.path.startswith('/travel/flights')):
        return None
    if any(k.lower() in {'api_key', 'key', 'token'} for k, _ in urllib.parse.parse_qsl(parsed.query)):
        return None
    return value


def selected_itinerary(payload, candidate, airports):
    selected = payload.get('selected_flights')
    if not isinstance(selected, list) or len(selected) != 2:
        return None
    result = []
    for index, option in enumerate(selected):
        if not isinstance(option, dict):
            return None
        segments = option.get('flights')
        # Current requirement is direct in both directions; inspect actual segments.
        if not isinstance(segments, list) or len(segments) != 1 or not isinstance(segments[0], dict):
            return None
        segment = segments[0]
        dep, arr = segment.get('departure_airport', {}), segment.get('arrival_airport', {})
        if not isinstance(dep, dict) or not isinstance(arr, dict):
            return None
        expected_date = candidate['depart' if index == 0 else 'return']
        try:
            departure = dt.datetime.fromisoformat(dep['time'])
            arrival = dt.datetime.fromisoformat(arr['time'])
        except (KeyError, ValueError, TypeError):
            return None
        if departure.date().isoformat() != expected_date:
            return None
        if segment.get('travel_class') != 'Economy' or not re.fullmatch(r'[A-Z0-9]{2}\s*\d+[A-Z]?', str(segment.get('flight_number', ''))):
            return None
        if index == 0:
            if dep.get('id') != candidate['origin_airport'] or arr.get('id') not in airports:
                return None
        elif dep.get('id') != result[0]['arrival'] or arr.get('id') != candidate['origin_airport']:
            return None
        result.append({'departure': dep['id'], 'arrival': arr['id'], 'departure_time': dep['time'],
                       'arrival_time': arr['time'], 'flight_number': segment['flight_number'],
                       'airline': str(segment.get('airline', ''))})
    return result


def one_airline(itinerary):
    return len({leg['flight_number'][:2] for leg in itinerary}) == 1


def booking_quote(payload, candidate, airports, now=None):
    """Normalize only bookable, combined round-trip offers with their own bag proof."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if not isinstance(payload, dict):
        return None, 'invalid-source-schema'
    itinerary = selected_itinerary(payload, candidate, airports)
    if not itinerary:
        return None, 'itinerary-unconfirmed'
    # A combined ticket has one baggage line and never says whether it covers the other airline.
    if not one_airline(itinerary):
        return None, 'mixed-airlines'
    params = payload.get('search_parameters', {})
    metadata = payload.get('search_metadata', {})
    if not isinstance(params, dict) or not isinstance(metadata, dict):
        return None, 'invalid-source-schema'
    try:
        source_at = dt.datetime.strptime(metadata['created_at'], '%Y-%m-%d %H:%M:%S UTC').replace(tzinfo=dt.timezone.utc)
        if not -60 <= (now - source_at).total_seconds() <= 900:
            return None, 'stale-source-response'
    except (KeyError, TypeError, ValueError):
        return None, 'source-time-unconfirmed'
    if (str(params.get('currency', '')).upper() != 'TWD' or str(params.get('adults')) != '1'
            or str(params.get('type')) != '1' or str(params.get('travel_class')) != '1'
            or any(str(params.get(k, 0)) != '0' for k in ('children', 'infants_in_seat', 'infants_on_lap'))):
        return None, 'currency-or-passengers-unconfirmed'
    link = google_link(payload.get('search_metadata', {}).get('google_flights_url'))
    if not link:
        return None, 'booking-context-missing'
    quotes = []
    options = payload.get('booking_options', [])
    if not isinstance(options, list):
        return None, 'invalid-source-schema'
    for option in options:
        if not isinstance(option, dict) or option.get('separate_tickets') or option.get('departing') or option.get('returning'):
            continue
        fare = option.get('together', {})
        if not isinstance(fare, dict):
            continue
        bag = checked_bag(fare.get('baggage_prices'))
        price = fare.get('price')
        booking = fare.get('booking_request', {})
        if (not bag or type(price) not in (int, float) or not math.isfinite(price) or price <= 0
                or not fare.get('book_with') or not isinstance(booking, dict)
                or not isinstance(booking.get('url'), str) or not booking['url'].startswith('https://')
                or fare.get('estimated_phone_service_fee') or fare.get('booking_phone')):
            continue
        # Persist only allowlisted evidence; raw responses can contain keys and opaque POST tokens.
        evidence = {'provider': 'serpapi-google-flights', 'checked_at': now.isoformat(),
                    'search_id': str(metadata.get('id', '')), 'source_at': source_at.isoformat(),
                    'seller': str(fare['book_with']), 'fare_name': str(fare.get('option_title') or '票種名稱未提供'),
                    'currency': 'TWD', 'adults': 1, 'itinerary': itinerary,
                    'outbound_baggage': bag, 'return_baggage': bag,
                    'bag_scope': 'together', 'policy': fare['baggage_prices'],
                    'seller_checkout_checked': False}
        quotes.append({**candidate, 'price': int(math.ceil(price)), 'link': link,
                       'origin': itinerary[0]['departure'], 'dest_airport': itinerary[0]['arrival'], 'market': 'tw',
                       'airline': itinerary[0]['flight_number'].split()[0][:2],
                       'flight': ' / '.join(x['flight_number'] for x in itinerary),
                       'airport_confirmed': True, 'found_at': now.isoformat(), 'verification': evidence})
    if not quotes:
        return None, 'no-option-with-included-checked-bag'
    return min(quotes, key=lambda q: q['price']), 'verified'


def ready_to_send(fare, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if not isinstance(fare, dict):
        return False
    proof = fare.get('verification', {})
    try:
        at = dt.datetime.fromisoformat(proof['checked_at'])
        age = (now - at).total_seconds()
        source_age = (now - dt.datetime.fromisoformat(proof['source_at'])).total_seconds()
        return (0 <= age <= 900 and proof['provider'] == 'serpapi-google-flights'
                and -60 <= source_age <= 900
                and proof['currency'] == 'TWD' and proof['adults'] == 1
                and fare['origin_airport'] in {'TPE', 'RMQ'}
                and bool(checked_bag(proof['policy']))
                and one_airline(proof['itinerary'])
                and proof['outbound_baggage'] == proof['return_baggage'] == checked_bag(proof['policy'])
                and selected_itinerary({'selected_flights': [{'flights': [{
                    'departure_airport': {'id': s['departure'], 'time': s['departure_time']},
                    'arrival_airport': {'id': s['arrival'], 'time': s['arrival_time']},
                    'flight_number': s['flight_number'], 'travel_class': 'Economy'}]} for s in proof['itinerary']]},
                    fare, {fare['dest_airport']}) is not None
                and bool(google_link(fare['link'])))
    except (KeyError, ValueError, TypeError, OverflowError):
        return False
