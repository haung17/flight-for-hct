import unittest
import urllib.parse

import discord_notify
import manual_review as review


class ManualReviewTests(unittest.TestCase):
    def fare(self, **changes):
        row={'origin_airport':'TPE','dest':'TYO','dest_airport':'NRT','depart':'2026-11-03',
             'return':'2026-11-07','price':8000,'airline':'IT','flight':'200','airport_confirmed':True,
             'departure_at':'2026-11-03T10:00:00+08:00','return_at':'2026-11-07T11:30:00+09:00'}
        return {**row,**changes}

    def report(self, fares):
        return review.build_report(fares,'2026-10-27T21:00+08:00',name=lambda code:code,airline_name=lambda code:code)

    def test_city_aliases_merge_and_same_dates_keep_cheapest_origin_and_airport(self):
        fares=[self.fare(price=9000),self.fare(dest='HND',dest_airport='HND',price=7000),
               self.fare(origin_airport='RMQ',price=6000),
               self.fare(depart='2026-11-04',price=5000),
               self.fare(depart='2026-11-05',price=8000),self.fare(depart='2026-11-06',price=4000)]
        report=self.report(fares)
        self.assertEqual(len(report['cities']),1)
        city=report['cities'][0]
        self.assertEqual((city['id'],city['date_pairs_found']),('TYO',4))
        self.assertEqual([o['price'] for o in city['options']],[4000,5000,6000])
        self.assertEqual(city['options'][2]['origin'],'RMQ')
        self.assertEqual(len({(o['depart'],o['return']) for o in city['options']}),3)

    def test_probe_monitor_invalid_prices_never_become_available_fares(self):
        fares=[self.fare(candidate_kind='probe',price=None),self.fare(candidate_kind='monitor',price=5000)]
        fares += [self.fare(price=p) for p in (None,False,0,-10,float('inf'),float('nan'),'5000')]
        report=self.report(fares)
        self.assertEqual(report['cities'],[])
        self.assertIn('無法列出三組',review.markdown(report))

    def test_unknown_source_fields_are_explicit_not_invented(self):
        report=self.report([self.fare(departure_at='2026-11-03',return_at='',flight='',airline='',airport_confirmed=False)])
        card=review.entries(report)[0][1]
        for text in ('僅找到 1 組','起飛時刻未提供','雙向托運未確認','來源未提供','回程班號未提供','來源機場待確認'):
            self.assertIn(text,card)
        self.assertNotIn('已驗證',card)
        self.assertNotIn('00:00',card)

    def test_source_clock_and_timezone_preserved_and_bad_times_not_used(self):
        self.assertEqual(review.source_time('2026-11-03T10:00:00+08:00','2026-11-03'),'2026-11-03 10:00 UTC+0800')
        self.assertIn('時區未提供',review.source_time('2026-11-03T10:00:00','2026-11-03'))
        self.assertIn('起飛時刻未確認',review.source_time('2026-11-04T10:00:00Z','2026-11-03'))
        self.assertIn('起飛時刻未提供',review.source_time('2026-11-03T99:00:00Z','2026-11-03'))

    def test_links_encode_matching_airports_dates_and_passengers(self):
        links=review.search_links(self.fare())
        query=urllib.parse.parse_qs(urllib.parse.urlsplit(links['google']).query)
        self.assertIn('TPE to NRT round trip 2026-11-03 return 2026-11-07 1 adult',query['q'][0])
        self.assertEqual(query['curr'],['TWD'])
        self.assertIn('/tpe/nrt/261103/261107/',links['skyscanner'])
        self.assertIn('adults=1',links['skyscanner'])

    def test_realistic_all_city_cards_fit_discord_batches_without_losing_options(self):
        fares=[]
        for dest in ('HKG','NRT','ICN','KUL','BKK','DAD','SIN'):
            for day in (3,4,5):
                fares.append(self.fare(dest=dest,dest_airport=dest,depart=f'2026-11-{day:02d}',price=4000+day))
        report=self.report(fares)
        cards=review.entries(report)
        sent=list(discord_notify.batches('head',cards,'footer'))
        self.assertEqual(report['options_count'],21)
        self.assertEqual([key for keys,_ in sent for key in keys],[key for key,_ in cards])
        self.assertGreater(len(sent),1)
        for _,payload in sent:
            self.assertLessEqual(sum(len(e['description']) for e in payload['embeds']),5800)
            self.assertTrue(all(len(e['description'])<=4000 for e in payload['embeds']))
            self.assertEqual(payload['allowed_mentions'],{'parse':[]})


if __name__=='__main__':
    unittest.main()
