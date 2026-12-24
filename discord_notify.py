"""Discord incoming webhook delivery, with per-batch acknowledgements."""
import os
import re
import urllib.parse
import json
import uuid
from runtime import ServiceError, request_json


def webhook_url(value=None):
    value = value if value is not None else os.environ.get("DISCORD_WEBHOOK_URL", "")
    parts = urllib.parse.urlsplit(value.strip())
    if (parts.scheme != "https" or parts.netloc != "discord.com"
            or not re.fullmatch(r"/api(?:/v10)?/webhooks/\d+/[A-Za-z0-9._-]+", parts.path)
            or parts.fragment):
        raise ServiceError("DISCORD_WEBHOOK_URL 未設定或不是有效的 Discord Incoming Webhook")
    query = urllib.parse.parse_qs(parts.query)
    if set(query) - {"thread_id", "wait"}:
        raise ServiceError("Webhook 查詢參數只支援 thread_id 與 wait")
    query["wait"] = ["true"]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query, doseq=True)))


RECORD_MARK = '🏆 破紀錄新低'


def record_line(deal):
    return (f"{RECORD_MARK}｜原最低紀錄 NT${deal['previous_record']:,} → 本次新低 NT${deal['price']:,}"
            f"（再省 NT${deal['record_saving']:,}）")


def batches(heading, entries, footer):
    content = (heading + "\n" + footer).strip()
    if len(content) > 1900:
        raise ServiceError("Discord 摘要超過訊息長度限制")
    embeds, keys, size = [], [], 0
    for key, text in entries:
        if len(text) > 4000:
            raise ServiceError("單筆票價超過 Discord 卡片長度限制")
        if embeds and (len(embeds) >= 5 or size + len(text) > 5800):
            yield keys, {"content": content, "embeds": embeds, "allowed_mentions": {"parse": []}}
            embeds, keys, size = [], [], 0
        embeds.append({"description": text, "color": 15844367 if RECORD_MARK in text else 3447003})
        keys.append(key)
        size += len(text)
    yield keys, {"content": content, "embeds": embeds, "allowed_mentions": {"parse": []}}


def deliver(heading, entries, footer="", *, on_sent=None, url=None, request=None):
    target = webhook_url(url)
    request = request or request_json
    for keys, payload in batches(heading, entries, footer):
        result = request(target, body=payload)
        if not isinstance(result, dict) or not result.get("id"):
            raise ServiceError("Discord 未回傳送達確認，不記錄為已通知")
        if on_sent:
            on_sent(keys)


def deliver_dashboard(html, *, url=None, request=None):
    """Attach a portable report, requiring both message and attachment acknowledgement."""
    request = request or request_json
    filename = 'flight-prices.html'
    data = html.encode('utf-8')
    if len(data) > 7_000_000:
        raise ServiceError('互動表格超過附件大小上限，未發送')
    boundary = 'flightwatch'+uuid.uuid4().hex
    payload = {'content':'📊 機票價格觀測表｜下載附件後以瀏覽器開啟，可篩選城市、比較歷史最低與查看三組日期。\n快取參考價，雙向托運未確認；每輪會附上更新版本。',
               'allowed_mentions':{'parse':[]},'attachments':[{'id':0,'filename':filename,'description':'機票價格與歷史最低互動表格'}]}
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\nContent-Type: application/json\r\n\r\n'.encode()
            +json.dumps(payload,ensure_ascii=False).encode('utf-8')
            +f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="files[0]"; filename="{filename}"\r\nContent-Type: text/html; charset=utf-8\r\n\r\n'.encode()
            +data+f'\r\n--{boundary}--\r\n'.encode())
    result = request(webhook_url(url),headers={'Content-Type':'multipart/form-data; boundary='+boundary},raw_body=body)
    if (not isinstance(result,dict) or not result.get('id')
            or not any(a.get('filename')==filename and a.get('id') for a in result.get('attachments',[]) if isinstance(a,dict))):
        raise ServiceError('Discord 未確認收到互動表格附件，不記錄為已完成')
    return {'message_id':str(result['id']),'filename':filename}
