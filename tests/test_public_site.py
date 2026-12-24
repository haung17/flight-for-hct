import copy
import json
from pathlib import Path
import tempfile
import unittest

from price_history import observe
from public_site import build, public_report


class PublicSiteTests(unittest.TestCase):
    def report(self):
        item = dict(origin='TPE', origin_name='桃園', city_id='HKG', city_name='香港',
                    destination='HKG', depart='2026-12-01', **{'return': '2026-12-05'},
                    price=4200, airline='測試航空', source_observed_at='2026-10-28', baggage_status='unconfirmed',
                    links={'google': 'https://www.google.com/travel/flights?q=TPE+HKG'})
        raw = dict(at='2026-10-28T10:17+08:00', run_id='private-run', run_attempt='1',
                   route_quotes=[item], cities=[dict(id='HKG', name='香港', options=[item])],
                   source_candidates=1, options_count=1, source_errors=[])
        return observe({}, raw)[1]

    def test_nested_allowlist_excludes_private_metadata_and_error_details(self):
        report = self.report()
        report['source_errors'] = ['private-error-key']
        report['token'] = 'private-root-key'
        report['cities'][0]['options'][0]['token'] = 'private-option-key'
        report['route_comparisons'][0]['current']['token'] = 'private-comparison-key'
        report['history_routes'][0]['daily']['2026-10-28']['token'] = 'private-history-key'
        before = copy.deepcopy(report)
        clean = public_report(report)
        encoded = json.dumps(clean)
        for marker in ('private-', 'run_id', 'run_attempt', 'source_errors', 'token'):
            self.assertNotIn(marker, encoded)
        self.assertTrue(clean['incomplete'])
        self.assertEqual(clean['route_comparisons'][0]['current']['price'], 4200)
        self.assertEqual(report, before)

    def test_only_allowed_https_booking_links_are_exported(self):
        report = self.report()
        links = report['cities'][0]['options'][0]['links']
        links.update(discord='https://discord.com/api/webhooks/private',
                     skyscanner='https://www.skyscanner.com.tw.evil.test/transport/flights/')
        clean = public_report(report)
        self.assertEqual(set(clean['cities'][0]['options'][0]['links']), {'google'})

    def test_build_isolated_files_escaped_content_and_stale_warning(self):
        report = self.report()
        report['cities'][0]['name'] = '</script><script>alert(1)</script>'
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'site'
            build(report, output)
            self.assertEqual({p.name for p in output.iterdir()}, {'index.html', 'deals.xml', '_headers'})
            html = (output / 'index.html').read_text(encoding='utf-8')
            self.assertNotIn('</script><script>alert(1)', html)
            self.assertNotIn('private-run', html)
            self.assertIn('資料已超過 36 小時未更新', html)
            self.assertIn('每日排程更新', html)
            with self.assertRaises(ValueError):
                build(report, output)

    def test_bad_or_empty_observations_fail_before_any_output(self):
        for field, value in [('cities', []), ('at', '2026-10-28T10:17')]:
            report = self.report()
            report[field] = value
            with tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / 'site'
                with self.assertRaises(ValueError):
                    build(report, output)
                self.assertFalse(output.exists())
        report = self.report()
        report['route_quotes'][0]['price'] = -1
        with self.assertRaises(ValueError):
            public_report(report)


if __name__ == '__main__':
    unittest.main()
