"""Phase 1: catalog single source, all-time lows, and the mixed SerpAPI quota."""
import contextlib
import copy
import datetime as dt
import io
import os
from pathlib import Path
import tempfile
import unittest
import urllib.parse
from unittest.mock import Mock, patch

import destination_search as d
import flight_watch as f
import price_history
import runtime
import serpapi_provider as s
import verified_records as records
from check_history import without_departed
from runtime import ServiceError, load_json, save_json
from test_verification import response
from verification import booking_quote

WEBHOOK = 'https://discord.com/api/webhooks/123456/test-only-not-a-real-token'


class CatalogTests(unittest.TestCase):
    def test_groups_come_from_the_settings_file_in_any_order_or_number(self):
        groups = {'KR': '韓國', 'JP': '日本', 'OTHER': '其他國際'}
        with patch.object(d, 'GROUPS', groups):
            d.validate_catalog(f.CONFIG)
            self.assertEqual(d.group_of('JP'), 'JP')
            self.assertEqual(d.group_of('TH'), 'OTHER')
            self.assertEqual(list(d.coverage([])), ['KR', 'JP', 'OTHER'])

    def test_broken_groups_or_airports_are_rejected(self):
        city = d.CITIES[0]
        cases = [('GROUPS', {}), ('GROUPS', {'JP': '日本'}), ('GROUPS', {'JP': '', 'OTHER': '其他'}),
                 ('CITIES', [{**city, 'group': 'MISSING'}]), ('CITIES', [{**city, 'airports': ['nrt']}]),
                 ('CITIES', [city, {**city, 'id': 'ZZZ'}])]
        for name, value in cases:
            with self.subTest(name=name, value=str(value)[:60]), patch.object(d, name, value):
                with self.assertRaises(ServiceError):
                    d.validate_catalog(f.CONFIG)

    def test_city_can_override_its_country_group(self):
        self.assertEqual(d.group_of('JP', {'country': 'JP', 'group': 'OTHER'}), 'OTHER')

    def test_long_haul_regions_use_longer_trips(self):
        for name, spec in f.CONFIG['regions'].items():
            self.assertEqual(spec['trip_days'], [7, 21] if spec['long_haul'] else [3, 14], name)


class AllTimeLowTests(unittest.TestCase):
    def quote(self, price, **changes):
        fare = {'origin_airport': 'TPE', 'dest': 'TYO', 'dest_airport': 'NRT', 'depart': '2026-12-03',
                'return': '2026-12-09', 'price': price, **changes}
        return booking_quote(response(fare), fare, {fare['dest_airport']})[0]

    def test_cold_start_records_the_low_without_an_alert(self):
        lows, marked = records.compare({}, [self.quote(8000)], 100)
        self.assertFalse(marked[0]['is_new_record'])
        low = lows['TPE|TYO']
        self.assertEqual((low['price_twd'], low['depart_date'], low['return_date'], low['airline']),
                         (8000, '2026-12-03', '2026-12-09', 'CI'))
        self.assertTrue(low['observed_at'])

    def test_only_a_material_drop_is_a_record(self):
        lows, _ = records.compare({}, [self.quote(8000)], 100)
        for price, expected in [(8500, False), (8000, False), (7901, False), (7900, True), (6000, True)]:
            with self.subTest(price=price):
                after, marked = records.compare(lows, [self.quote(price)], 100)
                self.assertEqual(marked[0]['is_new_record'], expected)
                self.assertEqual(after['TPE|TYO']['price_twd'], min(8000, price))
                if expected:
                    self.assertEqual((marked[0]['previous_record'], marked[0]['record_saving']), (8000, 8000 - price))

    def test_airports_of_one_city_share_a_low_but_origins_do_not(self):
        lows, _ = records.compare({}, [self.quote(8000)], 100)
        _, marked = records.compare(lows, [self.quote(7000, dest_airport='HND')], 100)
        self.assertTrue(marked[0]['is_new_record'])
        _, marked = records.compare(lows, [self.quote(7000, origin_airport='RMQ')], 100)
        self.assertFalse(marked[0]['is_new_record'])

    def test_corrupt_low_is_rejected(self):
        good = records.compare({}, [self.quote(8000)], 100)[0]
        for change in ({'price_twd': 0}, {'price_twd': '8000'}, {'depart_date': 'bad'}, {'observed_at': '2026-10-23'}):
            broken = {'TPE|TYO': {**good['TPE|TYO'], **change}}
            with self.subTest(change=change), self.assertRaises(ServiceError):
                records.validate({records.LOWS: broken})
        with self.assertRaises(ServiceError):
            records.validate({records.LOWS: {'bad-key': good['TPE|TYO']}})

    def test_existing_verified_monitors_seed_lows_once(self):
        watchlist = {'TPE|HND|2026-12-03|2026-12-09': {'price': 9000, 'at': '2026-10-20T01:00:00+00:00', 'flights': ['JL 1', 'JL 2']},
                     'TPE|NRT|2026-12-05|2026-12-09': {'price': 8000, 'at': '2026-10-21T01:00:00+00:00', 'flights': ['CI 1', 'CI 2']}}
        lows = records.seed({}, watchlist)
        self.assertEqual((lows['TPE|TYO']['price_twd'], lows['TPE|TYO']['airline']), (8000, 'CI'))
        self.assertEqual(records.seed(lows, {}), lows)

    def test_city_outside_the_catalog_keeps_one_key_for_seed_and_quote(self):
        # Chengdu: city code CTU, airport TFU, and not listed in destinations.json.
        watchlist = {'RMQ|TFU|2027-06-01|2027-06-08': {'price': 21338, 'at': '2026-12-24T04:41:54+00:00', 'flights': ['GJ 1', 'GJ 2']}}
        aliases = price_history.airport_cities({'routes': {'RMQ|CTU': {'best': {'destination': 'TFU', 'city_id': 'CTU'}, 'latest': {}}}})
        lows = records.seed({}, watchlist, aliases)
        self.assertEqual(list(lows), ['RMQ|CTU'])
        quote = self.quote(20000, origin_airport='RMQ', dest='CTU', dest_airport='TFU')
        self.assertTrue(records.compare(lows, [quote], 100)[1][0]['is_new_record'])

    def test_lows_already_saved_under_an_airport_are_moved_to_the_city(self):
        low = {'price_twd': 21338, 'observed_at': '2026-12-24T04:41:54+00:00', 'depart_date': '2027-06-01', 'return_date': '2027-06-08', 'airline': 'GJ'}
        aliases = {'TFU': 'CTU'}
        self.assertEqual(records.seed({'RMQ|TFU': low}, {}, aliases), {'RMQ|CTU': low})
        cheaper = {**low, 'price_twd': 20000}
        self.assertEqual(records.seed({'RMQ|TFU': low, 'RMQ|CTU': cheaper}, {}, aliases), {'RMQ|CTU': cheaper})
        self.assertEqual(records.seed({'RMQ|TFU': cheaper, 'RMQ|CTU': low}, {}, aliases), {'RMQ|CTU': cheaper})

    def test_cache_low_is_read_from_the_existing_history_not_a_second_copy(self):
        history = {'routes': {'TPE|TYO': {'best': {'price': 5000, 'at': '2026-10-20T10:00+08:00', 'depart': '2026-12-01', 'return': '2026-12-05'}}}}
        self.assertEqual(price_history.cache_all_time_low(history, 'TPE|TYO'),
                         {'price_twd': 5000, 'observed_at': '2026-10-20T10:00+08:00',
                          'depart_date': '2026-12-01', 'return_date': '2026-12-05'})
        self.assertIsNone(price_history.cache_all_time_low(history, 'RMQ|TYO'))


