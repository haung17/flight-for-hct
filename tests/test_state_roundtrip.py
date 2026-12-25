"""Scheduled runs over two days, each on a fresh machine that only remembers what was saved.

Every run executes the workflow's own restore, search and save scripts, in a new clone and a new
Python process. Only HTTP and the clock are fake (tests/offline/sitecustomize.py)."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_workflow_state import BASH, ROOT, scripts

RESTORE, SEARCH, SAVE = 'Restore private observation state', 'Search and notify', 'Save acknowledged notifications and observations'
# Written before baggage checks existed. Nothing uses them now, but they must not be lost.
LEGACY = {'baseline.json': {'old': 1}, 'seen.json': {'old': 2}, 'state.json': {'old': 3}}
DAY1, DAY2 = '2027-01-11', '2027-01-12'
TOKYO, OSAKA = 'TPE|NRT|2027-03-02|2027-03-07', 'TPE|KIX|2027-03-10|2027-03-15'


def fare(identity, price, airline):
    origin, airport, depart, back = identity.split('|')
    return {'origin': origin, 'origin_airport': origin, 'destination': {'NRT': 'TYO', 'KIX': 'OSA'}[airport],
            'destination_airport': airport, 'price': price, 'airline': airline, 'flight_number': 800,
            'departure_at': depart+'T10:00:00+08:00', 'return_at': back+'T18:00:00+09:00', 'transfers': 0, 'return_transfers': 0}


def listed(script):
    return re.search(r'for f in (.+?); do', script)[1].split()


@unittest.skipUnless(BASH and Path(BASH).exists() and shutil.which('git'), 'Git and Bash are needed for workflow integration')
class ScheduledRuns(unittest.TestCase):
    STATE = LEGACY
    SETTINGS = {}  # replace those of the real config.json

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='flight-watch-rounds-')
        cls.addClassCleanup(temp.cleanup)
        cls.base, cls.steps, cls.requests, cls.left_behind, cls.summaries = Path(temp.name), scripts(), [], [], []
        cls.remote = cls.base/'remote.git'
        clean = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'GITHUB_', 'FLIGHT_', 'MODE'))}
        cls.env = {**clean, 'GIT_AUTHOR_NAME': 'test', 'GIT_AUTHOR_EMAIL': 'test@example.invalid',
                   'GIT_COMMITTER_NAME': 'test', 'GIT_COMMITTER_EMAIL': 'test@example.invalid',
                   'PATH': str(Path(sys.executable).parent)+os.pathsep+os.environ['PATH'],
                   'PYTHONPATH': os.pathsep.join([str(ROOT/'tests/offline'), str(ROOT/'tests')]), 'PYTHONUTF8': '1',
                   'TRAVELPAYOUTS_TOKEN': 'test-only', 'SERPAPI_KEY': 'test-only', 'SELECTED_MODE': 'auto',
                   'DISCORD_WEBHOOK_URL': 'https://discord.com/api/webhooks/123456/test-only-not-a-real-token',
                   'GITHUB_EVENT_NAME': 'schedule', 'HTTPS_PROXY': 'http://127.0.0.1:9'}
        source = cls.base/'source'
        source.mkdir()
        for path in [*ROOT.glob('*.py'), *ROOT.glob('*.json'), *ROOT.glob('*.html')]:
            shutil.copy(path, source)
        config = json.loads((source/'config.json').read_text(encoding='utf-8'))
        (source/'config.json').write_text(json.dumps({**config, **cls.SETTINGS}), encoding='utf-8')
        cls.git(source, 'init', '-q', '-b', 'main')
        cls.git(source, 'add', '.')
        cls.git(source, 'commit', '-q', '-m', 'source')
        cls.git(source, 'switch', '-q', '--orphan', 'flight-state')
        (source/'data').mkdir()
        for name, content in cls.STATE.items():
            (source/'data'/name).write_text(json.dumps(content), encoding='utf-8')
        cls.git(source, 'add', 'data')
        cls.git(source, 'commit', '-q', '-m', 'state')
        cls.git(cls.base, 'clone', '-q', '--bare', str(source), str(cls.remote))

    @classmethod
    def git(cls, folder, *args):
        return cls.execute(folder, ['git', *args])

    @classmethod
    def execute(cls, folder, command, expected_exit=0, **env):
        done = subprocess.run(command, cwd=folder, env={**cls.env, **env}, text=True, encoding='utf-8', capture_output=True)
        if done.returncode != expected_exit:
            raise AssertionError(f'{command[0]} exited with {done.returncode} in {folder.name}\n{done.stdout[-1500:]}\n{done.stderr[-1500:]}')
        return done.stdout

    @classmethod
    def run_schedule(cls, day, utc_hour, fares, checked_price=None, timeout=None, search_exit=0, return_flight='CI 101'):
        number = len(cls.requests)+1
        machine, runner = cls.base/f'run{number}', cls.base/f'runner{number}'
        cls.git(cls.base, 'clone', '-q', '-b', 'main', str(cls.remote), str(machine))
        runner.mkdir()
        now = dt.datetime.fromisoformat(f'{day}T{utc_hour:02}:17:30+00:00')
        world, log = runner/'world.json', runner/'requests.log'
        world.write_text(json.dumps({'now': now.isoformat(), 'fares': fares, 'checked_price': checked_price, 'return_flight': return_flight,
                                     'timeout': timeout, 'log': str(log)}), encoding='utf-8')
        env = {'RUNNER_TEMP': runner.as_posix(), 'FLIGHT_FAKE_WORLD': str(world), 'GITHUB_RUN_ID': str(number), 'GITHUB_RUN_ATTEMPT': '1',
               'FLIGHT_SCHEDULE_CRON': f'17 {utc_hour} * * *', 'FLIGHT_RUN_CREATED_AT': now.isoformat()}
        for step in (RESTORE, SEARCH, SAVE):
            cls.execute(machine, [BASH, '-c', cls.steps[step]], search_exit if step == SEARCH else 0, **env)
        cls.summaries.append(cls.execute(machine, [sys.executable, 'workflow_report.py'], **env))
        cls.requests.append(log.read_text(encoding='utf-8').split())
        cls.left_behind.append({p.name for p in (machine/'data').iterdir()}-cls.saved_names())

    @classmethod
    def saved_names(cls):
        return set(cls.git(cls.remote, 'ls-tree', '--name-only', 'flight-state:data').split())

    @classmethod
    def saved(cls, name):
        text = cls.git(cls.remote, 'show', 'flight-state:data/'+name)
        return json.loads(text) if name.endswith('.json') else text


class StateRoundTripTests(ScheduledRuns):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The second run only collects prices, and one of its requests times out; the others also
        # spend three searches on one check. Peach is always the cheapest to Tokyo on the same dates.
        cls.run_schedule(DAY1, 2, [fare(TOKYO, 7000, 'MM'), fare(TOKYO, 8800, 'JX'), fare(OSAKA, 11000, 'CI')], 12000)
        cls.run_schedule(DAY1, 4, [fare(TOKYO, 7100, 'MM'), fare(TOKYO, 9100, 'JX')], timeout='2027-03-02')
        cls.run_schedule(DAY1, 12, [fare(TOKYO, 7200, 'MM'), fare(TOKYO, 9200, 'JX')], 8500)
        cls.run_schedule(DAY2, 2, [fare(TOKYO, 6900, 'MM'), fare(TOKYO, 8700, 'JX')], 8300)

    def test_every_listed_file_is_written_and_every_written_file_is_listed(self):
        restored, saved = listed(self.steps[RESTORE]), listed(self.steps[SAVE])
        self.assertEqual(restored, saved)
        self.assertEqual(self.saved_names(), set(saved))
        self.assertEqual(self.left_behind, [set()]*4)

    def test_files_from_before_baggage_checks_are_carried_along(self):
        self.assertEqual({name: self.saved(name) for name in LEGACY}, LEGACY)

    def test_cities_are_downloaded_once_a_day(self):
        self.assertEqual([sum('cities.json' in r for r in run) for run in self.requests], [1, 0, 0, 1])
        self.assertEqual(self.saved('cities.json')['date'], DAY2)

    def test_destination_history_keeps_every_day_and_route(self):
        routes = self.saved('destination_history.json')['routes']
        self.assertEqual({d: p['price'] for d, p in routes['TPE|TYO']['daily'].items()}, {DAY1: 7000, DAY2: 6900})
        self.assertEqual(len(routes['TPE|TYO']['receipts']), 4)
        self.assertEqual(routes['TPE|OSA']['best']['price'], 11000)

    def test_bag_history_adds_to_the_seed(self):
        state, seed = self.saved('bag_history.json'), json.loads((ROOT/'bag_history_seed.json').read_text(encoding='utf-8'))
        self.assertEqual({d: p for d, p in state['daily']['TPE|TYO'].items() if d >= DAY1}, {DAY1: 8800, DAY2: 8700})
        self.assertEqual(state['daily']['TPE|OSA'][DAY1], 11000)
        for route, days in seed['daily'].items():
            self.assertLessEqual({d: p for d, p in days.items() if d >= '2026-01-12'}.items(), state['daily'][route].items(), route)
        # The Osaka trip was only seen by the first run.
        self.assertLessEqual({('NRT', 8700), ('KIX', 11000)}, {(t['destination'], t['price']) for t in state['seen']})

    def test_one_timeout_is_counted_and_the_run_still_succeeds(self):
        second = json.loads(self.git(self.remote, 'show', 'flight-state~2:data/last_run.json'))
        self.assertEqual((second['run_id'], second['status'], second['errors']), ('2', 'no-new-alerts', []))
        self.assertEqual(second['fetch']['failed_queries'], 1)

    def test_quota_ledger_counts_the_searches_of_every_run(self):
        self.assertEqual([run.count('serpapi.com/search.json') for run in self.requests], [3, 0, 3, 3])
        self.assertEqual(self.saved('verification_budget.json'), {'cycle': '2027-02-01', 'used': 9, 'days': {DAY1: 6, DAY2: 3}})

    def test_audit_remembers_what_was_checked(self):
        audit = self.saved('verification_audit.json')
        # Osaka went first, close to its lowest price in the seed; that evening the saved visit left Tokyo.
        self.assertEqual({k.split('|')[1]: (v['day'], v['count'], v['passed']) for k, v in audit['visits'].items()}, {'NRT': (DAY2, 2, True), 'KIX': (DAY1, 1, True)})
        self.assertEqual({k.split('|')[1]: v['price'] for k, v in audit['watchlist'].items()}, {'NRT': 8300, 'KIX': 12000})
        self.assertEqual(audit['rotation']['cities'], {'TYO': 2, 'OSA': 1})
        self.assertEqual({k.split('|')[1]: (v['low'], v['bag_low']) for k, v in audit['visits'].items()}, {'NRT': (6900, 8700), 'KIX': (11000, 11000)})
        # Tokyo jumped ahead the next day, 500 below its last check. Its low for airlines with a bag is known only from the saved bag history.
        self.assertEqual([(r['city'], r['tier'], r['flights']) for r in audit['records']], [('TYO', 'jump', ['CI 100', 'CI 101'])])

    def test_verified_baseline_keeps_medians_lows_and_checks(self):
        baseline = self.saved('verified_baseline.json')
        medians = {k.split('|')[0]: [(r['d'], r['med']) for r in rows] for k, rows in baseline.items() if '|' in k}
        # A later run without a check on the same day must not erase that day.
        self.assertEqual(medians, {'TPE-NRT': [(DAY1, 8500), (DAY2, 8300)], 'TPE-KIX': [(DAY1, 12000)]})
        self.assertEqual({k: baseline['verified_all_time_low'][k]['price_twd'] for k in ('TPE|TYO', 'TPE|OSA')}, {'TPE|TYO': 8300, 'TPE|OSA': 12000})
        self.assertEqual({(d['destination'], d['price']) for d in baseline['verified_fares']}, {('NRT', 8300), ('KIX', 12000)})
        seed = json.loads((ROOT/'verified_checks_seed.json').read_text(encoding='utf-8'))
        self.assertEqual(len(baseline['verified_checks']), len(seed)+3)
        self.assertEqual([c['price'] for c in baseline['verified_checks'][-3:]], [12000, 8500, 8300])

    def test_notified_tickets_and_slots_are_remembered(self):
        seen = self.saved('verified_seen.json')
        self.assertEqual({k.split('|')[1]: (v['date'], v['price']) for k, v in seen.items()}, {'TPE-NRT': (DAY2, 8300), 'TPE-KIX': (DAY1, 12000)})
        self.assertEqual(self.saved('verified_state.json')['delivered_slots'], [DAY1+'|10', DAY1+'|20', DAY2+'|10'])

    def test_coverage_survives_runs_that_do_not_write_it(self):
        self.assertTrue(self.saved('candidate_coverage.json')['at'].startswith(DAY1+'T12:17'))

    def test_last_run_describes_the_latest_run(self):
        last = self.saved('last_run.json')
        self.assertEqual((last['run_id'], last['slot'], last['status']), ('4', DAY2+'|10', 'sent'))

    def test_reports_are_built_from_the_accumulated_state(self):
        report = self.saved('manual_review.json')
        page = json.loads(re.search(r'id="report-data"[^>]*>(.*?)</script>', self.saved('flight-prices.html'), re.S)[1])
        for source in (report, page):
            self.assertEqual(source['at'], DAY2+'T10:17+08:00')
            self.assertEqual({r['key']: sorted(r['daily']) for r in source['history_routes']}, {'TPE|TYO': [DAY1, DAY2], 'TPE|OSA': [DAY1]})
            self.assertLessEqual({'NRT', 'KIX'}, {d['destination'] for d in source['bag_dates']})
            self.assertEqual({d['destination'] for d in source['verified_fares']}, {'NRT', 'KIX'})
        self.assertIn('| TPE → 東京 | NT$6,900 | NT$7,000 | -100 | 創觀測新低 |', self.saved('manual_review.md'))


class IncompleteRunTests(ScheduledRuns):
    SNAPSHOT = {'manual_review.json', 'manual_review.md', 'flight-prices.html'}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        february = fare('TPE|NRT|2027-02-15|2027-02-20', 9500, 'JX')
        cls.complete = [february, fare(TOKYO, 7000, 'MM'), fare(OSAKA, 11000, 'CI')]
        cls.run_schedule(DAY1, 2, cls.complete, 12000)
        cls.before = cls.saved_versions()
        # All of March is lost, and with it Osaka and the cheapest trip to Tokyo; February got cheaper.
        cls.run_schedule(DAY1, 12, [{**february, 'price': 6500}, *cls.complete[1:]], 8500, timeout='2027-03', search_exit=1)
        cls.after = cls.saved_versions()

    @classmethod
    def saved_versions(cls):
        rows = cls.git(cls.remote, 'ls-tree', 'flight-state:data').splitlines()
        return {name: details for details, name in (row.split('\t') for row in rows)}

    def test_the_last_complete_snapshot_stays(self):
        self.assertEqual({name: self.after[name] for name in self.SNAPSHOT}, {name: self.before[name] for name in self.SNAPSHOT})
        self.assertEqual({c['id'] for c in self.saved('manual_review.json')['cities']}, {'TYO', 'OSA'})

    def test_everything_else_the_run_learned_is_saved(self):
        self.assertEqual(self.saved('last_run.json')['status'], 'partial')
        self.assertEqual(self.saved('verification_budget.json')['days'], {DAY1: 6})
        self.assertEqual(self.saved('destination_history.json')['routes']['TPE|TYO']['best']['price'], 6500)
        self.assertEqual({d['destination'] for d in self.saved('verified_baseline.json')['verified_fares']}, {'NRT', 'KIX'})

    def test_the_next_complete_run_shows_the_fare_checked_meanwhile(self):
        saved = self.git(self.remote, 'rev-parse', 'flight-state').strip()
        self.addCleanup(self.git, self.remote, 'update-ref', 'refs/heads/flight-state', saved)
        self.run_schedule(DAY2, 0, self.complete)
        self.assertEqual({d['destination'] for d in self.saved('manual_review.json')['verified_fares']}, {'NRT', 'KIX'})


if __name__ == '__main__':
    unittest.main()
