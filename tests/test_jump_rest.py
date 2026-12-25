"""When a checked route may jump the queue again, over scheduled runs that start from a file saved without prices."""
import unittest

from test_core_recheck import OSAKA, OSAKA_LATER, OTHER_AIRLINE, TOKYO, TOKYO_LATER
from test_state_roundtrip import ScheduledRuns, fare

NO_ANSWER = NOT_OFFERED = None


class JumpRestTests(ScheduledRuns):
    # Seoul, which nobody has checked yet, would take the ordinary check of the 14th.
    SETTINGS = {'destinations': ['TYO', 'OSA']}
    STATE = {'verification_audit.json': {'visits': {TOKYO: {'at': '2027-01-10T02:17:30+00:00', 'day': '2027-01-10', 'count': 1,
                                                            'tier': 'jump', 'slot': 'TPE|TYO', 'passed': False}}, 'watchlist': {},
                                         'rotation': {'groups': {}, 'cities': {}, 'routes': {}, 'origins': {}}},
             'bag_history.json': {'version': 1, 'daily': {'TPE|TYO': {'2027-01-05': 9000}, 'TPE|OSA': {'2027-01-05': 11000}}, 'seen': []}}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.checks = []
        # What the airlines that include a bag ask for Tokyo and for Osaka. Peach is always there, and cheaper.
        for day, tokyo, osaka, live in [('2027-01-11', 9000, NOT_OFFERED, 9000), ('2027-01-12', 9000, NOT_OFFERED, 9000),
                                        ('2027-01-13', 8750, 9800, 9000), ('2027-01-14', 8750, 9800, 9000), ('2027-01-15', 8450, 9800, NO_ANSWER),
                                        ('2027-01-16', 8450, 9800, 9000), ('2027-01-23', 8450, 12000, 9000)]:
            fares = [fare(TOKYO, 7000, 'MM'), fare(TOKYO, tokyo, 'JX'), fare(TOKYO_LATER, tokyo+800, 'JX'), fare(OSAKA, 5500, 'MM')]
            if osaka is not NOT_OFFERED:
                fares.append(fare(OSAKA_LATER, osaka, 'CI'))
            cls.run_schedule(day, 2, fares, live, search_exit=int(live is NO_ANSWER), return_flight=OTHER_AIRLINE)
            cls.checks += [(r['candidate'], r['tier']) for r in cls.saved('verification_audit.json')['records']]

    def test_an_old_file_without_prices_lets_the_route_jump_once_more(self):
        # On the 12th Tokyo costs the same as on the 11th, so Osaka has its turn.
        self.assertEqual(self.checks[:2], [(TOKYO, 'jump'), (OSAKA, 'jump')])

    def test_a_low_of_an_airline_with_a_bag_jumps_the_day_after_a_check_that_only_saw_a_cheap_one(self):
        self.assertEqual(self.checks[2:3], [(OSAKA_LATER, 'jump')])

    def test_a_saved_price_decides_when_a_route_jumps_again(self):
        # On the 14th Osaka costs the same as the day before, and Tokyo is only 250 cheaper than on the 11th.
        self.assertEqual(self.checks[3:5], [(TOKYO_LATER, 'core'), (TOKYO, 'jump')])

    def test_a_check_that_got_no_answer_is_made_again_the_next_day(self):
        self.assertEqual(self.checks[5:6], [(TOKYO, 'jump')])

    def test_a_week_later_the_route_jumps_again_at_the_same_price(self):
        self.assertEqual(self.checks[6:], [(TOKYO, 'jump')])

    def test_every_check_saves_the_lowest_prices_of_its_route(self):
        visits = self.saved('verification_audit.json')['visits']
        self.assertEqual({k: (v['day'], v['count'], v['answered'], v['low'], v.get('bag_low')) for k, v in visits.items()},
                         {TOKYO: ('2027-01-23', 5, True, 7000, 8450), TOKYO_LATER: ('2027-01-14', 1, True, 7000, 8750),
                          OSAKA: ('2027-01-12', 1, True, 5500, NOT_OFFERED), OSAKA_LATER: ('2027-01-13', 1, True, 5500, 9800)})


if __name__ == '__main__':
    unittest.main()