class QuotaTests(unittest.TestCase):
    DAY = '2026-10-23'

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.limits = {'month_limit': 240, 'day_limit': 8, 'run_limit': 3, 'core_destinations': ['SEL'],
                       'record_jump_threshold_ratio': 1.05, 'jump_daily_limit': 1, 'core_recheck_days': 7, 'core_retry_days': 2}
        self.answer = self.without_bag

    def fare(self, airport, price, **changes):
        return {'origin_airport': 'TPE', 'dest_airport': airport, 'dest': airport, 'depart': '2026-12-03',
                'return': '2026-12-09', 'price': price, **changes}

    @staticmethod
    def without_bag(fare):
        return None, 'no-option-with-included-checked-bag'

    @staticmethod
    def with_bag(fare):
        return {**fare, 'verification': {'itinerary': [{'flight_number': 'CI 100'}, {'flight_number': 'CI 101'}]}}, 'verified'

    def verify(self, fares, lows, budget=3, day=DAY, bag_lows=None):
        answer = self.answer
        class Stub:
            used, flights = 0, ['CI 100', 'CI 101']
            def available(self):
                return budget - self.used
            def verify(self, fare):
                self.used += 3
                self.asked = fare
                return answer(fare)
        self.stub = stub = Stub()
        stub.day = day
        with patch.object(s, 'Provider', return_value=stub):
            _, audit = s.verify_candidates(fares, self.directory, self.limits, lows, bag_lows)
        return [(r['city'], r['tier']) for r in audit['records']], audit

    def test_jump_then_core_then_rotation(self):
        fares = [self.fare('NRT', 9000), self.fare('ICN', 9000), self.fare('KUL', 5000)]
        order, _ = self.verify(fares, {'TPE|KUL': 5000, 'TPE|TYO': 5000}, budget=9)
        self.assertEqual(order, [('KUL', 'jump'), ('SEL', 'core'), ('TYO', 'rotation')])

    def test_threshold_and_cold_start(self):
        fares = [self.fare('KUL', 5251), self.fare('BKK', 4000)]
        order, _ = self.verify(fares, {'TPE|KUL': 5000}, budget=6)
        self.assertNotIn('jump', [tier for _, tier in order])
        order, _ = self.verify([self.fare('KUL', 5250)], {'TPE|KUL': 5000}, day='2026-10-30')
        self.assertEqual(order, [('KUL', 'jump')])

    def test_deepest_jump_wins(self):
        fares = [self.fare('BKK', 5000), self.fare('KUL', 4000)]
        order, _ = self.verify(fares, {'TPE|BKK': 5000, 'TPE|KUL': 5000})
        self.assertEqual(order, [('KUL', 'jump')])

    def test_daily_jump_cap_leaves_quota_for_core_and_rotation(self):
        fares = [self.fare('KUL', 4000), self.fare('BKK', 4500), self.fare('ICN', 9000), self.fare('NRT', 9000)]
        lows = {'TPE|KUL': 5000, 'TPE|BKK': 5000}
        self.assertEqual(self.verify(fares, lows)[0], [('KUL', 'jump')])
        self.assertEqual(self.verify(fares, lows)[0], [('SEL', 'core')])
        # A new day allows one more jump, for another route; the core city was visited recently.
        self.assertEqual(self.verify(fares, lows, budget=6, day='2026-10-24')[0], [('BKK', 'jump'), ('TYO', 'rotation')])

    def test_a_cheaper_airline_on_the_same_dates_does_not_hide_one_that_includes_a_bag(self):
        other_dates = self.fare('KUL', 3000, airline='AK', depart='2026-12-04')
        order, audit = self.verify([self.fare('KUL', 4000, airline='AK'), self.fare('KUL', 9500, airline='CI'),
                                    self.fare('KUL', 9000, airline='BR'), other_dates], {})
        self.assertEqual((order, self.stub.asked['airline'], self.stub.asked['price']), ([('KUL', 'rotation')], 'BR', 9000))
        self.assertEqual(audit['records'][0]['flights'], ['CI 100', 'CI 101'])
        self.assertEqual(self.stub.asked['_first'], d.BAG_AIRLINES)

    def test_a_jump_compares_a_bag_airline_with_the_low_of_bag_airlines(self):
        cheap, bags = self.fare('KUL', 4000, airline='AK'), self.fare('BKK', 8000, airline='CI')
        lows = {'TPE|KUL': 4000, 'TPE|BKK': 3000}
        self.assertEqual(self.verify([cheap, bags], lows, bag_lows={'TPE|BKK': 7700})[0], [('BKK', 'jump')])
        # Not near its own low: the other airline's near-record is checked, as before.
        self.assertEqual(self.verify([cheap, bags], lows, bag_lows={'TPE|BKK': 7000}, day='2026-10-24')[0], [('KUL', 'jump')])
        # The live check starts with the airline whose price caused the jump.
        self.assertEqual((self.stub.asked['airline'], self.stub.asked['_first']), ('AK', {'AK'}))

    def test_the_list_decides_the_order_of_live_flights_never_the_result(self):
        def flight(number, price, token):
            return {'price': price, token: 'token', 'flights': [{'flight_number': number or None}]}
        def verify(visit, back=None, **candidate):
            def request(url, **kwargs):
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
                if '/account.json?' in url:
                    return {'plan_monthly_price': 0, 'total_searches_left': 250, 'this_month_usage': 0,
                            'searches_per_month': 250, 'plan_renewal_date': '2026-11-23'}
                if 'booking_token' in query:
                    page = response(fare)
                    page['booking_options'][0]['together']['baggage_prices'] = ['1 free carry-on']
                    return page
                if 'departure_token' in query:
                    rows = [flight(n, 1000, 'booking_token') for n in back or [n and n[:-1]+'1' for n in offered]]
                else:
                    rows = [flight(n, p, 'departure_token') for n, p in offered.items()]
                return {'search_metadata': {'status': 'Success'}, 'best_flights': rows}
            fare = {**d.label_fare(self.fare('NRT', 9000)), '_visit': visit, **candidate}
            offered = {'': 8000} if candidate.get('unnumbered') else {'IT 200': 5000, 'MM 300': 6000, 'CI 100': 9000, 'BR 400': 9500}
            with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'SERPAPI_KEY': 'fixture'}):
                provider = s.Provider(Path(directory), {**self.limits, 'run_limit': 6}, request=request)
                # Two checks in one run: each notes only its own flights.
                provider.verify(fare)
                return provider.verify(fare), provider.flights, provider.used
        # Airlines on the list first, then every other one on later visits; the return stays with the same airline.
        self.assertEqual([verify(n)[1] for n in range(4)], [['CI 100', 'CI 101'], ['BR 400', 'BR 401'], ['IT 200', 'IT 201'], ['MM 300', 'MM 301']])
        self.assertEqual(verify(0, _first={'IT'})[1], ['IT 200', 'IT 201'])
        self.assertEqual(verify(0, _preferred_flights=['MM 300', 'MM 301'])[1], ['MM 300', 'MM 301'])
        self.assertEqual(verify(0, unnumbered=True)[1], ['', ''])
        # No return with the same airline: stop before the third request of both checks, even for flights chosen before.
        for candidate in ({}, {'_preferred_flights': ['CI 100', 'IT 201']}):
            self.assertEqual(verify(0, back=['IT 201', 'BR 401'], **candidate), ((None, 'no-same-airline-return'), ['CI 100'], 4))
        self.assertEqual(d.STATUS_TEXT['no-same-airline-return'], '找不到同航空的直飛回程，已提早停止')
        # A booking page that joins two airlines keeps its own code and wording.
        self.assertEqual(d.STATUS_TEXT['mixed-airlines'], '去回程不同航空，無法確認雙向托運')
        # China Airlines is on the list, but this booking option names no checked bag.
        self.assertEqual(verify(0)[0], (None, 'no-option-with-included-checked-bag'))

    def test_a_route_checked_today_does_not_jump_again(self):
        self.limits['jump_daily_limit'] = 2
        fares = [self.fare('KUL', 4000), self.fare('KUL', 4100, depart='2026-12-04')]
        self.assertEqual(self.verify(fares, {'TPE|KUL': 5000})[0], [('KUL', 'jump')])
        self.assertEqual(self.verify([self.fare('KUL', 3000)], {'TPE|KUL': 5000})[0], [('KUL', 'rotation')])

    def tiers(self, fares, low=5000, **lows):
        """How Kuala Lumpur, the only city offered, gets its check on each day of October."""
        with tempfile.TemporaryDirectory() as folder, patch.object(self, 'directory', Path(folder)):
            return [self.verify(offered, {'TPE|KUL': low}, day=f'2026-10-{day}', **lows)[0][0][1] for day, offered in fares.items()]

    def test_a_route_checked_in_the_last_week_does_not_jump_again(self):
        kul = [self.fare('KUL', 5000)]
        self.assertEqual(self.tiers({23: kul, 29: kul}), ['jump', 'rotation'])
        self.assertEqual(self.tiers({23: kul, 30: kul}), ['jump', 'jump'])
        # A week after the jump, but only six days after the last check.
        self.assertEqual(self.tiers({23: kul, 24: kul, 30: kul}), ['jump', 'rotation', 'rotation'])

    def test_a_resting_route_jumps_again_once_it_is_300_cheaper(self):
        kul = [self.fare('KUL', 5000)]
        self.assertEqual(self.tiers({23: kul, 25: [self.fare('KUL', 4701)]}), ['jump', 'rotation'])
        self.assertEqual(self.tiers({23: kul, 25: [self.fare('KUL', 4700)]}), ['jump', 'jump'])

    def test_a_price_that_went_up_and_came_back_is_not_a_drop(self):
        kul = [self.fare('KUL', 5000)]
        # A check of the same dates replaces their record; a check of other dates adds one.
        for depart in ('2026-12-03', '2026-12-05'):
            with self.subTest(depart=depart):
                self.assertEqual(self.tiers({23: kul, 25: [self.fare('KUL', 5600, depart=depart)], 27: kul}), ['jump', 'rotation', 'rotation'])

    def test_a_drop_is_measured_from_the_lowest_price_of_the_route_not_of_the_checked_ticket(self):
        # The more expensive airline is checked, because it includes a bag. Prices of another route do not count.
        fares = [self.fare('KUL', 5000, airline='AK'), self.fare('KUL', 9000, airline='CI'),
                 self.fare('BKK', 3000, airline='AK'), self.fare('BKK', 4000, airline='CI')]
        _, audit = self.verify(fares, {})
        self.assertEqual(self.stub.asked['price'], 9000)
        self.assertEqual([(v['low'], v['bag_low']) for v in audit['visits'].values()], [(5000, 9000)])
        self.assertEqual(self.verify(fares, {'TPE|KUL': 5000}, day='2026-10-24')[0], [('BKK', 'rotation')])

    def test_a_cheap_airline_not_offered_before_must_make_the_route_300_cheaper(self):
        for price, tier in ((4701, 'rotation'), (4700, 'jump')):
            with self.subTest(price=price):
                offered = {23: [self.fare('KUL', 5000, airline='CI')], 24: [self.fare('KUL', price, airline='AK')]}
                self.assertEqual(self.tiers(offered, bag_lows={'TPE|KUL': 5000}), ['jump', tier])

    def test_a_cheap_airline_never_holds_back_a_low_of_one_that_includes_a_bag(self):
        cheap = self.fare('KUL', 5500, airline='AK')
        # A run without checks may have saved this low already, and the same offer often costs a few dollars more the next time.
        for low, depart in ((11000, '2026-12-03'), (9795, '2026-12-05')):
            with self.subTest(low=low, depart=depart):
                offers = [cheap, self.fare('KUL', 9800, airline='CI', depart=depart)]
                # The jump saves the price of the airline with a bag, so on the 26th it is not new any more.
                self.assertEqual(self.tiers({23: [cheap], 25: offers, 26: offers}, bag_lows={'TPE|KUL': low}), ['rotation', 'jump', 'rotation'])

    def test_an_airline_that_includes_a_bag_must_become_cheaper_than_itself(self):
        def offer(price):
            return [self.fare('KUL', 5000, airline='AK'), self.fare('KUL', price, airline='CI')]
        self.assertEqual(self.tiers({23: offer(9000), 24: offer(8701), 25: offer(8401)}, bag_lows={'TPE|KUL': 9000}), ['jump', 'rotation', 'jump'])
        self.assertEqual((self.stub.asked['airline'], self.stub.asked['price']), ('CI', 8401))

    def test_a_check_without_a_price_to_compare_with_lets_the_route_jump_once(self):
        kul, lows = [self.fare('KUL', 5000)], {'TPE|KUL': 5000}
        # No fare was known when these dates were checked.
        self.assertEqual(self.tiers({23: [self.fare('KUL', None, candidate_kind='probe')], 24: kul, 25: kul}), ['rotation', 'jump', 'rotation'])
        # Saved by a version that did not record prices yet.
        save_json(self.directory/'verification_audit.json', {'visits': {
            'TPE|KUL|2026-12-04|2026-12-09': {'at': '2026-10-22T00:00:00+00:00', 'day': '2026-10-22', 'count': 1}}})
        self.assertEqual([self.verify(kul, lows, day=day)[0] for day in ('2026-10-23', '2026-10-24')], [[('KUL', 'jump')], [('KUL', 'rotation')]])

    def test_a_check_that_got_no_answer_does_not_make_the_route_rest(self):
        kul, lows = [self.fare('KUL', 5000)], {'TPE|KUL': 5000}
        for interruption in (ServiceError('timeout'), KeyboardInterrupt()):
            with self.subTest(interruption=repr(interruption)), tempfile.TemporaryDirectory() as folder, patch.object(self, 'directory', Path(folder)):
                self.answer = Mock(side_effect=interruption)
                with contextlib.suppress(KeyboardInterrupt):
                    self.verify(kul, lows)
                self.answer = self.without_bag
                self.assertEqual(self.verify(kul, lows, day='2026-10-24')[0], [('KUL', 'jump')])
                self.assertEqual(self.verify(kul, lows, day='2026-10-25')[0], [('KUL', 'rotation')])

    def city_order(self, fares, days):
        """City that gets the only check on each of these days of October."""
        return [self.verify(fares, {}, day=f'2026-10-{day:02}')[0][0][0] for day in days]

    def test_the_city_checked_longest_ago_comes_first_not_the_one_with_fewest_turns(self):
        kul, bkk, nrt = (self.fare(airport, 5000) for airport in ('KUL', 'BKK', 'NRT'))
        self.city_order([kul], (1, 2))
        self.city_order([bkk], (3,))
        self.city_order([nrt], (4,))
        self.assertEqual(self.city_order([nrt, bkk, kul], range(5, 9)), ['KUL', 'BKK', 'TYO', 'KUL'])

    def test_a_city_never_checked_comes_before_all_others(self):
        kul, nrt, fuk = (self.fare(airport, 5000) for airport in ('KUL', 'NRT', 'FUK'))
        self.city_order([kul], (1,))
        # Japan has had the most turns, none of them for Fukuoka.
        self.city_order([nrt], (2, 3))
        self.assertEqual(self.city_order([kul, nrt, fuk], (4, 5)), ['FUK', 'KUL'])

    def test_every_check_is_a_turn_whatever_led_to_it_and_however_it_ended(self):
        han, bkk, icn, kul = (self.fare(airport, 5000) for airport in ('HAN', 'BKK', 'ICN', 'KUL'))
        tiers = [self.verify([han], {}, day='2026-10-01')[0], self.verify([bkk], {'TPE|BKK': 5000}, day='2026-10-02')[0]]
        self.answer = self.with_bag
        tiers.append(self.verify([icn], {}, day='2026-10-03')[0])
        self.answer = Mock(side_effect=ServiceError('timeout'))
        tiers.append(self.verify([kul], {}, day='2026-10-04')[0])
        self.assertEqual(tiers, [[('HAN', 'rotation')], [('BKK', 'jump')], [('SEL', 'core')], [('KUL', 'rotation')]])
        self.answer = self.without_bag
        self.assertEqual(self.city_order([han, bkk, icn, kul], range(5, 9)), ['HAN', 'BKK', 'SEL', 'KUL'])

    def test_a_check_from_an_airport_no_longer_searched_is_not_a_turn(self):
        kul, bkk = self.fare('KUL', 5000), self.fare('BKK', 5000)
        self.city_order([kul], (1,))
        self.city_order([{**bkk, 'origin_airport': 'RMQ'}], (2,))
        self.assertEqual(self.city_order([kul, bkk], (3,)), ['BKK'])

    def test_a_city_keeps_its_place_after_the_checked_trip_has_left(self):
        kul, bkk, han = (self.fare(airport, 5000) for airport in ('KUL', 'BKK', 'HAN'))
        left = {**kul, 'depart': '2026-10-10', 'return': '2026-10-14'}
        self.city_order([bkk], (1,))
        self.city_order([left], (2,))
        # This run is the first one after that departure.
        self.city_order([han], (11,))
        self.assertEqual(self.city_order([kul, bkk], (12, 13)), ['BKK', 'KUL'])

    def test_trips_that_have_left_are_forgotten_unless_they_were_the_last_check_of_their_route(self):
        left, leaves_today, later = 'TPE|KUL|2026-10-22|2026-10-26', 'TPE|KUL|2026-10-23|2026-10-27', 'TPE|KUL|2026-12-03|2026-12-09'
        last_of_its_route = 'TPE|BKK|2026-10-22|2026-10-26'
        visits = {left: {'day': '2026-10-01'}, leaves_today: {'day': '2026-10-02'}, later: {'day': '2026-10-03'}, last_of_its_route: {'day': '2026-10-01'}}
        self.assertEqual(set(without_departed(visits, '2026-10-23')), {leaves_today, later, last_of_its_route})

    def test_city_outside_the_catalog_does_not_jump_twice_a_day(self):
        self.limits['jump_daily_limit'] = 2
        fares = [self.fare('TFU', 4000, dest='CTU'), self.fare('TFU', 4100, dest='CTU', depart='2026-12-04')]
        lows = {'TPE|CTU': 5000}
        self.assertEqual(self.verify(fares, lows)[0], [('CTU', 'jump')])
        self.assertEqual(self.verify(fares, lows)[0], [('CTU', 'rotation')])
        visits = load_json(self.directory/'verification_audit.json', {})['visits']
        self.assertEqual(d.visited_routes(visits, self.DAY), {'TPE|CTU'})

    def test_return_flight_must_leave_from_the_airport_of_arrival(self):
        account = {'plan_monthly_price': 0, 'total_searches_left': 250, 'this_month_usage': 0,
                   'searches_per_month': 250, 'plan_renewal_date': '2026-11-23'}
        fare = d.label_fare(self.fare('NRT', 9000))
        def flight(origin, dest, price, token):
            return {'price': price, token: origin+'-'+dest, 'flights': [{'departure_airport': {'id': origin}, 'arrival_airport': {'id': dest}}]}
        def verify(returns):
            chosen = []
            def request(url, **kwargs):
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
                if '/account.json?' in url:
                    return account
                if 'booking_token' in query:
                    chosen.append(query['booking_token'][0])
                    return response(fare)
                rows = returns if 'departure_token' in query else [flight('TPE', 'NRT', 9000, 'departure_token')]
                return {'search_metadata': {'status': 'Success'}, 'best_flights': rows}
            with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'SERPAPI_KEY': 'fixture'}):
                return s.Provider(Path(directory), self.limits, request=request).verify(fare)[1], chosen
        haneda, narita = flight('HND', 'TPE', 5000, 'booking_token'), flight('NRT', 'TPE', 9000, 'booking_token')
        self.assertEqual(verify([haneda, narita]), ('verified', ['NRT-TPE']))
        # No matching return: stop before spending the third request.
        self.assertEqual(verify([haneda]), ('no-return-results', []))

    def test_revisiting_the_jumped_itinerary_does_not_refund_the_daily_cap(self):
        kul = self.fare('KUL', 4000)
        lows = {'TPE|KUL': 5000, 'TPE|BKK': 5000}
        self.assertEqual(self.verify([kul], lows)[0], [('KUL', 'jump')])
        self.assertEqual(self.verify([kul], lows)[0], [('KUL', 'rotation')])
        self.assertEqual(self.verify([self.fare('BKK', 4000)], lows)[0], [('BKK', 'rotation')])

    def core_check(self, day, seoul):
        """Departure of the Seoul trip checked that day, or None when Seoul rests and Kuala Lumpur gets the turn."""
        (order,), audit = self.verify([*seoul, self.fare('KUL', 9000)], {}, day=day)
        self.assertIn(order, [('SEL', 'core'), ('KUL', 'rotation')])
        return audit['records'][0]['candidate'].split('|')[2] if order[0] == 'SEL' else None

    def test_core_city_without_proof_rests_two_days_and_then_tries_other_dates(self):
        seoul = [self.fare('ICN', 7000, depart='2026-12-01'), self.fare('ICN', 8000, depart='2026-12-03'), self.fare('ICN', 9000, depart='2026-12-05')]
        checked = [self.core_check(f'2026-10-{day}', seoul) for day in range(23, 32)]
        # Once every date has failed, the one that failed longest ago comes first, not the cheapest.
        self.assertEqual(checked, ['2026-12-01', None, '2026-12-03', None, '2026-12-05', None, '2026-12-01', None, '2026-12-03'])

    def test_core_city_with_a_verified_bag_rests_a_week_and_then_the_same_ticket_is_checked(self):
        cheaper, verified = self.fare('ICN', 5000, depart='2026-12-04'), self.fare('ICN', 9000)
        self.answer = self.with_bag
        self.assertEqual(self.core_check('2026-10-23', [verified]), '2026-12-03')
        self.assertIsNone(self.core_check('2026-10-29', [cheaper, verified]))
        self.answer = self.without_bag
        self.assertEqual(self.core_check('2026-10-30', [cheaper, verified]), '2026-12-03')
        # That ticket has lost its proof, so it is no longer the first one to ask for.
        self.assertIsNone(self.core_check('2026-10-31', [cheaper, verified]))
        self.assertEqual(self.core_check('2026-11-01', [cheaper, verified]), '2026-12-04')

    def test_seoul_gets_its_turn_although_tokyo_and_osaka_keep_failing(self):
        self.limits['core_destinations'] = ['TYO', 'OSA', 'SEL']
        fares = [self.fare(airport, 9000) for airport in ('NRT', 'KIX', 'ICN')]
        checks = [self.verify(fares, {}, day=f'2026-10-{day:02}')[0] for day in range(1, 8)]
        # A failed city is due again after two days, so on the 3rd Tokyo could already take Seoul's first turn.
        self.assertEqual(checks, [[(city, 'core')] for city in ('TYO', 'OSA', 'SEL', 'TYO', 'OSA', 'SEL', 'TYO')])

    def test_only_checks_from_airports_still_searched_are_turns_of_a_core_city(self):
        self.limits['core_destinations'] = ['TYO', 'OSA']
        tokyo, osaka = self.fare('NRT', 9000), self.fare('KIX', 9000)
        from_taichung = {**tokyo, 'origin_airport': 'RMQ'}
        # Both are due on the 5th. Tokyo was checked after Osaka, but only from Taichung.
        for searched, first in (([tokyo, from_taichung, osaka], 'OSA'), ([tokyo, osaka], 'TYO')):
            with self.subTest(first=first), tempfile.TemporaryDirectory() as folder, patch.object(self, 'directory', Path(folder)):
                self.city_order([osaka], (1,))
                self.city_order([from_taichung], (3,))
                self.assertEqual(self.city_order(searched, (5,)), [first])

    def test_only_checks_from_airports_still_searched_let_a_core_city_rest(self):
        taichung, taoyuan = self.fare('ICN', 9000, origin_airport='RMQ'), self.fare('ICN', 9000)
        self.verify([taichung], {})
        self.assertEqual(self.verify([taichung, taoyuan], {})[0], [('SEL', 'rotation')])
        self.verify([taichung], {}, day='2026-11-23')
        self.assertEqual(self.verify([taoyuan], {}, day='2026-11-23')[0], [('SEL', 'core')])

    def test_the_same_dates_at_another_airport_of_the_city_are_not_new_dates(self):
        # One search covers Kansai and Kobe, so it would only repeat the check that just failed.
        self.limits['core_destinations'] = ['OSA']
        self.verify([self.fare('UKB', 7000)], {})
        _, audit = self.verify([self.fare('KIX', 7500), self.fare('KIX', 9000, depart='2026-12-05')], {}, day='2026-10-25')
        self.assertEqual(audit['records'][0]['candidate'], 'TPE|KIX|2026-12-05|2026-12-09')

    def test_the_latest_check_of_the_same_dates_decides_even_at_another_airport(self):
        self.limits['core_destinations'] = ['OSA']
        self.verify([self.fare('UKB', 7000)], {})
        self.answer = self.with_bag
        self.verify([self.fare('KIX', 7500)], {}, day='2026-10-25')
        self.assertEqual(self.verify([self.fare('KIX', 7500)], {}, day='2026-10-31')[0], [('OSA', 'rotation')])

    def test_a_check_that_was_interrupted_counts_as_not_passed(self):
        def interrupted(fare):
            raise KeyboardInterrupt
        self.answer = interrupted
        with self.assertRaises(KeyboardInterrupt):
            self.verify([self.fare('ICN', 9000)], {})
        visits = load_json(self.directory/'verification_audit.json', {})['visits']
        self.assertEqual([v['passed'] for v in visits.values()], [False])

    def test_core_revisits_the_verified_itinerary_so_history_accumulates(self):
        key = 'RMQ|ICN|2026-12-04|2026-12-09'
        save_json(self.directory/'verification_audit.json', {'visits': {}, 'watchlist': {
            key: {'price': 8000, 'at': '2026-10-01T00:00:00+00:00', 'flights': ['TW 1', 'TW 2']}}})
        fares = [self.fare('ICN', 5000), self.fare('ICN', None, origin_airport='RMQ', depart='2026-12-04', candidate_kind='monitor')]
        _, audit = self.verify(fares, {})
        self.assertEqual(audit['records'][0]['candidate'], key)

    def test_real_ledger_never_exceeds_run_or_day_limit(self):
        account = {'plan_monthly_price': 0, 'total_searches_left': 250, 'this_month_usage': 0,
                   'searches_per_month': 250, 'plan_renewal_date': '2026-11-23'}
        calls = []
        def request(url, **kwargs):
            if '/account.json?' in url:
                return account
            calls.append(url)
            return {'search_metadata': {'status': 'Success'}, 'best_flights': [
                {'price': 8000, 'flights': [{}], 'departure_token': 'a', 'booking_token': 'b'}]}
        cities = ['KUL', 'BKK', 'ICN', 'NRT', 'HAN', 'PUS']
        fares, lows = [self.fare(c, 4000) for c in cities], {'TPE|'+c: 5000 for c in ('KUL', 'BKK', 'HAN', 'PUS')}
        real = s.Provider
        with patch.dict(os.environ, {'SERPAPI_KEY': 'fixture'}), patch.object(s, 'Provider', lambda a, b: real(a, b, request=request)):
            for _ in range(5):
                before = len(calls)
                s.verify_candidates(fares, self.directory, self.limits, lows)
                self.assertLessEqual(len(calls)-before, self.limits['run_limit'])
        self.assertLessEqual(len(calls), self.limits['day_limit'])
        self.assertEqual(len(calls), 6)

    def test_documented_no_result_response_is_an_answer_not_a_failure(self):
        account = {'plan_monthly_price': 0, 'total_searches_left': 250, 'this_month_usage': 0,
                   'searches_per_month': 250, 'plan_renewal_date': '2026-11-23'}
        def verify(error, status='Success'):
            def request(url, **kwargs):
                return account if '/account.json?' in url else {'search_metadata': {'status': status}, 'error': error}
            with patch.dict(os.environ, {'SERPAPI_KEY': 'fixture'}):
                return s.Provider(self.directory, self.limits, request=request).verify(d.label_fare(self.fare('KUL', 1)))
        self.assertEqual(verify("Google Flights hasn't returned any results for this query."), (None, 'no-outbound-results'))
        for error, status in [('Invalid API key', 'Success'), ("Google Flights hasn't returned any results for this query.", 'Error')]:
            with self.assertRaises(ServiceError):
                verify(error, status)


