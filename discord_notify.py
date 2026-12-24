"""Discord incoming webhook delivery, with per-batch acknowledgements."""
import datetime as dt
import os
import re
import urllib.parse
import json
import uuid
from bag_prices import cheapest
from runtime import SITE, ServiceError, request_json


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


def deliver_site(report, *, url=None, request=None):
    """One message linking the public site, summarised from the last saved report."""
    if not report.get('cities') or not report.get('route_comparisons'):
        raise ServiceError('沒有已保存的票價資料，未發送網站連結')
    def link(label, **query):
        return f"[{label}]({SITE}?{urllib.parse.urlencode(query)})"
    now = dt.datetime.fromisoformat(report['at'])
    bags = sorted((d for d in report.get('verified_fares', []) if now-dt.datetime.fromisoformat(d['checked_at']) <= dt.timedelta(days=7)),
                  key=lambda d: d['price'])
    def checked(value):
        return dt.datetime.fromisoformat(value).astimezone(dt.timezone(dt.timedelta(hours=8))).date().isoformat()
    text = '\n'.join([
        f"**🧳 {link('含來回托運', view='bags')}｜{len(bags)} 組在 7 天內查核**",
        *([f"{d['origin']} → {d['city_name']} NT${d['price']:,}｜{d['depart']} ～ {d['return']}（查核 {checked(d['checked_at'])}）" for d in bags[:5]]
          or ['最近 7 天沒有查到含托運的票。']),
        '查核當時的含托運總價，訂購前請重新確認。', '',
        '**✈️ 航空規定含托運｜本輪最低 5 條**',
        *([f"{r['origin']} → {r['city_name']} NT${r['price']:,}｜{r['airline']}｜{r['depart']} ～ {r['return']}" for r in cheapest(report)[:5]]
          or ['本輪沒有符合的快取票價。']),
        '這些航空最便宜的經濟艙也含托運；價格來自快取，訂票前請再確認。', '',
        f"**{link('含托運比價', view='compare')}** · **{link('圖表總覽', view='charts')}**",
        f"{link('連假可飛', tag='連假可飛')} · {link('請假 2 天內', tag='請假≤2天')} · {link('近 90 天低檔', sort='tier')}", '',
        f"本輪 {len(report['cities'])} 個城市，累計 {len(report['history_routes'])} 條航線，{report['history_new_lows']} 條創觀測新低。",
        f"資料時間：{report['at'].replace('T', ' ').replace('+08:00', '')}（台灣）"])
    deliver('🌐 機票價格網站', [('site', text)], SITE, url=url, request=request)


def deliver_dashboard(html, *, url=None, request=None):
    """Attach a portable report, requiring both message and attachment acknowledgement."""
    request = request or request_json
    filename = 'flight-prices.html'
    data = html.encode('utf-8')
    if len(data) > 7_000_000:
        raise ServiceError('互動表格超過附件大小上限，未發送')
    boundary = 'flightwatch'+uuid.uuid4().hex
    payload = {'content':'📊 機票價格觀測表｜下載附件後以瀏覽器開啟，可篩選城市、比較歷史最低與查看三組日期。\n🧳 只看含來回托運：'+SITE+'?view=bags\n📉 含托運比價：'+SITE+'?view=compare\n🌐 圖表總覽：'+SITE+'?view=charts\n快取參考價，雙向托運未確認；每輪會附上更新版本。',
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
