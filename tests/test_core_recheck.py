"""How long a core city rests, over scheduled runs that start from a file saved before results were recorded."""
import unittest

from test_state_roundtrip import ScheduledRuns, fare

OSAKA, OSAKA_LATER = 'TPE|KIX|2027-03-10|2027-03-15', 'TPE|KIX|2027-03-17|2027-03-22'
TOKYO, TOKYO_LATER = 'TPE|NRT|2027-03-02|2027-03-07', 'TPE|NRT|2027-03-09|2027-03-14'
OLD_VISIT = {'at': '2027-01-10T02:17:30+00:00', 'day': '2027-01-10', 'count': 1}
# The three formats found in the real file on 2026-12-25. None of them says whether the check passed.
OLD_VISITS = {TOKYO: OLD_VISIT, 'TPE|ICN|2027-03-02|2027-03-07': {**OLD_VISIT, 'tier': 'rotation'},
              'RMQ|KIX|2027-03-10|2027-03-15': {**OLD_VISIT, 'tier': 'core', 'slot': 'RMQ|OSA'}}
OTHER_AIRLINE, SAME_AIRLINE = 'IT 201', 'CI 101'


class CoreRecheckTests(ScheduledRuns):
    STATE = {'verification_audit.json': {'visits': OLD_VISITS, 'watchlist': {},
                                         'rotation': {'groups': {}, 'cities': {}, 'routes': {}, 'origins': {}}}}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.checks = []
        for day, price, return_flight in [('2027-01-11', 30000, OTHER_AIRLINE), ('2027-01-12', 34000, SAME_AIRLINE),
                                          ('2027-01-13', 38000, OTHER_AIRLINE), ('2027-01-18', 42000, OTHER_AIRLINE)]:
            # Prices rise with every run, so that no fare jumps the queue as a new low.
            fares = [fare(OSAKA, price, 'CI'), fare(OSAKA_LATER, price+1000, 'CI'), fare(TOKYO, price, 'JX'), fare(TOKYO_LATER, price+1000, 'JX')]
            cls.run_schedule(day, 2, fares, price, return_flight=return_flight)
            cls.checks += cls.saved('verification_audit.json')['records']

    def test_an_old_file_without_results_is_read_as_not_passed(self):
        # Only Taichung had checked Osaka. Tokyo rests two days, not seven, and then tries other dates.
        self.assertEqual([(c['candidate'], c['tier']) for c in self.checks[:2]], [(OSAKA, 'core'), (TOKYO_LATER, 'core')])

    def test_a_saved_result_decides_how_long_the_city_rests(self):
        self.assertEqual([(c['candidate'], c['tier']) for c in self.checks[2:3]], [(OSAKA_LATER, 'core')])
        # On the 18th Tokyo passed six days ago and still rests. Both Osaka dates with a known price have failed by then.
        self.assertEqual([(c['city'], c['kind'], c['tier']) for c in self.checks[3:]], [('OSA', 'probe', 'core')])

    def test_results_are_added_and_old_visits_stay_as_they_were(self):
        visits = self.saved('verification_audit.json')['visits']
        self.assertEqual({k: v for k, v in visits.items() if k in OLD_VISITS}, OLD_VISITS)
        self.assertEqual({(k.split('|')[1], v['day']): v['passed'] for k, v in visits.items() if k not in OLD_VISITS},
                         {('KIX', '2027-01-11'): False, ('NRT', '2027-01-12'): True, ('KIX', '2027-01-13'): False, ('KIX', '2027-01-18'): False})

    def test_the_actions_summary_says_why_each_check_ended(self):
        stopped = '即時查核：1 組；SerpAPI：2 次\n\n本輪查核：TPE→大阪／神戶（CI 100）：找不到同航空的直飛回程，已提早停止\n'
        passed = '即時查核：1 組；SerpAPI：3 次\n\n本輪查核：TPE→東京（CI 100 / CI 101）：已核對含雙向托運\n'
        for summary, expected in zip(self.summaries, [stopped, passed, stopped, stopped], strict=True):
            self.assertIn(expected, summary)


if __name__ == '__main__':
    unittest.main()