class RecordRunTests(unittest.TestCase):
    """Whole-run behaviour: alerts, dedupe, persistence and suspected flags."""
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)/'data'
        self.config = copy.deepcopy(f.CONFIG)
        self.config.update(origins=['TPE', 'RMQ'], destinations=[])  # mechanism tests do not depend on personal choices
        self.config['origins'] = ['TPE']
        env = patch.dict(os.environ, {'TRAVELPAYOUTS_TOKEN': 'x', 'DISCORD_WEBHOOK_URL': WEBHOOK, 'GITHUB_EVENT_NAME': '',
                                      'GITHUB_RUN_ID': '', 'GITHUB_RUN_ATTEMPT': ''})
        env.start()
        self.addCleanup(env.stop)
        self.entries = []

    def scan(self, price, day='2026-10-23', mode='alert', cache_price=None, verified=True, hour=10, fail=False):
        today = dt.date.fromisoformat(day)
        paths = {n: self.data/v for n, v in [('BASELINE_FILE', 'b.json'), ('SEEN_FILE', 's.json'), ('STATE_FILE', 't.json'), ('LAST_RUN_FILE', 'l.json')]}
        self.entries = []
        def send(heading, entries, footer, on_sent):
            if fail:
                raise ServiceError('POST HTTP 404')
            self.entries = [text for key, text in entries if not key.startswith('manual-review|')]
            on_sent([key for key, _ in entries])
        def verify(plans, directory, limits, lows=None, bag_lows=None):
            fare = next(p for p in plans if p['candidate_kind'] == 'cache')
            quote = booking_quote(response({**fare, 'price': price}), fare, {fare['dest_airport']})[0]
            return ([quote] if verified else []), {'candidate_count': 1, 'attempted': int(verified), 'queries': 0}
        stamp = dt.datetime(today.year, today.month, today.day, hour, 17, tzinfo=f.TZ)
        class Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return stamp.astimezone(tz)
        row = {'origin': 'TPE', 'origin_airport': 'TPE', 'destination': 'TYO', 'destination_airport': 'NRT', 'price': cache_price or price,
               'departure_at': '2026-12-20T10:00:00+08:00', 'return_at': '2026-12-25T18:00:00+09:00', 'transfers': 0,
               'return_transfers': 0, 'airline': 'IT', 'flight_number': 200}
        with patch.multiple(f, ROOT=self.data.parent, DATA_DIR=self.data, CONFIG=self.config, TODAY=today, TODAY_S=day, CATALOG={},
                            FETCH_STATS={}, load_catalog=lambda dry: [], verify_candidates=verify, deliver=send, current_hour=lambda: hour,
                            ready_to_send=lambda fare: 'verification' in fare,
                            deliver_dashboard=lambda html: {'message_id': '1', 'filename': 'flight-prices.html'}, **paths):
            fare = f.normalize_fare(row, 'TPE', 'twd')
            with patch.object(f, 'fetch_direct_fares', return_value=([fare], [])), patch.object(f.dt, 'datetime', Clock), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                return f.main(['--mode', mode])

    def low(self):
        return load_json(self.data/'b.json', {})[records.LOWS]['TPE|TYO']['price_twd']

    def report(self):
        return load_json(self.data/'manual_review.json', {})

    def test_record_alert_beats_dedupe_only_when_broken_again(self):
        self.scan(8000)
        self.assertEqual(self.entries, [])
        self.scan(7950, '2026-10-24')
        self.assertEqual(self.entries, [])
        self.scan(7500, '2026-10-25')
        self.assertIn('🏆 破紀錄新低', self.entries[0])
        self.assertIn('原最低紀錄 NT$7,950 → 本次新低 NT$7,500（再省 NT$450）', self.entries[0])
        self.scan(7500, '2026-10-26')
        self.assertEqual(self.entries, [])
        self.scan(7400, '2026-10-26', hour=20)
        self.assertIn('原最低紀錄 NT$7,500 → 本次新低 NT$7,400', self.entries[0])
        self.assertEqual(self.low(), 7400)
        fares = self.report()['verified_fares']
        self.assertEqual([(x['origin'], x['city_name'], x['price'], x['airline']) for x in fares], [('TPE', '東京', 7400, '華航')])
        self.assertIn('checked bag', fares[0]['baggage'])
        self.assertEqual(load_json(self.data/'b.json', {})[records.FARES][0]['price'], 7400)
        saved = load_json(self.data/'b.json', {})[records.CHECKS]
        self.assertEqual(len([c for c in saved if c['city_id'] == 'TYO' and c['price'] == 7400]), 1)
        # Out of scope means hidden from the report, never dropped from the saved history.
        hidden = {(c['origin'], c['city_id']) for c in saved} - {(c['origin'], c['city_id']) for c in self.report()['verified_checks']}
        self.assertIn(('TPE', 'BNE'), hidden)
        self.assertIn(('RMQ', 'SEL'), hidden)
        self.assertNotIn(('TPE', 'TYO'), hidden)
        # 2026-12-20 (Sun) to 12-25 (holiday): four leave days; the fixture flies 09:00 both ways.
        self.assertIn('請假 4 天（行憲紀念日連假）｜連假可飛', self.entries[0])

    def test_failed_delivery_keeps_the_old_record_so_the_alert_is_retried(self):
        self.scan(8000)
        self.assertEqual(self.scan(7000, '2026-10-24', fail=True), 1)
        self.assertEqual(self.low(), 8000)
        self.scan(7000, '2026-10-24', hour=20)
        self.assertIn('🏆 破紀錄新低', self.entries[0])
        self.assertEqual(self.low(), 7000)

    def test_later_run_on_the_same_day_keeps_todays_baseline(self):
        self.scan(8000)
        before = {k: v for k, v in load_json(self.data/'b.json', {}).items() if '|' in k}
        self.assertEqual(len(before), 1)
        self.scan(8000, hour=12, verified=False)
        after = {k: v for k, v in load_json(self.data/'b.json', {}).items() if '|' in k}
        self.assertEqual(after, before)

    def test_unverified_cache_record_is_flagged_all_day_and_cleared_by_a_check(self):
        def flag():
            return self.report()['route_comparisons'][0]['current'].get('suspected_record_low')
        self.scan(8000, verified=False)
        self.assertFalse(flag())
        self.scan(8000, '2026-10-24', cache_price=7950, verified=False)
        self.assertFalse(flag())
        for hour in (8, 12):
            self.scan(8000, '2026-10-25', cache_price=7000, verified=False, hour=hour)
            self.assertTrue(flag())
        self.assertIn('⚡ 疑似破紀錄（待確認托運）', (self.data/'manual_review.md').read_text(encoding='utf-8'))
        save_json(self.data/'verification_audit.json', {'visits': {'TPE|NRT|2026-12-20|2026-12-25': {'at': 'x', 'day': '2026-10-25', 'count': 1}}})
        self.scan(8000, '2026-10-25', cache_price=7000, verified=False, hour=20)
        self.assertFalse(flag())


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.config = copy.deepcopy(f.CONFIG)
        self.config.update(origins=['TPE', 'RMQ'], destinations=[])  # mechanism tests do not depend on personal choices
        patcher = patch.object(f, 'CONFIG', self.config)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_defaults_are_valid_and_bad_values_are_not(self):
        f.validate_config()
        cases = [('verification', 'core_destinations', ['tyo']), ('verification', 'core_destinations', ['ZZZ']),
                 ('verification', 'record_jump_threshold_ratio', 0.9), ('verification', 'jump_daily_limit', -1),
                 ('verification', 'core_recheck_days', 0), ('verification', 'core_retry_days', 0),
                 ('verification', 'jump_recheck_days', 0), ('verification', 'jump_min_drop_twd', 0), ('ranking', 'min_record_drop_twd', 0)]
        for section, key, value in cases:
            with self.subTest(key=key, value=value):
                original = self.config[section][key]
                self.config[section][key] = value
                with self.assertRaises(ServiceError):
                    f.validate_config()
                self.config[section][key] = original

    def test_cache_only_origin_is_observed_but_never_planned_for_serpapi(self):
        self.config['cache_only_origins'] = ['KHH']
        f.validate_config()
        row = {'origin': 'KHH', 'origin_airport': 'KHH', 'destination': 'TYO', 'destination_airport': 'NRT', 'price': 5000,
               'departure_at': (f.TODAY+dt.timedelta(days=30)).isoformat(), 'return_at': (f.TODAY+dt.timedelta(days=35)).isoformat(),
               'transfers': 0, 'return_transfers': 0, 'airline': 'IT', 'flight_number': 1}
        fare = f.normalize_fare(row, 'KHH', 'twd')
        self.assertEqual(fare['origin_airport'], 'KHH')
        plans = d.build_search_plans([fare], self.config, f.TODAY, f.trip_ok)
        self.assertEqual({p['origin_airport'] for p in plans}, {'TPE', 'RMQ'})
        report = f.manual_review.build_report([fare], '2026-10-23T10:17+08:00', name=str, airline_name=str)
        state, _ = price_history.observe({}, report)
        price_history.validate(state)
        self.assertIn('KHH|TYO', state['routes'])

    def test_cache_only_origin_must_be_supported_and_separate(self):
        for value in (['TPE'], ['LAX'], 'KHH'):
            self.config['cache_only_origins'] = value
            with self.subTest(value=value), self.assertRaises(ServiceError):
                f.validate_config()


if __name__ == '__main__':
    unittest.main()
