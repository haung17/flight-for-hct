"""Phase 3: 90-day price position, verified deals, public allowlist and RSS."""
import copy
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

import price_dashboard as board
import public_site
import verified_records as records
from price_history import observe
from runtime import ServiceError

ROOT = Path(__file__).resolve().parents[1]

ITEM = dict(origin='TPE', origin_name='台北桃園', city_id='TYO', city_name='東京', destination='NRT', depart='2027-02-04',
            price=5000, airline='測試', source_observed_at='2026-12-24', baggage_status='unconfirmed',
            departure_time='2027-02-04 10:00 UTC+0800', return_time='2027-02-08 18:00 UTC+0900',
            links={'google': 'https://www.google.com/travel/flights?q=x'}, **{'return': '2027-02-08'})


def report(price=5000, at='2026-12-24T10:17+08:00', **changes):
    item = {**ITEM, 'price': price, **changes}
    return dict(at=at, run_id='private-'+at, run_attempt='1', route_quotes=[item], source_candidates=1, options_count=1,
                source_errors=[], cities=[dict(id=item['city_id'], name=item['city_name'], options=[copy.deepcopy(item)])])


def deal(**changes):
    return {'origin': 'TPE', 'origin_name': '台北桃園', 'city_id': 'TYO', 'city_name': '東京 <A&B>', 'destination': 'NRT',
            'depart': '2027-02-04', 'return': '2027-02-08', 'price': 7400, 'airline': '華航', 'flight': 'CI 100 / CI 101',
            'departure_time': '2027-02-04 10:00', 'return_time': '2027-02-08 18:00', 'seller': '測試賣家',
            'baggage': '1 free checked bag', 'checked_at': '2026-12-24T02:20:00+00:00', 'is_new_record': True,
            'previous_record': 7900, 'record_saving': 500, 'base': None,
            'link': 'https://www.google.com/travel/flights/booking?tfs=a&hl=en', **changes}


class PriceStatsTests(unittest.TestCase):
    def stats(self, prices, current, end='2026-12-24'):
        last = dt.date.fromisoformat(end)
        daily = {(last-dt.timedelta(days=n)).isoformat(): {'price': p} for n, p in enumerate(reversed(prices))}
        return board.price_stats(daily, current, end)

    def test_position_and_tier_boundaries(self):
        for price, percentile, tier in [(1000, 0, '低檔'), (1250, 25, '低檔'), (1260, 26, '合理'), (1750, 75, '合理'),
                                        (1760, 76, '偏高'), (2000, 100, '偏高'), (900, 0, '低檔'), (2500, 100, '偏高')]:
            with self.subTest(price=price):
                r = self.stats([1000, 2000], price)
                self.assertEqual((r['hist_min_90d'], r['hist_max_90d'], r['hist_percentile'], r['price_tier']), (1000, 2000, percentile, tier))

    def test_only_the_last_90_days_count(self):
        daily = {'2026-09-25': {'price': 100}, '2026-09-26': {'price': 1000}, '2026-12-24': {'price': 2000}}
        self.assertEqual(board.price_stats(daily, 1500, '2026-12-24')['hist_min_90d'], 1000)

    def test_too_few_or_flat_samples_do_not_claim_a_bargain(self):
        self.assertEqual((self.stats([1000], 1000)['price_tier'], self.stats([1000], 1000)['hist_percentile']), (None, None))
        self.assertEqual(self.stats([1000, 1000], 1000)['price_tier'], '合理')

    def test_trend_is_short_flat_and_in_date_order(self):
        self.assertEqual(self.stats([3, 1, 2], 2)['trend_points'], '3,1,2')
        self.assertEqual(len(self.stats(list(range(1, 60)), 2)['trend_points'].split(',')), 30)

    def test_prepare_adds_stats_and_region_to_an_older_saved_report(self):
        state, _ = observe({}, report(8000, '2026-12-23T10:17+08:00'))
        _, saved = observe(state, report(5000))
        before = copy.deepcopy(saved)
        ready = board.prepare(saved)
        self.assertEqual(saved, before)
        for item in (ready['cities'][0]['options'][0], ready['route_quotes'][0], ready['route_comparisons'][0]['current']):
            self.assertEqual((item['price_tier'], item['group_id'], item['leave_days']), ('低檔', 'JP', 0))
        self.assertEqual(ready['route_comparisons'][0]['current']['trend_points'], '8000,5000')
        self.assertEqual(ready['groups'][0], {'id': 'JP', 'name': '日本'})
        self.assertEqual(ready['verified_deals'], [])
        self.assertEqual(board.prepare(ready), ready)


