import datetime as dt
import io
import os
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse

import searchapi_probe as probe
from runtime import ServiceError


def flight(airline, price, bag):
    return {'price': price, 'baggage': {'checked_bag': bag}, 'flights': [{'airline': airline, 'flight_number': 'XX 1'}]}


class ProbeTests(unittest.TestCase):
    def run_probe(self, answer):
        calls, lines = [], []
        def request(url, headers):
            calls.append((dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)), url, headers))
            return answer(calls[-1][0])
        with patch.dict(os.environ, {'SEARCHAPI_KEY': 'private-key'}):
            used = probe.run(request, dt.date(2026, 12, 24), lambda text: lines.append(str(text)))
        return used, calls, '\n'.join(lines)

    def test_two_searches_answer_all_three_questions_without_exposing_the_key(self):
        def answer(q):
            if q['engine'] == 'google_flights':
                return {'best_flights': [flight('Tigerair Taiwan', 7000, 'for fee')], 'other_flights': [flight('China Airlines', 9800, 'included')]}
            return {'calendar': [{'departure': '2027-02-22', 'return': '2027-02-27', 'price': 9000}, {'departure': '2027-02-23', 'return': '2027-02-28'}]}
        used, calls, text = self.run_probe(answer)
        self.assertEqual((used, len(calls)), (2, 2))
        # More than 200 outbound x return dates is rejected with HTTP 400.
        q = {k: dt.date.fromisoformat(v) for k, v in calls[0][0].items() if k.endswith(('_start', '_end'))}
        self.assertEqual(((q['outbound_date_end']-q['outbound_date_start']).days+1)*((q['return_date_end']-q['return_date_start']).days+1), 200)
        # The documented request parameter is checked_bags, not has_checked_bag.
        self.assertEqual([c[0].get('checked_bags') for c in calls], ['1', None])
        self.assertTrue(all('has_checked_bag' not in c[0] for c in calls))
        self.assertEqual((calls[1][0]['outbound_date'], calls[1][0]['return_date']), ('2027-02-22', '2027-02-27'))
        for expected in ('有價格 1', 'Tigerair Taiwan', '含托運日曆價 9000', '不限托運最低 7000', '差 2000'):
            self.assertIn(expected, text)
        self.assertNotIn('private-key', text+''.join(c[1] for c in calls))

    def test_no_prices_stops_after_one_search(self):
        self.assertEqual(self.run_probe(lambda q: {'calendar': []})[0], 1)

    def test_a_rejected_request_explains_itself_but_hides_the_key(self):
        error = urllib.error.HTTPError('https://x', 400, 'Bad', {}, io.BytesIO(b'{"error": "Unsupported parameter for private-key"}'))
        with patch.dict(os.environ, {'SEARCHAPI_KEY': 'private-key'}), patch('urllib.request.urlopen', side_effect=error) as opened:
            with self.assertRaises(ServiceError) as caught:
                probe.run(today=dt.date(2026, 12, 24), out=lambda text: None)
        self.assertEqual(opened.call_count, 1)
        self.assertIn('HTTP 400', str(caught.exception))
        self.assertIn('Unsupported parameter', str(caught.exception))
        self.assertNotIn('private-key', str(caught.exception))
