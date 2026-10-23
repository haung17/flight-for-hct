"""Discord incoming webhook delivery, with per-batch acknowledgements."""
import os
import re
import urllib.parse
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
        embeds.append({"description": text, "color": 3447003})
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
