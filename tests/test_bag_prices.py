"""Cached fares of airlines whose cheapest economy fare officially includes a checked bag."""
import copy
import datetime as dt
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import bag_prices as bags
import destination_search as d
import flight_watch as f
import price_dashboard as board
import public_site
from price_history import observe
from runtime import ServiceError, load_json

ROOT = Path(__file__).resolve().parents[1]
AT = '2026-12-24T12:00+08:00'


def fare(airline='CI', price=9000, **changes):
    return {'origin_airport': 'TPE', 'dest': 'TYO', 'dest_airport': 'NRT', 'depart': '2027-02-04', 'return': '2027-02-08',
            'price': price, 'airline': airline, 'flight': '100', 'departure_at': '2027-02-04T09:00:00+08:00',
            'return_at': '2027-02-08T15:00:00+09:00', 'region': '日本', **changes}


def rows(*fares, at=AT):
    return bags.rows(fares, at, name=lambda c: 'n-'+c, airline_name=lambda c: 'a-'+c)


class RuleTests(unittest.TestCase):
    def test_every_rule_has_an_official_source_and_allowance(self):
        self.assertLessEqual({'CI', 'BR', 'JX'}, set(bags.RULES))
        for code, rule in bags.RULES.items():
            with self.subTest(code=code):
                self.assertRegex(rule['source'], r'^https://')
                self.assertGreater(rule['kg'], 0)
                dt.date.fromisoformat(rule['checked_on'])
        # Low-cost carriers, and full-service ones whose cheapest fare has no bag.
        self.assertFalse(set(bags.RULES) & {'IT', 'MM', 'TR', 'VJ', 'EY', 'MF', 'UA'})

    def test_only_listed_airlines_and_the_cheapest_of_each_date_are_kept(self):
        found = rows(fare('IT', 5000), fare('EY', 5100), fare('CI', 9000), fare('CI', 8800), fare('JX', 9300), fare('BR', 9500, depart='2027-02-03'),
                     fare('CI', 7000, candidate_kind='probe'), fare('CI', None))
        self.assertEqual([(r['airline'], r['price']) for r in found], [('a-CI', 8800), ('a-BR', 9500)])
        self.assertEqual((found[0]['city_id'], found[0]['city_name'], found[0]['bag_text']), ('TYO', d.BY_CODE['TYO']['name'], '每程至少 1 件 23 公斤'))


class HistoryTests(unittest.TestCase):
    def test_daily_lows_and_seen_dates_accumulate(self):
        state = bags.observe({}, rows(fare(price=9000), at='2026-12-23T12:00+08:00'), '2026-12-23T12:00+08:00')
        state = bags.observe(state, rows(fare(price=8000), fare('BR', 8500, depart='2027-03-01', **{'return': '2027-03-05'})), AT)
        self.assertEqual(state['daily']['TPE|TYO'], {'2026-12-23': 9000, '2026-12-24': 8000})
        # The same trip keeps its latest price; a later, dearer run never raises the day's low.
        self.assertEqual(sorted(r['price'] for r in state['seen']), [8000, 8500])
        state = bags.observe(state, rows(fare(price=8700)), AT)
        self.assertEqual(state['daily']['TPE|TYO']['2026-12-24'], 8000)
        published = bags.published(state, AT)
        self.assertEqual({r['price']: r['price_tier'] for r in published}, {8700: '合理', 8500: '合理'})

    def test_a_date_pair_keeps_one_row_whatever_the_airline(self):
        earlier, dearer = rows(fare('BR', 8000), at='2026-12-23T12:00+08:00'), rows(fare('BR', 9900), fare('JX', 9300))
        state = bags.observe(bags.observe({}, earlier, '2026-12-23T12:00+08:00'), dearer, AT)
        self.assertEqual([(r['airline'], r['price']) for r in state['seen']], [('a-JX', 9300)])
        # States saved until 2026-12-24 may hold one row per airline: the latest wins, then the cheapest.
        old = {'version': 1, 'daily': state['daily'], 'seen': [*earlier, *rows(fare('JX', 9300)), *rows(fare('BR', 9900))]}
        self.assertEqual([(r['airline'], r['price']) for r in bags.observe(old, [], AT)['seen']], [('a-JX', 9300)])

    def test_every_price_is_compared_with_the_route_history(self):
        def published(price, **daily):
            state = bags.observe({}, rows(fare(price=price)), AT)
            state['daily']['TPE|TYO'].update({day.replace('_', '-')[1:]: p for day, p in daily.items()})
            row = bags.published(state, AT)[0]
            return row['hist_low_price'], row['hist_low_day'], row['hist_status']
        self.assertEqual(published(9000), (9000, '2026-12-24', 'first'))
        self.assertEqual(published(9000, d2026_11_01=8000, d2026_11_02=9500), (8000, '2026-11-01', 'higher'))
        self.assertEqual(published(8000, d2026_11_01=8000), (8000, '2026-11-01', 'equal'))
        self.assertEqual(published(7000, d2026_11_01=8000), (7000, '2026-12-24', 'new-low'))

    def test_lowest_price_of_each_route_covers_every_day(self):
        self.assertEqual(bags.lows({}), {})
        self.assertEqual(bags.lows({'version': 1, 'seen': [], 'daily': {'TPE|TYO': {'2026-12-01': 7000, '2026-12-24': 9000}}}), {'TPE|TYO': 7000})

    def test_departed_and_old_observations_are_dropped(self):
        early = rows(fare(depart='2026-12-23'), fare(depart='2027-03-01', **{'return': '2027-03-05'}), at='2026-11-01T12:00+08:00')
        state = bags.observe({}, early, '2026-11-01T12:00+08:00')
        self.assertEqual(len(state['seen']), 2)
        self.assertEqual(bags.observe(state, [], AT)['seen'], [])

    def test_damaged_history_is_refused_and_the_seed_is_valid(self):
        for bad in ({'version': 2}, {'version': 1, 'daily': {'X': {}}, 'seen': []}, {'version': 1, 'daily': {'TPE|TYO': {'2026-12-24': 0}}, 'seen': []},
                    {'version': 1, 'daily': {}, 'seen': [{'price': 1}]}, []):
            with self.subTest(bad=str(bad)), self.assertRaises(ServiceError):
                bags.observe(bad, [], AT)
        seed = load_json(ROOT/'bag_history_seed.json', {})
        self.assertGreater(len(bags.observe(seed, [], AT)['daily']), 20)

    def test_best_per_route_ignores_prices_older_than_two_days(self):
        old = rows(fare(price=5000, depart='2027-04-01', **{'return': '2027-04-05'}), at='2026-12-20T12:00+08:00')
        report = {'at': AT, 'bag_dates': [*old, *rows(fare(price=8000), fare('BR', 7000))]}
        self.assertEqual([r['price'] for r in bags.cheapest(report)], [7000])


