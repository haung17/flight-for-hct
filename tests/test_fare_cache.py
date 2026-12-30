"""How the fare cache is asked: by month to find dates, then by exact dates to see every airline."""
import copy
import datetime as dt
import unittest
from unittest.mock import patch
import urllib.parse

from fare_source import answer, dates
import flight_watch as f
from runtime import ServiceError

TODAY = dt.date(2026, 12, 24)


def ticket(city, airport, airline, price, ahead=60, days=5, searched=0, **changes):
    depart, back = TODAY+dt.timedelta(days=ahead), TODAY+dt.timedelta(days=ahead+days-1)
    return {'origin': 'TPE', 'origin_airport': 'TPE', 'destination': city, 'destination_airport': airport, 'price': price,
            'airline': airline, 'flight_number': 1, 'departure_at': f'{depart}T10:00:00+08:00', 'return_at': f'{back}T18:00:00+09:00',
            'transfers': 0, 'return_transfers': 0,
            'link': f'/search/x?search_date={TODAY-dt.timedelta(days=searched):%d%m%Y}', **changes}


class Source:
    """The fare cache and the clock: every request takes time, waiting does too."""

    def __init__(self, tickets, seconds=0.1, fail=lambda query: False):
        self.tickets, self.seconds, self.fail = tickets, seconds, fail
        self.now, self.starts, self.queries = 0.0, [], []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def request(self, url, **options):
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        self.starts.append(self.now)
        self.queries.append(query)
        if self.fail(query):
            # A hanging request costs every attempt its full timeout.
            self.now += options['timeout']*options['attempts']+sum(2**n for n in range(options['attempts']-1))
            raise ServiceError('GET 網路連線失敗或逾時')
        self.now += self.seconds
        return {'success': True, 'currency': 'twd', 'data': answer(query, self.tickets)}

    def exact(self):
        return [(q['destination'], q['departure_at'], q['return_at']) for q in self.queries if 'return_at' in q]


