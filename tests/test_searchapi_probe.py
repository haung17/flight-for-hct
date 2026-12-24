import datetime as dt
import os
import unittest
from unittest.mock import patch
import urllib.parse

import searchapi_probe as probe
from runtime import ServiceError


class ProbeTests(unittest.TestCase):
    def run_probe(self, answer):
        calls, lines = [], []
        def request(url, headers, attempts, timeout):
            calls.append((dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)), url, headers, attempts))
            return answer(calls[-1][0])
        with patch.dict(os.environ, {'SEARCHAPI_KEY': 'private-key'}):
            used = probe.run(request, dt.date(2026, 12, 24), lambda text: lines.append(str(text)))
        return used, calls, '\n'.join(lines)

    def test_three_searches_compare_prices_without_exposing_the_key(self):
        def answer(q):
            if q['engine'] == 'google_flights':
                return {'best_flights': [{'price': 9500, 'baggage': {'checked_bag': 'included'}, 'flights': [{'airline': 'Tigerair Taiwan', 'flight_number': 'IT 210'}]}]}
            return {'calendar': [{'departure': '2027-02-22', 'return': '2027-02-27', 'price': 9000 if 'has_checked_bag' in q else 7000}, {'departure': '2027-02-23', 'return': '2027-02-28'}]}
        used, calls, text = self.run_probe(answer)
        self.assertEqual((used, len(calls)), (3, 3))
        self.assertEqual([c[0].get('has_checked_bag') for c in calls], ['true', None, None])
        self.assertEqual((calls[2][0]['checked_bags'], calls[2][0]['outbound_date'], calls[2][3]), ('1', '2027-02-22', 1))
        self.assertIn('含托運較貴 1', text)
        self.assertIn('Tigerair Taiwan', text)
        self.assertNotIn('private-key', text+''.join(c[1] for c in calls))

    def test_no_prices_or_an_error_stops_early(self):
        self.assertEqual(self.run_probe(lambda q: {'calendar': []})[0], 2)
        with self.assertRaises(ServiceError) as caught:
            self.run_probe(lambda q: {'error': 'private-key bad'})
        self.assertNotIn('private-key', str(caught.exception))
