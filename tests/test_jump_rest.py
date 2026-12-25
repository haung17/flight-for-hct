"""When a checked route may jump the queue again, over scheduled runs that start from a file saved without prices."""
import unittest

from test_core_recheck import OSAKA, OSAKA_LATER, OTHER_AIRLINE, TOKYO, TOKYO_LATER
from test_state_roundtrip import ScheduledRuns, fare

NO_ANSWER = None


class JumpRestTests(ScheduledRuns):
    STATE = {'verification_audit.json': {'visits': {TOKYO: {'at': '2027-01-10T02:17:30+00:00', 'day': '2027-01-10', 'count': 1,
                                                            'tier': 'jump', 'slot': 'TPE|TYO', 'passed': False}}, 'watchlist': {},
                                         'rotation': {'groups': {}, 'cities': {}, 'routes': {}, 'origins': {}}},
             'bag_history.json': {'version': 1, 'daily': {'TPE|TYO': {'2027-01-05': 9000}}, 'seen': []}}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.checks = []
        for day, tokyo, osaka, live in [('2027-01-11', 9000, 30000, 9000), ('2027-01-12', 9000, 34000, 9000), ('2027-01-13', 8750, 38000, 9000),
                                        ('2027-01-14', 8700, 42000, NO_ANSWER), ('2027-01-15', 8700, 46000, 9000), ('2027-01-22', 8700, 50000, 9000)]:
            # Tokyo is at its lowest price in every run. Osaka only gets dearer, so it never jumps.
            fares = [fare(TOKYO, 7000, 'MM'), fare(TOKYO, tokyo, 'JX'), fare(TOKYO_LATER, tokyo+800, 'JX'),
                     fare(OSAKA, osaka, 'CI'), fare(OSAKA_LATER, osaka+1000, 'CI')]
            cls.run_schedule(day, 2, fares, live, search_exit=int(live is NO_ANSWER), return_flight=OTHER_AIRLINE)
            cls.checks += [(r['candidate'], r['tier']) for r in cls.saved('verification_audit.json')['records']]

    def test_an_old_file_without_prices_still_keeps_the_route_from_jumping(self):
        # On the 12th Tokyo is checked as a core city, on dates that have not failed yet.
        self.assertEqual(self.checks[:2], [(OSAKA, 'core'), (TOKYO_LATER, 'core')])

    def test_a_saved_price_decides_when_the_route_jumps_again(self):
        # 8750 is far below the ticket checked on the 12th, but only 250 below the lowest price of that day.
        self.assertEqual(self.checks[2:4], [(OSAKA_LATER, 'core'), (TOKYO, 'jump')])

    def test_a_check_that_got_no_answer_is_made_again_the_next_day(self):
        self.assertEqual(self.checks[4:5], [(TOKYO, 'jump')])

    def test_a_week_later_the_route_jumps_again_at_the_same_price(self):
        self.assertEqual(self.checks[5:], [(TOKYO, 'jump')])

    def test_every_check_saves_the_lowest_prices_of_its_route(self):
        visits = self.saved('verification_audit.json')['visits']
        self.assertEqual({k: (v['day'], v['count'], v['answered'], v['low'], v['bag_low']) for k, v in visits.items()},
                         {TOKYO: ('2027-01-22', 4, True, 7000, 8700), TOKYO_LATER: ('2027-01-12', 1, True, 7000, 9000),
                          OSAKA: ('2027-01-11', 1, True, 30000, 30000), OSAKA_LATER: ('2027-01-13', 1, True, 38000, 38000)})


if __name__ == '__main__':
    unittest.main()