class FareCacheTests(unittest.TestCase):
    def fetch(self, source, cities=('TYO', 'MNL'), months=('2027-02',)):
        config = {**copy.deepcopy(f.CONFIG), 'destinations': list(cities)}
        with patch.multiple(f, CONFIG=config, TODAY=TODAY, TODAY_S=TODAY.isoformat(), CATALOG={}, FETCH_STATS={}, time=source,
                            request_json=source.request, months_ahead=lambda: list(months)):
            fares, errors = f.fetch_direct_fares('private-test-value')
            return {(x['airline'], x['price']) for x in fares}, errors, f.FETCH_STATS

    def test_dearer_airlines_of_the_same_dates_are_found(self):
        source = Source([ticket('TYO', 'NRT', 'IT', 8500), ticket('TYO', 'NRT', 'JX', 13900), ticket('TYO', 'HND', 'BR', 14300)])
        fares, errors, stats = self.fetch(source)
        self.assertEqual(fares, {('IT', 8500), ('JX', 13900), ('BR', 14300)})
        self.assertEqual((errors, stats['failed_queries']), ([], 0))

    def test_every_city_is_asked_by_itself_in_the_default_market(self):
        source = Source([])
        self.fetch(source, cities=f.CONFIG['destinations'], months=('2027-02', '2027-03'))
        self.assertEqual(sorted((q['destination'], q['departure_at']) for q in source.queries),
                         sorted((c, m) for c in f.CONFIG['destinations'] for m in ('2027-02', '2027-03')))
        self.assertFalse([q for q in source.queries if 'market' in q])

    def test_without_a_city_list_only_followed_countries_are_asked_by_date(self):
        tokyo = ticket('TYO', 'NRT', 'IT', 8500)
        source = Source([tokyo, ticket('SYD', 'SYD', 'CI', 20000)])
        self.fetch(source, cities=())
        self.assertEqual([q.get('destination') for q in source.queries], [None, 'TYO'])
        self.assertEqual(source.exact(), [('TYO', *dates(tokyo))])

    def test_only_dates_that_fit_the_trip_rules_are_asked(self):
        good = ticket('TYO', 'NRT', 'IT', 8500)
        source = Source([good, ticket('TYO', 'NRT', 'MM', 5000, days=2), ticket('TYO', 'NRT', 'MM', 5000, days=20),
                         ticket('TYO', 'NRT', 'MM', 5000, ahead=3)])
        fares, _, _ = self.fetch(source, months=('2026-12', '2027-02'))
        self.assertEqual(source.exact(), [('TYO', *dates(good))])
        self.assertEqual(fares, {('IT', 8500)})

    def test_an_old_or_other_airport_ticket_still_points_to_dates_worth_asking(self):
        source = Source([ticket('TYO', 'NRT', 'IT', 8500, searched=5), ticket('TYO', 'NRT', 'JX', 13900),
                         ticket('MNL', 'MNL', 'CI', 7000, origin_airport='TSA'), ticket('MNL', 'MNL', 'JX', 7800)])
        fares, _, _ = self.fetch(source)
        self.assertEqual(fares, {('JX', 13900), ('JX', 7800)})

    def test_one_failed_date_pair_costs_only_its_dearer_airlines(self):
        lost, fine = ticket('TYO', 'NRT', 'IT', 8500), ticket('TYO', 'NRT', 'MM', 9000, ahead=50)
        source = Source([lost, ticket('TYO', 'NRT', 'JX', 13900), fine, ticket('TYO', 'NRT', 'BR', 14300, ahead=50)],
                        fail=lambda q: (q['departure_at'], q.get('return_at')) == dates(lost))
        fares, errors, stats = self.fetch(source)
        self.assertEqual(fares, {('IT', 8500), ('MM', 9000), ('BR', 14300)})
        self.assertEqual((errors, stats['failed_queries']), ([], 1))

    def test_one_failed_month_never_makes_the_run_incomplete(self):
        source = Source([ticket('TYO', 'NRT', 'IT', 8500)], fail=lambda q: q['destination'] == 'MNL')
        fares, errors, stats = self.fetch(source)
        self.assertEqual((fares, errors, stats['failed_queries']), ({('IT', 8500)}, [], 1))

    def test_losing_a_tenth_of_the_months_is_one_reported_problem(self):
        cities = f.CONFIG['destinations']
        for lost, problems in ((2, 0), (3, 1)):
            source = Source([ticket('TYO', 'NRT', 'IT', 8500)], fail=lambda q: q['destination'] in cities[-lost:])
            with self.subTest(lost=lost):
                fares, errors, stats = self.fetch(source, cities)
                self.assertEqual((fares, len(errors), stats['failed_queries']), ({('IT', 8500)}, problems, lost))
        self.assertIn(f'{len(cities)} 筆中有 3 筆', errors[0])
        self.assertIn('網路連線失敗或逾時', errors[0])
        self.assertNotIn('private-test-value', errors[0])

    def test_losing_many_date_pairs_is_reported_but_a_small_sample_may_lose_one(self):
        for asked, lost, problems in ((10, 3, 0), (10, 4, 1), (80, 24, 0), (80, 64, 1), (9, 1, 0), (9, 2, 1)):
            tickets = [ticket('TYO', 'NRT', 'IT', 8500, ahead=15+n) for n in range(asked)]
            gone = {dates(t) for t in tickets[:lost]}
            source = Source(tickets, fail=lambda q: (q['departure_at'], q.get('return_at')) in gone)
            with self.subTest(asked=asked, lost=lost):
                # A long time limit: only the number of failures decides here.
                with patch.object(f, 'FETCH_SECONDS', 10000):
                    _, errors, stats = self.fetch(source, cities=('TYO',), months=('2027-01', '2027-02', '2027-03'))
                self.assertEqual((len(source.exact()), stats['failed_queries'], len(errors)), (asked, lost, problems))
                if problems:
                    self.assertIn(f'指定日期查詢 {asked} 筆中有 {lost} 筆', errors[0])

    def test_no_answer_at_all_is_never_taken_for_no_tickets(self):
        for name, dated, fail, problems in (('one month asked, no answer', 1, lambda q: True, 1),
                                            ('no exact date answered', 2, lambda q: 'return_at' in q, 1),
                                            ('one exact date asked, no answer', 1, lambda q: 'return_at' in q, 0)):
            source = Source([ticket('TYO', 'NRT', 'IT', 8500, ahead=50+n) for n in range(dated)], fail=fail)
            with self.subTest(name):
                self.assertEqual(len(self.fetch(source, cities=('TYO',))[1]), problems)

    def test_a_dead_source_gives_up_in_time_and_says_so(self):
        source = Source([], fail=lambda q: True)
        fares, errors, stats = self.fetch(source, cities=f.CONFIG['destinations'], months=('2027-02', '2027-03'))
        self.assertEqual((fares, len(errors), stats['successful_queries']), (set(), 1, 0))
        # The last request may still hang for its full 21 seconds.
        self.assertLessEqual(source.now, f.FETCH_SECONDS + 25)

    def test_a_busy_source_or_a_few_hung_requests_do_not_make_the_run_incomplete(self):
        # As many questions as a real run: 154 months and 185 date pairs.
        tickets = [ticket('TYO', 'NRT', 'IT', 5000, ahead=40+n, days=d) for n in range(27) for d in range(3, 12)][:185]
        hung = {dates(t) for t in tickets[:3]}
        months = [f'2027-{month:02}' for month in range(1, 8)]
        for name, source in (('0.45 seconds each', Source(tickets, seconds=0.45)),
                             ('2 seconds each, as on 2026-12-27', Source(tickets, seconds=2)),
                             ('three hung', Source(tickets, fail=lambda q: (q['departure_at'], q.get('return_at')) in hung))):
            with self.subTest(name):
                _, errors, stats = self.fetch(source, cities=f.CONFIG['destinations'], months=months)
                self.assertEqual(errors, [])
                self.assertGreater(stats['requests'], 330)

    def test_requests_stay_below_the_limit_of_600_a_minute(self):
        source = Source([ticket('TYO', 'NRT', 'IT', 8500, ahead=n) for n in range(40, 60)], seconds=0.001)
        self.fetch(source)
        gaps = [b-a for a, b in zip(source.starts, source.starts[1:])]
        self.assertGreater(len(gaps), 20)
        self.assertGreater(min(gaps), 60/600)

    def test_a_slow_source_stops_in_time_and_no_city_is_left_out(self):
        tokyo = [ticket('TYO', 'NRT', 'IT', 5000+n, ahead=40+n, days=d) for n in range(27) for d in range(3, 12)]
        source = Source([*tokyo, ticket('MNL', 'MNL', 'Z2', 9000), ticket('MNL', 'MNL', 'JX', 9900)], seconds=8)
        fares, errors, stats = self.fetch(source, months=('2027-02',))
        self.assertLessEqual(source.now, f.FETCH_SECONDS + 25)
        self.assertIn(('JX', 9900), fares)
        # The cheapest tickets are complete, but most dearer airlines were never asked for: that is reported.
        self.assertGreater(stats['skipped_queries'], 100)
        self.assertEqual((len(errors), len([x for x in fares if x[0] == 'IT'])), (1, 27))
        self.assertIn('秒上限', errors[0])


if __name__ == '__main__':
    unittest.main()
