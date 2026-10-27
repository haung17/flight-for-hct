import copy
import datetime as dt
import unittest

import manual_review
import price_dashboard
import price_history as h
from runtime import ServiceError


class HistoryTests(unittest.TestCase):
    def report(self,price=6000,day=1,origin='TPE',run=None):
        item={'origin':origin,'origin_name':origin,'city_id':'TYO','city_name':'東京','destination':'NRT',
              'depart':'2026-12-01','return':'2026-12-05','price':price,'baggage_status':'unconfirmed',
              'airline':'test','source_observed_at':'2026-10-28'}
        return {'at':f'2026-11-{day:02d}T10:17+08:00','run_id':run or str(day),'run_attempt':'1',
                'route_quotes':[item],'cities':[],'source_candidates':1,'source_errors':[],'options_count':0}

    def test_first_equal_lower_higher_use_prior_minimum_and_keep_trip_proof(self):
        state={}
        for day,price,status,prior in [(1,6000,'first',None),(2,6000,'equal',6000),(3,5000,'new-low',6000),(4,7000,'higher',5000)]:
            state,r=h.observe(state,self.report(price,day))
            row=r['route_comparisons'][0]
            self.assertEqual(row['status'],status)
            self.assertEqual(row['previous_low']['price'] if row['previous_low'] else None,prior)
            self.assertEqual(r['history_new_lows'],int(status=='new-low'))
        best=state['routes']['TPE|TYO']['best']
        self.assertEqual((best['price'],best['at'],best['depart']),(5000,'2026-11-03T10:17+08:00','2026-12-01'))
        self.assertEqual(len(state['routes']['TPE|TYO']['daily']),4)

    def test_replay_same_run_retains_comparison_without_counting_again(self):
        state,_=h.observe({},self.report(6000))
        state,result=h.observe(state,self.report(5000,2))
        before=copy.deepcopy(state)
        replay=self.report(5000,2)
        replay['at']='2026-11-02T12:17+08:00'
        state,second=h.observe(state,replay)
        self.assertEqual(state,before)
        self.assertEqual(second['route_comparisons'],result['route_comparisons'])

    def test_same_day_multiple_observations_keep_daily_minimum(self):
        state,_=h.observe({},self.report(6000))
        later=self.report(5000,run='later')
        later['at']='2026-11-01T20:17+08:00'
        state,_=h.observe(state,later)
        self.assertEqual(len(state['routes']['TPE|TYO']['daily']),1)
        self.assertEqual(state['routes']['TPE|TYO']['daily']['2026-11-01']['price'],5000)

    def test_origins_are_independent_absent_routes_remain_in_history(self):
        state,_=h.observe({},self.report(6000))
        state,r=h.observe(state,self.report(8000,2,'RMQ'))
        self.assertEqual(r['route_comparisons'][0]['status'],'first')
        self.assertEqual(len(r['history_routes']),2)
        self.assertFalse(next(x for x in r['history_routes'] if x['key']=='TPE|TYO')['present'])
        self.assertEqual(state['routes']['TPE|TYO']['best']['price'],6000)

    def test_old_daily_points_expire_but_lifetime_low_survives(self):
        state,_=h.observe({},self.report(4000))
        newer=self.report(9000,run='new-year')
        newer['at']='2028-01-01T10:17+08:00'
        state,r=h.observe(state,newer)
        self.assertEqual(state['routes']['TPE|TYO']['best']['price'],4000)
        self.assertEqual(list(state['routes']['TPE|TYO']['daily']),['2028-01-01'])
        self.assertEqual(r['route_comparisons'][0]['delta'],5000)

    def test_invalid_state_or_backward_new_observation_fails_without_mutation(self):
        state,_=h.observe({},self.report())
        for bad in ({'version':2}, {**state,'routes':{'TPE|TYO':{'best':{'price':0}}}}):
            original=copy.deepcopy(bad)
            with self.assertRaises(ServiceError): h.observe(bad,self.report(5000,2))
            self.assertEqual(bad,original)
        old=self.report(run='older')
        old['at']='2026-10-01T10:00+08:00'
        with self.assertRaises(ServiceError):h.observe(state,old)

    def test_bootstrap_uses_only_saved_real_options_from_previous_report(self):
        previous=self.report(6000)
        previous['cities']=[{'id':'TYO','name':'東京','options':previous.pop('route_quotes')}]
        state,r=h.with_history({},self.report(5000,2),previous)
        self.assertEqual(r['route_comparisons'][0]['previous_low']['price'],6000)
        self.assertEqual(r['route_comparisons'][0]['status'],'new-low')

    def test_all_origin_minima_survive_three_date_display_cut(self):
        fares=[]
        for origin,price in [('TPE',4000),('RMQ',9000)]:
            for day in (1,2,3,4):
                fares.append({'origin_airport':origin,'dest':'TYO','dest_airport':'NRT','depart':f'2026-12-{day:02d}',
                              'return':f'2026-12-{day+4:02d}','price':price+day,'airline':'IT','flight':'200'})
        r=manual_review.build_report(fares,'2026-11-01T10:17+08:00',name=str,airline_name=str)
        self.assertTrue(all(o['origin']=='TPE' for o in r['cities'][0]['options']))
        state,_=h.observe({},r)
        self.assertEqual(state['routes']['RMQ|TYO']['best']['price'],9001)

    def test_dashboard_escapes_embedded_json_and_table_has_prior_comparison(self):
        state,_=h.observe({},self.report(6000))
        _,r=h.observe(state,self.report(5000,2))
        r['route_comparisons'][0]['city_name']='</script><img src=x onerror=alert(1)>'
        html=price_dashboard.render(r)
        self.assertNotIn('</script><img',html)
        self.assertIn('\\u003c/script\\u003e',html)
        self.assertIn('default-src',html)
        text=h.table_markdown(r)
        self.assertIn('NT$6,000',text)
        self.assertIn('-1,000',text)
        self.assertIn('創觀測新低',text)


if __name__=='__main__':unittest.main()