class PublicBagTests(unittest.TestCase):
    def test_public_rows_have_known_fields_and_official_sources_only(self):
        quote = dict(origin='TPE', origin_name='台北桃園', city_id='TYO', city_name='東京', destination='NRT', depart='2027-02-04',
                     price=5000, airline='x', outbound_flight='x', source_observed_at='x', baggage_status='unconfirmed', source='x', links={}, **{'return': '2027-02-08'})
        _, report = observe({}, {'at': AT, 'run_id': '1', 'cities': [{'id': 'TYO', 'name': '東京', 'options': [quote]}], 'route_quotes': [quote], 'source_candidates': 1, 'options_count': 0, 'source_errors': []})
        row = {**rows(fare())[0], 'token': 'private-row'}
        report['bag_dates'] = [row]
        clean = public_site.public_report(report)['bag_dates'][0]
        self.assertEqual((clean['price'], clean['group_id'], clean['rule_source']), (9000, 'JP', bags.RULES['CI']['source']))
        self.assertNotIn('private-', json.dumps(clean))
        self.assertIsNone(public_site.public_report({**report, 'bag_dates': [{**row, 'rule_source': 'https://evil.test/'}]})['bag_dates'][0]['rule_source'])
        for change in ({'price': 0}, {'depart': 'x'}, {'observed_at': 'x'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                public_site.public_report({**report, 'bag_dates': [{**row, **change}]})


class ScopeTests(unittest.TestCase):
    def test_excluded_countries_are_neither_fetched_nor_searched(self):
        self.assertLessEqual({'AU', 'CZ', 'PL', 'HU'}, set(f.CONFIG['excluded_countries']))
        ticket = {'origin': 'TPE', 'origin_airport': 'TPE', 'destination': 'SYD', 'destination_airport': 'SYD', 'price': 20000, 'airline': 'CI',
                  'departure_at': '2027-02-04T09:00:00+08:00', 'return_at': '2027-02-14T09:00:00+08:00', 'transfers': 0, 'return_transfers': 0}
        self.assertIsNone(f.normalize_fare(ticket, 'TPE'))
        with patch.dict(f.CONFIG, {'destinations': []}):
            self.assertIsNone(f.normalize_fare(ticket, 'TPE'))
        with patch.dict(f.CONFIG, {'destinations': [], 'excluded_countries': []}):
            self.assertIsNotNone(f.normalize_fare(ticket, 'TPE'))
        def cities(config):
            return {p['destination_city'] for p in d.build_search_plans([], config, dt.date(2026, 12, 24), lambda x: (True, x['days']))}
        self.assertLessEqual({'TYO', 'SEL'}, cities(f.CONFIG))
        self.assertEqual(cities({**f.CONFIG, 'excluded_countries': ['JP']}) & {'TYO', 'SEL'}, {'SEL'})

    def test_only_popular_cities_from_taoyuan_are_shown(self):
        self.assertEqual(f.CONFIG['origins'], ['TPE'])
        self.assertLessEqual({'TYO', 'SEL', 'PUS', 'CJU', 'BKK', 'MNL', 'CEB'}, set(f.CONFIG['destinations']))
        self.assertFalse(f.hidden('TPE', 'TYO'))
        for origin, city in [('RMQ', 'TYO'), ('TPE', 'AOJ'), ('TPE', 'CRK'), ('TPE', 'SYD')]:
            self.assertTrue(f.hidden(origin, city), (origin, city))
        ticket = {'origin': 'TPE', 'origin_airport': 'TPE', 'destination': 'MNL', 'destination_airport': 'MNL', 'price': 5000, 'airline': 'CI',
                  'departure_at': '2027-02-04T09:00:00+08:00', 'return_at': '2027-02-09T09:00:00+08:00', 'transfers': 0, 'return_transfers': 0}
        self.assertIsNotNone(f.normalize_fare(ticket, 'TPE'))
        self.assertIsNone(f.normalize_fare({**ticket, 'destination': 'CRK', 'destination_airport': 'CRK'}, 'TPE'))

    def test_quota_goes_to_airlines_that_include_a_bag_first(self):
        base = dict(days=5, country_code='JP', candidate_kind='cache')
        plans = [d.label_fare(fare('IT', 5000, **base)), d.label_fare(fare('CI', 9000, depart='2027-02-11', **base))]
        self.assertEqual(d.DestinationQueue(plans, {}).choose()['airline'], 'CI')
