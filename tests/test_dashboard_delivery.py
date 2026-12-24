from email.parser import BytesParser
from email.policy import default
import io
import json
import unittest
from unittest.mock import patch,MagicMock

import discord_notify as discord
import runtime

WEBHOOK='https://discord.com/api/webhooks/123456/test-token'


class AttachmentTests(unittest.TestCase):
    def test_multipart_contains_utf8_html_and_disabled_mentions(self):
        calls=[]
        def request(url,**kwargs):
            calls.append((url,kwargs))
            return {'id':'message','attachments':[{'id':'file','filename':'flight-prices.html'}]}
        receipt=discord.deliver_dashboard('<h1>東京 NT$5,000</h1>',url=WEBHOOK,request=request)
        self.assertEqual(receipt['filename'],'flight-prices.html')
        url,args=calls[0]
        self.assertIn('wait=true',url)
        raw=('Content-Type: '+args['headers']['Content-Type']+'\r\n\r\n').encode()+args['raw_body']
        parts=list(BytesParser(policy=default).parsebytes(raw).iter_parts())
        payload=json.loads(parts[0].get_payload(decode=True))
        self.assertEqual(payload['allowed_mentions'],{'parse':[]})
        self.assertEqual(parts[1].get_filename(),'flight-prices.html')
        self.assertEqual(parts[1].get_payload(decode=True).decode(),'<h1>東京 NT$5,000</h1>')

    def test_message_without_expected_attachment_is_not_success(self):
        for result in ({},{'id':'message'},{'id':'message','attachments':[{'id':'other','filename':'wrong.txt'}]}):
            with self.assertRaises(runtime.ServiceError):
                discord.deliver_dashboard('html',url=WEBHOOK,request=lambda *a,**kw:result)

    def test_raw_body_transport_posts_exact_bytes_with_content_type(self):
        response=MagicMock()
        response.__enter__.return_value=response
        response.headers={}
        response.read.return_value=b'{"id":"ok"}'
        with patch.object(runtime.urllib.request,'urlopen',return_value=response) as send:
            runtime.request_json(WEBHOOK,raw_body=b'--fixture\r\n',headers={'Content-Type':'multipart/form-data; boundary=fixture'})
        request=send.call_args.args[0]
        self.assertEqual(request.method,'POST')
        self.assertEqual(request.data,b'--fixture\r\n')
        self.assertEqual(request.get_header('Content-type'),'multipart/form-data; boundary=fixture')
        with self.assertRaises(runtime.ServiceError):runtime.request_json(WEBHOOK,body={},raw_body=b'data')


class SiteLinkTests(unittest.TestCase):
    REPORT={'at':'2026-12-24T12:49+08:00','cities':[{}]*31,'history_routes':[{}]*101,'history_new_lows':1,
            'verified_fares':[{'origin':'TPE','city_name':'釜山','price':5532,'depart':'2027-01-02','return':'2027-01-06','checked_at':'2026-12-20T17:00:00+00:00'},
                              {'origin':'TPE','city_name':'大邱','price':4000,'depart':'2027-01-02','return':'2027-01-06','checked_at':'2026-11-12T17:00:00+00:00'}],
            'bag_dates':[{'origin':'TPE','city_id':'CRK','city_name':'克拉克','price':6805,'airline':'星宇','depart':'2027-03-01','return':'2027-03-08','observed_at':'2026-12-24T12:49+08:00'}],
            'route_comparisons':[{'city_name':'馬尼拉','current':{'origin':'TPE','price':3644}},{'city_name':'香港','current':{'origin':'TPE','price':4220}}]}

    def test_one_message_with_summary_and_working_links(self):
        calls=[]
        def request(url,**kwargs):
            calls.append(kwargs['body'])
            return {'id':'1'}
        discord.deliver_site(self.REPORT,url=WEBHOOK,request=request)
        self.assertEqual(len(calls),1)
        text=json.dumps(calls[0],ensure_ascii=False)
        for expected in ('https://flight-for-hct.pages.dev/?view=bags','view=compare','view=charts','TPE → 釜山 NT$5,532','2027-01-02 ～ 2027-01-06','查核 2026-12-21','已驗證含來回托運','31 個城市','101 條航線','2026-12-24 12:49'):
            self.assertIn(expected,text)
        self.assertNotIn('tag=連假',text)
        # Fares without a confirmed bag are useless to this reader, an airline's rule included.
        self.assertNotIn('馬尼拉',text)
        for inferred in ('克拉克','6,805','航空規定'):
            self.assertNotIn(inferred,text)
        self.assertNotIn('RMQ',text)
        # A six-week-old check is no longer a price to act on.
        self.assertNotIn('大邱',text)
        self.assertEqual(calls[0]['allowed_mentions'],{'parse':[]})

    def test_unconfirmed_or_missing_data_is_an_error(self):
        with self.assertRaises(runtime.ServiceError):discord.deliver_site(self.REPORT,url=WEBHOOK,request=lambda *a,**k:{})
        with self.assertRaises(runtime.ServiceError):discord.deliver_site({},url=WEBHOOK,request=lambda *a,**k:{'id':'1'})

    def test_every_dashboard_message_carries_the_site_link(self):
        sent=[]
        def request(url,**kwargs):
            sent.append(kwargs['raw_body'].decode())
            return {'id':'m','attachments':[{'id':'f','filename':'flight-prices.html'}]}
        discord.deliver_dashboard('x',url=WEBHOOK,request=request)
        self.assertIn('https://flight-for-hct.pages.dev/',sent[0])


if __name__=='__main__':unittest.main()
