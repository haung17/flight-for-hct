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


if __name__=='__main__':unittest.main()
