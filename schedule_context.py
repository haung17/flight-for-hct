"""Resolve a delayed Actions schedule without changing its original time slot."""
import datetime as dt
import os
import re

from runtime import ServiceError

TZ = dt.timezone(dt.timedelta(hours=8))


def scheduled_time(config, *, now=None, env=None):
    env = os.environ if env is None else env
    if env.get('GITHUB_EVENT_NAME') != 'schedule':
        return None
    # One cron per slot is intentional: a combined cron loses which hour was due.
    match = re.fullmatch(r'17 (\d{1,2}) \* \* \*', env.get('FLIGHT_SCHEDULE_CRON', ''))
    if not match or not 0 <= int(match[1]) <= 23:
        raise ServiceError('排程事件時段無法辨識，已停止查詢；請檢查工作流程版本')
    hour = (int(match[1]) + 8) % 24
    if hour not in config['candidate_hours']:
        raise ServiceError('排程事件與 config.json 時段不一致')
    try:
        created = dt.datetime.fromisoformat(env.get('FLIGHT_RUN_CREATED_AT', '').replace('Z', '+00:00'))
        if created.tzinfo is None:
            raise ValueError()
    except ValueError:
        raise ServiceError('缺少有效的 GitHub run 建立時間，無法安全識別排程') from None
    created = created.astimezone(TZ)
    due = created.replace(hour=hour, minute=17, second=0, microsecond=0)
    if due > created:
        due -= dt.timedelta(days=1)
    now = now or dt.datetime.now(TZ)
    if not dt.timedelta(0) <= now - due < dt.timedelta(days=1):
        raise ServiceError('排程已超過 24 小時或時間異常；請執行新的 daily，不重放過期查核')
    return due
