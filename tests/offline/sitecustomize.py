"""Loaded by Python itself in every simulated run of test_state_roundtrip.py.

Only the outside world is replaced: the clock and HTTP. The program, its files and Git are real."""
import datetime
import io
import json
import os
import time
import urllib.parse
import urllib.request


class Reply(io.BytesIO):
    headers = {}


def google_flights(query, price, return_flight):
    from test_verification import response
    page = response({'origin_airport': query['departure_id'], 'dest_airport': query['arrival_id'].split(',')[0],
                     'depart': query['outbound_date'], 'return': query['return_date'], 'price': price})
    outbound, back = page['selected_flights']
    if 'booking_token' not in query:
        back['flights'][0]['flight_number'] = return_flight
        page['best_flights'] = [{**(back if 'departure_token' in query else outbound), 'price': price,
                                 'departure_token': 'outbound', 'booking_token': 'return'}]
    return page


def install(world):
    from fare_source import answer as cached_fares
    now = datetime.datetime.fromisoformat(world['now']).timestamp()

    class Clock(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(now, tz)

    def urlopen(request, timeout=None):
        parts = urllib.parse.urlsplit(request.full_url)
        query, place = dict(urllib.parse.parse_qsl(parts.query)), parts.netloc+parts.path
        with open(world['log'], 'a', encoding='utf-8') as log:
            log.write(place+'\n')
        if place == 'api.travelpayouts.com/data/en/cities.json':
            answer = [{'code': 'TYO', 'name': 'Tokyo', 'country_code': 'JP'}, {'code': 'OSA', 'name': 'Osaka', 'country_code': 'JP'}]
        elif place == 'api.travelpayouts.com/aviasales/v3/prices_for_dates':
            if world['timeout'] and query['departure_at'].startswith(world['timeout']):
                raise TimeoutError()
            answer = {'success': True, 'currency': 'twd', 'data': cached_fares(query, world['fares'])}
        elif place == 'serpapi.com/account.json':
            # Always zero used, so only the saved ledger can remember what earlier runs spent.
            answer = {'plan_monthly_price': 0, 'total_searches_left': 250, 'this_month_usage': 0,
                      'searches_per_month': 250, 'plan_renewal_date': '2027-02-01'}
        elif place == 'serpapi.com/search.json':
            if world['checked_price'] is None:
                raise TimeoutError()
            answer = google_flights(query, world['checked_price'], world['return_flight'])
        elif place.startswith('discord.com/api/webhooks/'):
            answer = {'id': '1', 'attachments': [{'id': '1', 'filename': 'flight-prices.html'}]}
        else:
            raise RuntimeError('No real network in tests: '+place)
        return Reply(json.dumps(answer).encode())

    datetime.datetime, urllib.request.urlopen = Clock, urlopen
    # The pauses between requests are checked in test_fare_cache.py.
    time.sleep = lambda seconds: None


if os.environ.get('FLIGHT_FAKE_WORLD'):
    with open(os.environ['FLIGHT_FAKE_WORLD'], encoding='utf-8') as source:
        install(json.load(source))
