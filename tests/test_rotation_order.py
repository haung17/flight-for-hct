"""Which city has its turn in the rotation, over scheduled runs that start from a file with earlier checks."""
import unittest

from test_core_recheck import OTHER_AIRLINE, TOKYO
from test_state_roundtrip import ScheduledRuns, fare


def visit(day, **changes):
    return {'at': day+'T02:17:30+00:00', 'day': day, 'count': 1, 'tier': 'rotation', 'passed': False, 'answered': True, **changes}


LEAVES_ON_THE_11TH = 'TPE|KUL|2027-01-11|2027-01-15'
NO_ANSWER = None


class RotationOrderTests(ScheduledRuns):
    SETTINGS = {'destinations': ['TYO', 'KUL', 'BKK', 'HAN', 'SGN']}
    # Tokyo rests. Nobody has checked Ho Chi Minh City yet, but Hanoi has already had four turns.
    STATE = {'verification_audit.json': {'watchlist': {}, 'visits': {
        TOKYO: visit('2027-01-09', passed=True), 'TPE|HAN|2027-03-02|2027-03-07': visit('2026-12-20', count=4),
        'TPE|BKK|2027-03-02|2027-03-07': visit('2026-12-28'), LEAVES_ON_THE_11TH: visit('2027-01-04')},
        'rotation': {'groups': {'JP': 1, 'VN': 4, 'TH': 1, 'MY': 1}, 'cities': {'TYO': 1, 'HAN': 4, 'BKK': 1, 'KUL': 1},
                     'routes': {'TPE|TYO': 1, 'TPE|HAN': 4, 'TPE|BKK': 1, 'TPE|KUL': 1}, 'origins': {'TPE': 7}}}}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.checks = []
        # The price rises with every run, so that Tokyo does not jump the queue as a new low.
        for day, price, live in [('2027-01-11', 30000, 9000), ('2027-01-12', 34000, NO_ANSWER), ('2027-01-13', 38000, 9000), ('2027-01-14', 42000, 9000)]:
            cls.run_schedule(day, 2, [fare(TOKYO, price, 'JX')], live, search_exit=int(live is NO_ANSWER), return_flight=OTHER_AIRLINE)
            cls.checks += [(r['city'], r['tier']) for r in cls.saved('verification_audit.json')['records']]

    def test_the_city_never_checked_comes_first_and_then_the_one_checked_longest_ago(self):
        self.assertEqual(self.checks[:2], [('SGN', 'rotation'), ('HAN', 'rotation')])

    def test_neither_a_check_without_an_answer_nor_a_trip_that_has_left_changes_the_order(self):
        # Hanoi got no answer on the 12th, and Kuala Lumpur's trip left on the 11th; Bangkok has still waited longer.
        self.assertEqual(self.checks[2:], [('BKK', 'rotation'), ('KUL', 'rotation')])

    def test_the_file_keeps_the_last_check_of_every_city(self):
        visits = self.saved('verification_audit.json')['visits']
        self.assertEqual({identity.split('|')[1]: v['day'] for identity, v in visits.items() if v['day'] >= '2027-01-09'},
                         {'NRT': '2027-01-09', 'SGN': '2027-01-11', 'HAN': '2027-01-12', 'BKK': '2027-01-13', 'KUL': '2027-01-14'})
        self.assertNotIn(LEAVES_ON_THE_11TH, visits)


if __name__ == '__main__':
    unittest.main()
