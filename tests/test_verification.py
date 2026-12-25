import copy
import datetime as dt
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.parse

from runtime import ServiceError, load_json, save_json
from serpapi_provider import Provider, verify_candidates
from verification import booking_quote, checked_bag, ready_to_send


def response(candidate):
    def leg(origin, dest, day, flight):
        return {'flights': [{'departure_airport': {'id': origin, 'time': day + ' 09:00'},
                             'arrival_airport': {'id': dest, 'time': day + ' 12:00'},
                             'travel_class': 'Economy', 'flight_number': flight, 'airline': 'Test Airline'}]}
    dest = candidate['dest_airport']
    return {'search_metadata': {'id': 'fixture-not-live', 'status': 'Success',
                               'created_at': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC'),
                               'google_flights_url': 'https://www.google.com/travel/flights/booking?tfs=fixture'},
            'search_parameters': {'currency': 'TWD', 'adults': 1, 'type': 1, 'travel_class': 1},
            'selected_flights': [leg(candidate['origin_airport'], dest, candidate['depart'], 'CI 100'),
                                 leg(dest, candidate['origin_airport'], candidate['return'], 'CI 101')],
            'booking_options': [{'together': {'price': candidate['price'], 'book_with': 'Fixture seller',
                                            'option_title': 'Economy with bag', 'baggage_prices': ['1 free carry-on', '1st checked bag up to 23 kg free'],
                                            'booking_request': {'url': 'https://www.google.com/travel/clk/f', 'post_data': 'opaque'}}}]}


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.fare = {'origin_airport': 'TPE', 'dest_airport': 'NRT', 'depart': '2026-12-03',
                     'return': '2026-12-09', 'price': 8000}
        self.payload = response(self.fare)

    def test_positive_pieces_and_explicit_free_first_bag(self):
        for text in ['1 free checked bag', '2 free checked bags', '1st checked bag up to 23 kg free',
                     '1 checked bag included', '1st checked bag: 0']:
            self.assertTrue(checked_bag([text]), text)
        self.assertTrue(checked_bag(['1 free checked bag', '2nd checked bag: 900']))

    def test_unknown_carry_on_negative_and_extra_cost_never_qualify(self):
        for policy in [None, [], ['1 free carry-on'], ['No checked bags'], ['1st checked bag: 900'],
                       ['1st checked bag not free'], ['23kg baggage included'], ['checked bag may be free'],
                       ['1 free checked bag', '1st checked bag: 900'], ['0 free checked bags'],
                       ['1 free checked bag up to 23kg for a fee']]:
            self.assertIsNone(checked_bag(policy), policy)

    def test_fare_specific_not_global_or_airline_baggage(self):
        self.payload['baggage_prices'] = {'together': ['2 free checked bags']}
        self.payload['booking_options'][0]['together']['baggage_prices'] = ['1 free carry-on']
        self.assertIsNone(booking_quote(self.payload, self.fare, {'NRT'})[0])

    def test_cheapest_qualified_fare_uses_its_total_and_policy(self):
        basic = copy.deepcopy(self.payload['booking_options'][0])
        basic['together'].update(price=5000, baggage_prices=['No checked bags'])
        self.payload['booking_options'].insert(0, basic)
        quote, reason = booking_quote(self.payload, self.fare, {'NRT'})
        self.assertEqual(reason, 'verified')
        self.assertEqual(quote['price'], 8000)
        self.assertTrue(ready_to_send(quote))
        self.assertNotIn('opaque', str(quote))
        self.assertFalse(quote['verification']['seller_checkout_checked'])

    def test_wrong_dates_airports_currency_passengers_and_segments_fail(self):
        mutations = [lambda p: p['selected_flights'].pop(),
                     lambda p: p['selected_flights'][1]['flights'][0]['arrival_airport'].update(id='TSA'),
                     lambda p: p['selected_flights'][1]['flights'][0]['departure_airport'].update(time='2026-12-10 12:00'),
                     lambda p: p['selected_flights'][0]['flights'].append(p['selected_flights'][0]['flights'][0]),
                     lambda p: p['search_parameters'].update(currency='USD'),
                     lambda p: p['search_parameters'].update(adults=2),
                     lambda p: p['search_metadata'].update(google_flights_url='https://evil.invalid/travel/flights')]
        for mutate in mutations:
            p = copy.deepcopy(self.payload)
            mutate(p)
            self.assertIsNone(booking_quote(p, self.fare, {'NRT'})[0])

    def test_split_ticket_phone_and_missing_booking_action_fail(self):
        for change in [{'separate_tickets': True}, {'returning': {'price': 3000}}]:
            p = copy.deepcopy(self.payload)
            p['booking_options'][0].update(change)
            self.assertIsNone(booking_quote(p, self.fare, {'NRT'})[0])
        for change in [{'booking_phone': '123'}, {'booking_request': {}}, {'price': float('nan')}]:
            p = copy.deepcopy(self.payload)
            p['booking_options'][0]['together'].update(change)
            self.assertIsNone(booking_quote(p, self.fare, {'NRT'})[0])

    def test_one_bag_line_proves_nothing_when_the_airlines_differ(self):
        quote, _ = booking_quote(self.payload, self.fare, {'NRT'})
        self.payload['selected_flights'][1]['flights'][0]['flight_number'] = 'IT 201'
        self.assertEqual(booking_quote(self.payload, self.fare, {'NRT'}), (None, 'mixed-airlines'))
        quote['verification']['itinerary'][1]['flight_number'] = 'IT 201'
        self.assertFalse(ready_to_send(quote))

    def test_stale_evidence_and_tampered_route_cannot_send(self):
        now = dt.datetime.now(dt.timezone.utc)
        quote, _ = booking_quote(self.payload, self.fare, {'NRT'}, now=now)
        self.assertFalse(ready_to_send(quote, now=now+dt.timedelta(minutes=16)))
        quote, _ = booking_quote(self.payload, self.fare, {'NRT'}, now=now)
        quote['origin_airport'] = 'TSA'
        self.assertFalse(ready_to_send(quote, now=now))


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        env = patch.dict(os.environ, {'SERPAPI_KEY': 'test-secret'})
        env.start()
        self.addCleanup(env.stop)
        self.config = {'month_limit': 240, 'day_limit': 8, 'run_limit': 6}
        self.account = {'plan_monthly_price': 0, 'total_searches_left': 250, 'this_month_usage': 0,
                        'searches_per_month': 250, 'plan_renewal_date': '2026-11-23'}

    def test_timeout_is_counted_before_request_and_never_retried(self):
        calls = []
        def request(url, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                return self.account
            self.assertEqual(load_json(self.directory/'verification_budget.json', {})['used'], 1)
            raise ServiceError('GET 網路連線失敗或逾時')
        provider = Provider(self.directory, self.config, request=request)
        with self.assertRaises(ServiceError):
            provider.search({})
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[-1]['attempts'], 1)
        again = Provider(self.directory, self.config, request=lambda *a, **k: self.account)
        self.assertEqual(again.ledger['used'], 1)

    def test_remote_usage_reserve_and_local_day_run_limits(self):
        self.account.update(this_month_usage=238, total_searches_left=12)
        provider = Provider(self.directory, self.config, request=lambda *a, **k: self.account)
        self.assertEqual(provider.available(), 2)
        provider.ledger['days'][provider.day] = 8
        self.assertEqual(provider.available(), 0)

    def test_paid_or_unknown_plan_stops_before_search(self):
        for price in [25, None, '0']:
            account = {**self.account, 'plan_monthly_price': price}
            with self.assertRaises(ServiceError):
                Provider(self.directory, self.config, request=lambda *a, **k: account)

    def test_persisted_budget_exhaustion_does_not_search_or_claim_verified(self):
        provider = Provider(self.directory, self.config, request=lambda *a, **k: self.account)
        provider.ledger['days'][provider.day] = 8
        fare = {'origin_airport': 'TPE', 'dest_airport': 'NRT', 'depart': '2026-12-03', 'return': '2026-12-09', 'price': 8000}
        with patch('serpapi_provider.Provider', return_value=provider), patch.object(provider, 'search', side_effect=AssertionError('quota exceeded')):
            quotes, audit = verify_candidates([fare], self.directory, self.config)
        self.assertEqual(quotes, [])
        self.assertEqual(audit['attempted'], 0)
        self.assertEqual(audit['unverified_candidates'], 1)

    def test_rotation_alternates_origins_and_keeps_rejection_reasons(self):
        class Stub:
            used, flights = 0, []
            day = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()
            def available(self):
                return 6 - self.used
            def verify(self, fare):
                self.used += 3
                return None, 'no-option-with-included-checked-bag'
        fares = [{'origin_airport': o, 'dest_airport': d, 'depart': '2026-12-03', 'return': '2026-12-09', 'price': p}
                 for o,d,p in [('TPE','NRT',5000),('TPE','ICN',6000),('RMQ','ICN',7000)]]
        with patch('serpapi_provider.Provider', return_value=Stub()):
            quotes, audit = verify_candidates(fares, self.directory, self.config)
        self.assertEqual(quotes, [])
        self.assertEqual([r['candidate'][:3] for r in audit['records']], ['TPE','RMQ'])
        self.assertEqual(audit['queries'], 6)
        self.assertEqual(audit['failed'], 0)

    def test_verified_monitor_survives_zero_quota_and_precedes_new_exploration(self):
        fare = {'origin_airport': 'TPE', 'dest_airport': 'NRT', 'depart': '2026-12-03', 'return': '2026-12-09', 'price': 8000}
        quote, _ = booking_quote(response(fare), fare, {'NRT'})
        key = 'TPE|NRT|2026-12-03|2026-12-09'
        save_json(self.directory/'verification_audit.json', {'quotes': [quote], 'visits': {key: {'at':'2026-10-22T07:00:00+00:00','count':1}}, 'last_origin':'TPE'})
        class Stub:
            used, flights = 0, []
            day = '2026-10-23'
            limit = 0
            def available(self): return self.limit-self.used
            def verify(self, f):
                self.used += 3
                self.preferred = f['_preferred_flights']
                return quote, 'verified'
        stub=Stub()
        with patch('serpapi_provider.Provider', return_value=stub):
            _, audit = verify_candidates([fare], self.directory, self.config)
            self.assertIn(key, audit['watchlist'])
            stub.limit=3
            other={**fare,'origin_airport':'RMQ','price':5000}
            quotes, audit = verify_candidates([fare,other], self.directory, self.config)
        self.assertEqual(audit['records'][0]['candidate'], key)
        self.assertEqual(stub.preferred, ['CI 100','CI 101'])
        self.assertEqual(len(quotes),1)

    def test_on_dates_checked_before_only_a_jump_sticks_to_the_airline_that_caused_it(self):
        key = 'TPE|NRT|2026-12-03|2026-12-09'
        fare = {'origin_airport': 'TPE', 'dest_airport': 'NRT', 'depart': '2026-12-03', 'return': '2026-12-09', 'price': 9800, 'airline': 'CI'}
        def request(url, **kwargs):
            if '/account.json?' in url:
                return self.account
            # Without a flight back, each check ends once the flight out has been chosen.
            offers = [] if 'departure_token=' in url else [('IT 200', 5500), ('CI 100', 9800)]
            return {'search_metadata': {'status': 'Success'}, 'best_flights': [
                {'price': price, 'departure_token': 'next', 'flights': [{'flight_number': number}]} for number, price in offers]}
        verified = {key: {'price': 5600, 'at': '2026-10-21T02:17:30+00:00', 'flights': ['IT 200', 'IT 201']}}
        for low, watchlist, check in ((9800, {}, ('jump', ['CI 100'])), (9800, verified, ('jump', ['CI 100'])), (9000, {}, ('rotation', ['IT 200']))):
            with self.subTest(low=low, watchlist=watchlist):
                save_json(self.directory/'verification_audit.json', {
                    'visits': {key: {'at': '2026-10-21T02:17:30+00:00', 'day': '2026-10-21', 'count': 1}}, 'watchlist': watchlist})
                with patch('serpapi_provider.Provider', lambda *settings: Provider(*settings, request=request)):
                    _, audit = verify_candidates([fare], self.directory, self.config, bag_lows={'TPE|TYO': low})
                self.assertEqual([(r['tier'], r['flights']) for r in audit['records']], [check])

    def test_corrupt_rotation_state_stops_before_api(self):
        for damaged in ({'visits': {'invalid-key': {'count': 1, 'at': '2026-10-23'}}}, {'rotation': {'groups': {}}}):
            with self.subTest(damaged=damaged):
                save_json(self.directory/'verification_audit.json', damaged)
                with patch('serpapi_provider.Provider', side_effect=AssertionError('network')), self.assertRaises(ServiceError):
                    verify_candidates([], self.directory, self.config)

    def test_documented_three_stage_chain_and_no_key_in_saved_evidence(self):
        candidate = {'origin_airport': 'TPE', 'dest_airport': 'NRT', 'depart': '2026-12-03', 'return': '2026-12-09', 'price': 8000}
        calls = []
        def request(url, **kwargs):
            params = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            if '/account.json?' in url:
                return self.account
            calls.append(params)
            self.assertEqual(params['no_cache'], ['true'])
            if 'booking_token' in params:
                return response(candidate)
            return {'search_metadata': {'status': 'Success'}, 'best_flights': [
                {'price': 8000, 'flights': [{}], 'booking_token' if 'departure_token' in params else 'departure_token': 'next'}]}
        provider = Provider(self.directory, self.config, request=request)
        quote, _ = provider.verify(candidate)
        self.assertTrue(ready_to_send(quote))
        self.assertEqual(len(calls), 3)
        self.assertEqual(load_json(self.directory/'verification_budget.json', {})['used'], 3)
        self.assertNotIn('test-secret', str(quote))


if __name__ == '__main__':
    unittest.main()
