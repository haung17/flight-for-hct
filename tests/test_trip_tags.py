"""Phase 2: leave days, holiday coverage and departure-time bands."""
import unittest

import manual_review
import price_history
import trip_tags as t

HOLIDAYS = {'taiwan': [{'name': '元旦連假', 'start': '2027-01-01', 'end': '2027-01-03'},
                       {'name': '春節連假', 'start': '2027-02-04', 'end': '2027-02-10'},
                       {'name': '元旦補假', 'start': '2027-12-31', 'end': '2028-01-02'}]}


class LeaveTests(unittest.TestCase):
    def summary(self, depart, back, data=HOLIDAYS):
        return t.trip_summary(depart, back, data)

    def test_trip_across_a_national_holiday(self):
        r = self.summary('2027-02-03', '2027-02-11')
        self.assertEqual((r['total_days'], r['leave_days'], r['holiday_days']), (9, 2, 7))
        self.assertEqual(r['holiday_names'], ['春節連假'])
        self.assertEqual(r['trip_tags'], ['連假可飛', '請假≤2天'])
        self.assertTrue(r['holiday_data_available'])

    def test_ordinary_friday_to_sunday_needs_one_day(self):
        r = self.summary('2027-01-15', '2027-01-17')
        self.assertEqual((r['total_days'], r['leave_days'], r['holiday_days'], r['trip_tags']), (3, 1, 2, []))

    def test_weekend_flash_and_four_day_boundaries(self):
        self.assertEqual(self.summary('2027-01-16', '2027-01-17')['trip_tags'], ['週末快閃'])
        self.assertEqual(self.summary('2027-01-15', '2027-01-18')['trip_tags'], ['請假≤2天'])
        self.assertEqual(self.summary('2027-01-14', '2027-01-18')['leave_days'], 3)
        self.assertEqual(self.summary('2027-01-14', '2027-01-18')['trip_tags'], [])

    def test_makeup_workday_on_a_saturday_needs_leave(self):
        r = self.summary('2027-01-16', '2027-01-17', {**HOLIDAYS, 'makeup_workdays': ['2027-01-16']})
        self.assertEqual((r['leave_days'], r['holiday_days'], r['trip_tags']), (1, 1, []))

    def test_dates_beyond_the_calendar_degrade_to_weekends_only(self):
        # The last holiday reaches into 2028, but 2028 itself has not been published.
        r = self.summary('2027-12-31', '2028-01-03')
        self.assertFalse(r['holiday_data_available'])
        self.assertEqual((r['leave_days'], r['holiday_days'], r['holiday_names']), (2, 2, []))
        self.assertNotIn('連假可飛', r['trip_tags'])
        self.assertFalse(self.summary('2029-05-01', '2029-05-05')['holiday_data_available'])

    def test_repository_calendar_is_loaded_by_default(self):
        self.assertEqual(t.trip_summary('2027-02-04', '2027-02-10')['leave_days'], 0)


class TimeBandTests(unittest.TestCase):
    def test_boundaries(self):
        for out, back, expected in [
                ('06:00', '16:00', ['早去晚回']), ('11:59', '22:59', ['早去晚回']), ('12:00', '18:00', []),
                ('10:00', '15:59', []), ('05:59', '18:00', ['紅眼班機']), ('10:00', '23:00', ['紅眼班機']),
                ('10:00', '00:30', ['紅眼班機']), ('02:00', '', ['紅眼班機']), ('10:00', '', []), ('', '', [])]:
            with self.subTest(out=out, back=back):
                self.assertEqual(t.time_band_tags(out and '2027-01-15 '+out, back and '2027-01-18T'+back+':00+09:00'), expected)

    def test_unknown_or_malformed_times_are_never_guessed(self):
        for value in (None, 5, '2027-01-15', '2027-01-15（起飛時刻未提供）', '2027-01-15T99:00', '2027-01-15（起飛時刻未確認）'):
            self.assertEqual(t.time_band_tags(value, value), [])


class ReportTests(unittest.TestCase):
    def report(self, **changes):
        fare = {'origin_airport': 'TPE', 'dest': 'TYO', 'dest_airport': 'NRT', 'depart': '2027-02-04', 'return': '2027-02-08',
                'price': 8000, 'airline': 'IT', 'flight': '200', 'airport_confirmed': True,
                'departure_at': '2027-02-04T10:00:00+08:00', 'return_at': '2027-02-08T18:30:00+09:00', **changes}
        report = manual_review.build_report([fare], '2026-12-24T10:17+08:00', name=str, airline_name=str)
        return t.annotate(price_history.observe({}, report)[1])

    def test_every_quote_gets_flat_public_fields_and_cards_show_them(self):
        report = self.report()
        for item in (report['cities'][0]['options'][0], report['route_quotes'][0], report['route_comparisons'][0]['current']):
            self.assertEqual((item['leave_days'], item['trip_tags_text'], item['time_band_text']), (0, '連假可飛、請假≤2天', '早去晚回'))
        card = manual_review.entries(report)[0][1]
        self.assertIn('請假 0 天', card)
        self.assertIn('連假可飛、請假≤2天、早去晚回', card)

    def test_annotating_twice_changes_nothing(self):
        report = self.report()
        self.assertEqual(t.annotate(report), report)

    def test_unknown_calendar_is_stated_on_the_card(self):
        card = manual_review.entries(self.report(depart='2029-02-01', **{'return': '2029-02-05'}, departure_at='', return_at=''))[0][1]
        self.assertIn('未含國定假日資料', card)


if __name__ == '__main__':
    unittest.main()
