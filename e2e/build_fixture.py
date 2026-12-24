"""Deterministic public reports: no credentials, API requests, or notifications."""
import copy
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bag_prices import RULES
from price_history import mark_suspected, observe
from public_site import build


def fare(origin, city, name, price, depart='2026-12-01', back='2026-12-08', leave_at='10:30', back_at='18:00'):
    return dict(origin=origin, origin_name=origin, city_id=city, city_name=name,
                destination=city, price=price, depart=depart, **{'return': back},
                departure_time=f'{depart} {leave_at} UTC+0800', return_time=f'{back} {back_at} UTC+0900',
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
                  fare('RMQ','TYO','東京',7500,'2026-12-03'), fare('TPE','HKG','香港',4000,'2026-12-25','2026-12-27'),
                  fare('TPE','SEL','首爾',8000,'2026-12-11','2026-12-14','02:10')], '2026-10-28T10:17+08:00')
_, current = observe(state, current)
mark_suspected(current, '2026-10-28', 100)
current['verified_deals'] = [dict(
    origin='TPE', origin_name='台北桃園', city_id='SEL', city_name='首爾', destination='ICN', depart='2026-12-11',
    price=7678, airline='測試航空', flight='TW 664 / TW 663', departure_time='2026-12-11 09:00', return_time='2026-12-14 18:00',
    seller='測試賣家', baggage='1 free checked bag', checked_at='2026-10-28T02:20:00+00:00', is_new_record=True,
    previous_record=8200, record_saving=522, base=None, link='https://www.google.com/travel/flights/booking?tfs=fixture',
    private_note='PRIVATE_DEAL_DETAIL', **{'return': '2026-12-14'})]
links = {'google': 'https://www.google.com/travel/flights?q=bag'}
current['verified_fares'] = [
    dict(current['verified_deals'][0], links=links),
    dict(current['verified_deals'][0], links=links, origin='RMQ', origin_name='台中', city_id='TYO', city_name='東京', destination='NRT',
         price=12000, departure_time=None, return_time=None, baggage='', seller='', is_new_record=False, checked_at='2026-10-08T02:20:00+00:00')]
def check(origin, city, name, price, depart, back, checked):
    return dict(origin=origin, origin_name=origin, city_id=city, city_name=name, destination=city, depart=depart, price=price,
                airline='測試航空', checked_at=checked, **{'return': back})


current['verified_checks'] = [
    check('TPE', 'SEL', '首爾', 7678, '2026-12-11', '2026-12-14', '2026-10-28T02:20:00+00:00'),
    check('TPE', 'SEL', '首爾', 9178, '2026-12-25', '2026-12-28', '2026-10-20T02:20:00+00:00'),
    check('TPE', 'SEL', '首爾', 7000, '2026-10-20', '2026-10-24', '2026-10-01T02:20:00+00:00'),
    check('TPE', 'OSA', '大阪', 10000, '2026-12-01', '2026-12-05', '2026-10-10T02:20:00+00:00'),
    check('TPE', 'OSA', '大阪', 13000, '2026-12-01', '2026-12-05', '2026-10-15T02:20:00+00:00'),
    check('RMQ', 'TYO', '東京', 12000, '2026-12-11', '2026-12-14', '2026-10-08T02:20:00+00:00')]
def bag(origin, city, name, price, depart, back, observed, tier=None, position=None, low=None, status='first'):
    return dict(origin=origin, origin_name=origin, city_id=city, city_name=name, destination=city, depart=depart, price=price, airline='華航',
                flight='CI 100', departure_time=depart+' 09:00', return_time=back+' 15:00', bag_text='每程至少 1 件 23 公斤',
                rule_source=RULES['CI']['source'], observed_at=observed, hist_min_90d=8000, hist_max_90d=12000,
                hist_percentile=position, price_tier=tier, hist_low_price=low or price, hist_low_day='2026-10-20', hist_status=status, **{'return': back})


# Not verified: cheaper than every checked fare and in a city of its own, so any mixing changes a headline number.
current['bag_dates'] = [
    bag('TPE', 'HKG', '香港', 4500, '2026-12-19', '2026-12-22', '2026-10-28T10:17+08:00'),
    bag('TPE', 'TYO', '東京', 8800, '2026-12-02', '2026-12-05', '2026-10-28T10:17+08:00', '低檔', 20, 8000, 'higher'),
    bag('TPE', 'TYO', '東京', 9900, '2026-12-10', '2026-12-13', '2026-10-28T10:17+08:00', '合理', 48, 8000, 'higher'),
    bag('TPE', 'OSA', '大阪', 6500, '2026-12-10', '2026-12-13', '2026-10-23T10:17+08:00', status='new-low')]
incomplete = copy.deepcopy(current)
incomplete['source_errors'] = ['PRIVATE_ERROR_DETAIL']
incomplete['cities'][0]['name'] = '<img src=x onerror=alert(1)>'
incomplete['verified_deals'][0]['seller'] = '<img src=x onerror=alert(2)>'
incomplete['bag_dates'][0]['city_name'] = '<img src=x onerror=alert(3)>'
stale = copy.deepcopy(current)
stale['at'] = '2026-10-25T10:17+08:00'
output = Path('e2e-site')
output.mkdir(exist_ok=True)
for filename, data in [('index.html', current), ('incomplete.html', incomplete), ('stale.html', stale)]:
    with tempfile.TemporaryDirectory() as directory:
        build(data, directory)
        (output / filename).write_bytes((Path(directory) / 'index.html').read_bytes())
        if filename == 'index.html':
            (output / 'deals.xml').write_bytes((Path(directory) / 'deals.xml').read_bytes())
print('Built deterministic E2E pages without external services')
