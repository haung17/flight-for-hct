"""Deterministic public reports: no credentials, API requests, or notifications."""
import copy
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from price_history import observe
from public_site import build


def fare(origin, city, name, price, depart='2026-12-01'):
    return dict(origin=origin, origin_name=origin, city_id=city, city_name=name,
                destination=city, price=price, depart=depart, **{'return': '2026-12-08'},
                departure_time=depart+' 10:30 UTC+0800', return_time='2026-12-08 18:00 UTC+0900',
                airline='測試航空', outbound_flight='TEST 123', airport_confirmed=True,
                source_observed_at='2026-10-28', baggage_status='unconfirmed',
                links={'google': f'https://www.google.com/travel/flights?q={origin}+{city}'})


def report(quotes, at):
    cities = {}
    for q in quotes:
        cities.setdefault(q['city_id'], dict(id=q['city_id'], name=q['city_name'], options=[]))['options'].append(q)
    return dict(at=at, run_id='fixture-'+at, run_attempt='1', cities=list(cities.values()),
                route_quotes=quotes, source_candidates=len(quotes), options_count=len(quotes), source_errors=[])


before = report([fare('TPE','TYO','東京',6000), fare('RMQ','TYO','東京',7000),
                 fare('TPE','HKG','香港',4000), fare('TPE','OSA','大阪',5500)], '2026-10-27T10:17+08:00')
state, _ = observe({}, before)
current = report([fare('TPE','TYO','東京',5000), fare('TPE','TYO','東京',5200,'2026-12-02'),
                  fare('RMQ','TYO','東京',7500,'2026-12-03'), fare('TPE','HKG','香港',4000),
                  fare('TPE','SEL','首爾',8000)], '2026-10-28T10:17+08:00')
_, current = observe(state, current)
incomplete = copy.deepcopy(current)
incomplete['source_errors'] = ['PRIVATE_ERROR_DETAIL']
incomplete['cities'][0]['name'] = '<img src=x onerror=alert(1)>'
stale = copy.deepcopy(current)
stale['at'] = '2026-10-25T10:17+08:00'
output = Path('e2e-site')
output.mkdir(exist_ok=True)
for filename, data in [('index.html', current), ('incomplete.html', incomplete), ('stale.html', stale)]:
    with tempfile.TemporaryDirectory() as directory:
        build(data, directory)
        (output / filename).write_bytes((Path(directory) / 'index.html').read_bytes())
print('Built deterministic E2E pages without external services')