class DealBookTests(unittest.TestCase):
    def test_recent_unique_future_deals_newest_first(self):
        old = deal(checked_at='2026-12-01T00:00:00+00:00', depart='2027-02-05')
        gone = deal(depart='2026-12-23')
        previous = deal(price=7500, checked_at='2026-12-23T00:00:00+00:00')
        other = deal(city_id='SEL', checked_at='2026-12-24T01:00:00+00:00')
        kept = records.keep_deals([old, gone, previous, other], [deal()], '2026-12-24')
        self.assertEqual([(d['city_id'], d['price']) for d in kept], [('TYO', 7400), ('SEL', 7400)])

    def test_every_checked_fare_stays_until_departure(self):
        old = deal(checked_at='2026-11-01T00:00:00+00:00', depart='2027-02-05')
        gone = deal(depart='2026-12-23')
        kept = records.keep_fares([old, gone], [deal()], '2026-12-24')
        self.assertEqual([d['depart'] for d in kept], ['2027-02-04', '2027-02-05'])

    def test_fare_that_lost_its_baggage_option_is_removed(self):
        def record(status, *flights):
            return [{'candidate': 'TPE|NRT|2027-02-04|2027-02-08', 'status': status, 'flights': [*flights] or deal()['flight'].split(' / ')}]
        self.assertEqual(records.keep_fares([deal()], [], '2026-12-24', record('no-option-with-included-checked-bag')), [])
        # Another flight on the same dates without a bag says nothing about this one.
        self.assertEqual(len(records.keep_fares([deal()], [], '2026-12-24', record('no-option-with-included-checked-bag', 'IT 200', 'IT 201'))), 1)
        # An outage or an unmatched flight says nothing about baggage.
        self.assertEqual(len(records.keep_fares([deal()], [], '2026-12-24', record('itinerary-unconfirmed'))), 1)

    def test_every_check_is_kept_even_after_departure(self):
        old = deal(price=8000, checked_at='2026-11-01T00:00:00+00:00', depart='2026-12-01')
        kept = records.add_checks([old], [deal(token='private'), deal(price=9000, checked_at='2026-12-25T00:00:00+00:00')])
        self.assertEqual([c['price'] for c in kept], [8000, 7400, 9000])
        self.assertNotIn('token', kept[1])
        # Saving the same check twice must not count it twice.
        self.assertEqual(records.add_checks(kept, [deal()]), kept)
        with self.assertRaises(ServiceError):
            records.validate({records.CHECKS: [{**kept[0], 'price': 0}]})

    def test_a_check_without_proof_for_both_airlines_leaves_the_history(self):
        busan = deal(city_id='PUS', price=12405, checked_at='2026-10-31T08:25:04.142151+00:00')
        self.assertEqual([c['price'] for c in records.add_checks([busan, deal()], [])], [7400])

    def test_recovered_history_is_valid_and_complete(self):
        entries = json.loads((ROOT/'verified_checks_seed.json').read_text(encoding='utf-8'))
        self.assertEqual([key for key, check in entries if len({flight[:2] for flight in check['flights']}) > 1], [])
        fares = records.recover_fares(entries, {}, name=str, airline_name=str)
        kept = records.add_checks([], fares)
        records.validate({records.CHECKS: kept})
        self.assertEqual((len(kept), len({(c['origin'], c['city_id']) for c in kept})), (25, 22))

    def test_older_checks_are_recovered_from_the_monitor_list(self):
        watchlist = {'RMQ|TFU|2027-06-01|2027-06-08': {'price': 21338, 'at': '2026-12-24T04:41:54+00:00', 'flights': ['GJ 8302', 'GJ 8301']}}
        fare = records.recover_fares(watchlist.items(), {'TFU': 'CTU'}, name=lambda c: 'n-'+c, airline_name=lambda c: 'a-'+c)[0]
        self.assertEqual((fare['origin'], fare['city_id'], fare['destination'], fare['price'], fare['flight'], fare['airline']),
                         ('RMQ', 'CTU', 'TFU', 21338, 'GJ 8302 / GJ 8301', 'a-GJ'))
        self.assertIn('/rmq/tfu/270601/270608/', fare['links']['skyscanner'])
        records.validate({records.FARES: [fare]})

    def test_corrupt_deals_stop_the_run(self):
        records.validate({records.DEALS: [deal()]})
        for bad in ('x', ['x'], [deal(price=0)], [deal(checked_at='2026-12-24')], [deal(depart='soon')]):
            with self.subTest(bad=str(bad)[:40]), self.assertRaises(ServiceError):
                records.validate({records.DEALS: bad})


