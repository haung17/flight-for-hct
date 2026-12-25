import copy
import datetime as dt
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
import urllib.parse

import destination_search as d
import flight_watch as f
import serpapi_provider as s
from check_history import CheckHistory
from runtime import load_json, save_json, ServiceError
from test_verification import response
from verification import ready_to_send


class DestinationTests(unittest.TestCase):
    def setUp(self):
        self.config=copy.deepcopy(f.CONFIG)
        self.config.update(origins=['TPE', 'RMQ'], destinations=[])  # mechanism tests do not depend on personal choices
        self.today=dt.date(2026,10,23)
        patcher=patch.multiple(f,CONFIG=self.config,TODAY=self.today,TODAY_S=self.today.isoformat())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name)

    def plans(self,fares=None,previous=None):
        return d.build_search_plans(fares or [],self.config,self.today,f.trip_ok,previous)

    def hong_kong(self):
        return {'origin':'TPE','origin_airport':'TPE','dest':'HKG','dest_airport':'HKG','country_code':'HK',
                'region':'港澳','price':100,'depart':'2026-12-03','return':'2026-12-07'}

    def test_all_named_cities_and_both_origins_receive_unpriced_plans(self):
        d.validate_catalog(self.config)
        plans=self.plans()
        self.assertEqual(len(d.CITIES),32)
        self.assertEqual(len({a for c in d.CITIES for a in c['airports']}),36)
        self.assertEqual(len(plans),64)
        for city in d.CITIES:
            rows=[p for p in plans if p['destination_city']==city['id']]
            self.assertEqual({p['origin_airport'] for p in rows},{'TPE','RMQ'})
            self.assertTrue(all(p['price'] is None and p['candidate_kind']=='probe' for p in rows))
            self.assertTrue(all(f.trip_ok(p)[0] for p in rows))
        lookup={p['destination_city']:p for p in plans}
        self.assertEqual(lookup['TYO']['search_airports'],['NRT','HND'])
        self.assertEqual(lookup['OSA']['search_airports'],['KIX','UKB'])
        self.assertEqual(lookup['SPK']['search_airports'],['CTS'])
        self.assertEqual(lookup['SEL']['search_airports'],['ICN','GMP'])
        self.assertEqual(lookup['CJU']['search_airports'],['CJU'])
        self.assertTrue({'KUL','PEN','BKI','BKK','CNX','HKT','HAN','SGN','DAD','CXR','PQC'}<=set(lookup))

    def test_fixed_dates_and_exclusions_apply_to_probes(self):
        self.config.update(departure_from='2026-12-01',departure_to='2026-12-03',excluded_departure_dates=['2026-12-01'],excluded_return_dates=['2026-12-07'])
        plans=self.plans()
        self.assertTrue(plans)
        for p in plans:
            self.assertEqual(p['depart'],'2026-12-03')
            self.assertNotEqual(p['return'],'2026-12-07')
        self.config['excluded_departure_dates']=['2026-12-01','2026-12-02','2026-12-03']
        self.assertEqual(self.plans(),[])

    def test_destination_allowlist_can_select_city_or_exact_airport(self):
        self.config['destinations']=['NRT']
        plans=self.plans()
        self.assertEqual({p['destination_city'] for p in plans},{'TYO'})
        self.assertTrue(all(p['search_airports']==['NRT'] for p in plans))
        self.config['destinations']=['TYO']
        self.assertTrue(all(p['search_airports']==['NRT','HND'] for p in self.plans()))

    def test_dates_rotate_and_verified_dates_remain_eligible_monitors(self):
        first=next(p for p in self.plans() if p['origin_airport']=='TPE' and p['destination_city']=='KUL')
        previous={'rotation':{'groups':{},'cities':{},'routes':{'TPE|KUL':1},'origins':{}},
                  'watchlist':{'TPE|KUL|2026-12-03|2026-12-07':{'price':9000,'flights':['MH 1','MH 2']}}}
        plans=self.plans(previous=previous)
        probe=next(p for p in plans if p['origin_airport']=='TPE' and p['destination_city']=='KUL' and p['candidate_kind']=='probe')
        self.assertNotEqual(probe['depart'],first['depart'])
        monitor=next(p for p in plans if p['candidate_kind']=='monitor')
        self.assertEqual(monitor['depart'],'2026-12-03')
        self.assertIsNone(monitor['price'])

    def test_six_groups_rotate_even_when_hong_kong_has_a_cheap_monitor(self):
        hk=self.hong_kong()
        plans=self.plans([hk])
        previous={'watchlist':{d.fare_identity(hk):{'price':100,'flights':['UO 1','UO 2']}}}
        groups=[]
        cities=[]
        for _ in range(12):
            q=d.DestinationQueue(plans,previous,CheckHistory({},{},f.TODAY_S))
            chosen=q.choose()
            groups.append(chosen['destination_group'])
            cities.append(chosen['destination_city'])
            previous={**previous,'rotation':q.rotation}
        self.assertEqual(groups[:6],['JP','KR','MY','TH','VN','OTHER'])
        self.assertEqual(groups[6:],groups[:6])
        self.assertNotEqual(cities[0],cities[6])
        self.assertEqual(cities.count('HKG'),2)

    def test_city_routes_alternate_both_airports_across_persistent_runs(self):
        self.config['destinations']=['TYO']
        previous={}
        origins=[]
        for _ in range(4):
            q=d.DestinationQueue(self.plans(previous=previous),previous,CheckHistory({},{},f.TODAY_S))
            origins.append(q.choose()['origin_airport'])
            previous={'rotation':q.rotation}
        self.assertEqual(origins,['TPE','RMQ','TPE','RMQ'])

    def test_worldwide_nonpriority_city_is_not_removed(self):
        fare={**self.hong_kong(),'dest':'MAD','dest_airport':'MAD','country_code':'ES'}
        plans=self.plans([fare])
        self.assertTrue(any(p['destination_city']=='MAD' and p['destination_group']=='OTHER' for p in plans))

    def test_catalog_can_extend_to_a_new_country_without_new_groups(self):
        self.config['destinations']=['SIN']
        extra={'id':'SIN','name':'新加坡','country':'SG','region':'東南亞','airports':['SIN']}
        with patch.object(d,'CITIES',d.CITIES+[extra]):
            d.validate_catalog(self.config)
            plans=self.plans()
        self.assertEqual(len(plans),2)
        self.assertTrue(all(p['destination_group']=='OTHER' and p['destination_city']=='SIN' for p in plans))

    def test_rejected_quotes_advance_groups_and_save_before_the_api(self):
        directory=self.directory
        class Stub:
            day='2026-10-23'
            used, flights = 0, []
            def available(self): return 3-self.used
            def verify(self,candidate):
                saved=load_json(directory/'verification_audit.json',{})
                assert saved['rotation']['groups'][candidate['destination_group']]>=1
                self.used+=3
                return None,'no-option-with-included-checked-bag'
        self.config['verification']['core_destinations']=[]
        groups=[]
        for _ in range(6):
            previous=load_json(directory/'verification_audit.json',{})
            with patch.object(s,'Provider',return_value=Stub()):
                quotes,audit=s.verify_candidates(self.plans([self.hong_kong()],previous),directory,self.config['verification'])
            self.assertEqual(quotes,[])
            groups.append(audit['records'][0]['group'])
        self.assertEqual(groups,list(d.GROUPS))

    def test_every_catalog_city_builds_a_valid_three_stage_quote_request(self):
        account={'plan_monthly_price':0,'total_searches_left':250,'this_month_usage':0,
                 'searches_per_month':250,'plan_renewal_date':'2026-11-23'}
        with patch.dict(os.environ,{'SERPAPI_KEY':'fixture-only'}):
            for plan in self.plans():
                with self.subTest(city=plan['destination_city'],origin=plan['origin_airport']):
                    calls=[]
                    def request(url,**kwargs):
                        if '/account.json?' in url: return account
                        query=urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
                        calls.append(query)
                        if 'booking_token' in query:
                            return response({**plan,'price':8000})
                        return {'search_metadata':{'status':'Success'},'best_flights':[
                            {'price':8000,'flights':[{}], 'booking_token' if 'departure_token' in query else 'departure_token':'fixture-next'}]}
                    # Independent fixture ledgers keep this contract test offline and bounded.
                    p=s.Provider(self.directory/(plan['origin_airport']+plan['destination_city']),self.config['verification'],request=request)
                    quote,reason=p.verify(plan)
                    self.assertEqual(reason,'verified')
                    self.assertTrue(ready_to_send(quote))
                    self.assertEqual(quote['price'],8000)
                    self.assertEqual(calls[0]['arrival_id'],[','.join(plan['search_airports'])])
                    self.assertEqual(calls[0]['departure_id'],[plan['origin_airport']])
                    self.assertEqual(len(calls),3)

    def test_rotation_corruption_is_preserved_and_stops_selection(self):
        for rotation in [{'groups':{}}, {'groups':{'JP':-1},'cities':{},'routes':{},'origins':{}}]:
            with self.assertRaises(ServiceError):
                self.plans(previous={'rotation':rotation})

    def test_monitor_records_the_actual_airport_selected_from_a_city(self):
        plan=next(p for p in self.plans() if p['origin_airport']=='TPE' and p['destination_city']=='TYO')
        from verification import booking_quote
        quote,_=booking_quote(response({**plan,'dest_airport':'HND','price':8000}),plan,{'NRT','HND'})
        class Stub:
            used, flights = 0, []
            day='2026-10-23'
            def available(self): return 3-self.used
            def verify(self,p):
                self.used+=3
                return quote,'verified'
        with patch.object(s,'Provider',return_value=Stub()):
            _,audit=s.verify_candidates([plan],self.directory,self.config['verification'])
        key='TPE|HND|'+plan['depart']+'|'+plan['return']
        self.assertIn(key,audit['watchlist'])
        monitors=[p for p in self.plans(previous=audit) if p['candidate_kind']=='monitor']
        self.assertTrue(any(p['search_airports']==['HND'] for p in monitors))

    def test_workflow_cron_matches_taipei_hours_and_restores_coverage(self):
        source=(Path(__file__).resolve().parents[1]/'.github/workflows/daily.yml').read_text(encoding='utf-8')
        cron=re.findall(r"cron: '17 ([0-9]+) \* \* \*'",source)
        self.assertEqual(len(cron),4)
        utc={int(x) for x in cron}
        self.assertEqual({(h+8)%24 for h in utc},set(self.config['schedule']['candidate_hours']))
        self.assertLessEqual(len(self.config['schedule']['verification_hours']),2)
        self.assertEqual(source.count('verification_audit.json candidate_coverage.json manual_review.json manual_review.md destination_history.json bag_history.json flight-prices.html;'),2)


if __name__=='__main__':
    unittest.main()