class PublicTests(unittest.TestCase):
    def source(self, *deals):
        ready = observe({}, report())[1]
        ready['verified_deals'] = list(deals)
        return ready

    def build(self, *deals):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)/'site'
            public = public_site.build(self.source(*deals), output)
            return public, (output/'index.html').read_text(encoding='utf-8'), (output/'deals.xml').read_text(encoding='utf-8')

    def test_new_fields_are_public_and_private_ones_are_not(self):
        source = self.source(deal(token='private-deal', search_id='private-search'))
        source['cities'][0]['options'][0]['trip_tags_text'] = 'x'
        clean = public_site.public_report(source)
        item = clean['cities'][0]['options'][0]
        for field in ('leave_days', 'trip_tags_text', 'time_band_text', 'price_tier', 'hist_min_90d', 'hist_max_90d', 'suspected_record_low'):
            self.assertIn(field, public_site.QUOTE_FIELDS)
        self.assertEqual(item['leave_days'], 0)
        self.assertNotIn('private-', json.dumps(clean))
        self.assertTrue(clean['verified_deals'][0]['is_new_record'])

    def test_baggage_fares_are_public_with_known_fields_and_safe_links(self):
        source = self.source()
        links = {'google': 'https://www.google.com/travel/flights?q=x', 'evil': 'https://evil.test/'}
        source['verified_fares'] = [deal(token='private-fare', links=links)]
        clean = public_site.public_report(source)
        fare = clean['verified_fares'][0]
        self.assertEqual((fare['price'], fare['group_id'], fare['baggage'], list(fare['links'])), (7400, 'JP', '1 free checked bag', ['google']))
        self.assertNotIn('private-', json.dumps(clean))
        for change in ({'price': 0}, {'depart': 'x'}, {'checked_at': '2026-12-24'}, {'airline': ['x']}):
            source['verified_fares'] = [deal(**change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                public_site.public_report(source)
        self.assertEqual(public_site.public_report(self.source())['verified_fares'], [])

    def test_check_history_is_public_with_known_fields_only(self):
        source = self.source()
        source['verified_checks'] = [deal(token='private-check', links={'evil': 'https://evil.test/'})]
        clean = public_site.public_report(source)
        self.assertEqual((clean['verified_checks'][0]['price'], clean['verified_checks'][0]['group_id']), (7400, 'JP'))
        self.assertNotIn('private-', json.dumps(clean))
        self.assertNotIn('evil', json.dumps(clean))
        for change in ({'price': 0}, {'depart': 'x'}, {'checked_at': '2026-12-24'}, {'airline': ['x']}):
            source['verified_checks'] = [deal(**change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                public_site.public_report(source)
        self.assertEqual(public_site.public_report(self.source())['verified_checks'], [])

    def test_nested_or_nonfinite_values_are_refused(self):
        for bad in (deal(seller={'a': 1}), deal(price=float('nan')), deal(price=-1), deal(base=float('inf'))):
            with self.assertRaises(ValueError):
                public_site.public_report(self.source(bad))

    def test_rss_is_valid_complete_and_escaped(self):
        public, html, xml = self.build(deal(), deal(city_id='SEL', city_name='首爾', is_new_record=False, previous_record=None, record_saving=0, base=9000))
        root = ET.fromstring(xml)
        self.assertEqual((root.tag, root.get('version')), ('rss', '2.0'))
        items = root.findall('channel/item')
        self.assertEqual(len(items), 2)
        title, text = items[0].findtext('title'), items[0].findtext('description')
        for expected in ('破紀錄新低', '台北桃園', '東京 <A&B>', 'NT$7,400'):
            self.assertIn(expected, title)
        for expected in ('2027-02-04', '2027-02-08', '含托運總價 NT$7,400', '請假 0 天', '原最低紀錄 NT$7,900'):
            self.assertIn(expected, text)
        self.assertEqual(items[0].findtext('link'), 'https://www.google.com/travel/flights/booking?tfs=a&hl=en')
        self.assertEqual(items[0].findtext('pubDate'), 'Thu, 24 Dec 2026 02:20:00 +0000')
        self.assertIn('降價', items[1].findtext('title'))
        self.assertNotEqual(items[0].findtext('guid'), items[1].findtext('guid'))
        self.assertIn('<link rel="alternate" type="application/rss+xml" title="台灣出發機票：已驗證降價與破紀錄" href="deals.xml">', html)

    def test_feed_is_valid_when_empty_and_never_contains_cached_prices(self):
        _, _, xml = self.build()
        self.assertEqual(ET.fromstring(xml).findall('channel/item'), [])
        self.assertNotIn('5,000', xml)

    def test_unsafe_links_and_control_characters_are_removed(self):
        public, _, xml = self.build(deal(link='https://evil.test/travel/flights', seller='a\x00b\x0b'))
        self.assertIsNone(public['verified_deals'][0]['link'])
        self.assertEqual(ET.fromstring(xml).findtext('channel/item/link'), public_site.SITE)


if __name__ == '__main__':
    unittest.main()
