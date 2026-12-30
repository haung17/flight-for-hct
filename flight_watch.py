#!/usr/bin/env python3
"""Taiwan round-trip prices -> Discord. Adapted from flight-watch; see UPSTREAM.md."""
import argparse
import collections
import hashlib
import datetime as dt
import json
import math
import os
import re
import statistics
import sys
import time
import urllib.parse
from pathlib import Path

from runtime import ServiceError, load_env, load_json, save_json, request_json, run_lock
from discord_notify import deliver, webhook_url, deliver_dashboard, deliver_site, record_line
from serpapi_provider import verify_candidates
from verification import ready_to_send
from schedule_context import scheduled_time
import manual_review
import price_history
import trip_tags
import verified_records
import bag_prices
from price_history import with_history
from price_dashboard import prepare, render as render_dashboard
from destination_search import (CITIES, BY_CODE, GROUPS, AIRPORT_NAMES, build_search_plans, coverage, describe_checks, validate_catalog, visited_routes)

ROOT = Path(__file__).resolve().parent
load_env(ROOT / ".env")
CONFIG = load_json(ROOT / "config.json", {})
DATA_DIR = ROOT / "data"
TZ = dt.timezone(dt.timedelta(hours=8))
TODAY = dt.datetime.now(TZ).date()
TODAY_S = TODAY.isoformat()
BASELINE_FILE = DATA_DIR / "verified_baseline.json"
BAG_SEED_FILE = ROOT / "bag_history_seed.json"
CHECKS_SEED_FILE = ROOT / "verified_checks_seed.json"
SEEN_FILE = DATA_DIR / "verified_seen.json"
STATE_FILE = DATA_DIR / "verified_state.json"
LAST_RUN_FILE = DATA_DIR / "last_run.json"

CITY = {  # 代碼: (中文名, 國家)
    "TYO": ("東京", "日本"), "OSA": ("大阪", "日本"), "NGO": ("名古屋", "日本"), "FUK": ("福岡", "日本"),
    "OKA": ("沖繩", "日本"), "SPK": ("札幌", "日本"), "SDJ": ("仙台", "日本"), "KMJ": ("熊本", "日本"),
    "HKD": ("函館", "日本"), "KOJ": ("鹿兒島", "日本"), "OKJ": ("岡山", "日本"), "TAK": ("高松", "日本"),
    "KIJ": ("新潟", "日本"), "HIJ": ("廣島", "日本"), "AOJ": ("青森", "日本"), "IBR": ("茨城", "日本"),
    "FSZ": ("靜岡", "日本"), "SEL": ("首爾", "韓國"), "PUS": ("釜山", "韓國"), "CJU": ("濟州", "韓國"),
    "TAE": ("大邱", "韓國"), "HKG": ("香港", "香港"), "MFM": ("澳門", "澳門"), "BKK": ("曼谷", "泰國"),
    "CNX": ("清邁", "泰國"), "HKT": ("普吉島", "泰國"), "SIN": ("新加坡", "新加坡"), "KUL": ("吉隆坡", "馬來西亞"),
    "PEN": ("檳城", "馬來西亞"), "BKI": ("亞庇", "馬來西亞"), "SGN": ("胡志明市", "越南"), "HAN": ("河內", "越南"),
    "DAD": ("峴港", "越南"), "CXR": ("芽莊", "越南"), "PQC": ("富國島", "越南"), "MNL": ("馬尼拉", "菲律賓"),
    "CEB": ("宿霧", "菲律賓"), "CRK": ("克拉克", "菲律賓"), "JKT": ("雅加達", "印尼"), "SUB": ("泗水", "印尼"),
    "DPS": ("峇里島", "印尼"), "PNH": ("金邊", "柬埔寨"), "RGN": ("仰光", "緬甸"), "GUM": ("關島", "關島"),
    "ROR": ("帛琉", "帛琉"), "LAX": ("洛杉磯", "美國"), "SFO": ("舊金山", "美國"), "SEA": ("西雅圖", "美國"),
    "NYC": ("紐約", "美國"), "ONT": ("安大略", "美國"), "DFW": ("達拉斯", "美國"), "IAH": ("休士頓", "美國"),
    "CHI": ("芝加哥", "美國"), "PHX": ("鳳凰城", "美國"), "YVR": ("溫哥華", "加拿大"), "YTO": ("多倫多", "加拿大"),
    "LON": ("倫敦", "英國"), "PAR": ("巴黎", "法國"), "AMS": ("阿姆斯特丹", "荷蘭"), "VIE": ("維也納", "奧地利"),
    "MUC": ("慕尼黑", "德國"), "FRA": ("法蘭克福", "德國"), "PRG": ("布拉格", "捷克"), "MIL": ("米蘭", "義大利"),
    "ROM": ("羅馬", "義大利"), "IST": ("伊斯坦堡", "土耳其"), "DXB": ("杜拜", "阿聯"), "SYD": ("雪梨", "澳洲"),
    "BNE": ("布里斯本", "澳洲"), "MEL": ("墨爾本", "澳洲"), "AKL": ("奧克蘭", "紐西蘭"),
    "TPE": ("台北", "台灣"), "KHH": ("高雄", "台灣"), "RMQ": ("台中", "台灣"),
}

AIRLINES = {
    "BR": "長榮", "CI": "華航", "JX": "星宇", "IT": "台灣虎航", "AE": "華信", "B7": "立榮",
    "MM": "樂桃", "GK": "捷星日本", "3K": "捷星亞洲", "TR": "酷航", "VJ": "越捷", "VZ": "泰越捷",
    "Z2": "菲律賓亞航", "5J": "宿霧太平洋", "ZE": "易斯達", "7C": "濟州航空", "LJ": "真航空",
    "TW": "德威", "RS": "首爾航空", "BX": "釜山航空", "KE": "大韓", "OZ": "韓亞", "NH": "全日空",
    "JL": "日航", "CX": "國泰", "UO": "香港快運", "HX": "香港航空", "NX": "澳門航空", "SQ": "新航",
    "TG": "泰航", "SL": "泰獅航", "FD": "泰亞航", "VN": "越南航空", "PR": "菲航", "D7": "亞航X",
    "AK": "亞航", "MH": "馬航", "OD": "峇迪克", "GA": "印尼航空", "UA": "聯合", "DL": "達美",
    "AA": "美航", "AS": "阿拉斯加", "AC": "加航", "TK": "土航", "EK": "阿聯酋", "KL": "荷航",
    "QF": "澳航", "NZ": "紐航", "BC": "天馬", "VA": "維珍澳洲",
}



CITY["TSA"] = ("松山", "台灣")
for _city in CITIES:
    for _code in [_city['id'], *_city['airports']]:
        CITY[_code] = (AIRPORT_NAMES.get(_code,_city['name']), GROUPS.get(_city['country'],_city.get('country_name',_city['country'])))
CITY['TPE'] = ('台北桃園','台灣')
CATALOG = {}
FETCH_STATS = {}


def validate_config():
    if CONFIG.get("one_way") is not False or CONFIG.get("currency", "").lower() != "twd":
        raise ServiceError("此版本只支援 one_way=false 與 currency=twd")
    if not CONFIG.get("origins") or any(o not in {"TPE", "RMQ"} for o in CONFIG["origins"]):
        raise ServiceError("origins 僅支援 TPE（桃園）、RMQ（台中）")
    cache_only = CONFIG.get("cache_only_origins", [])
    if not isinstance(cache_only, list) or any(o not in {"KHH", "TSA"} for o in cache_only):
        raise ServiceError("cache_only_origins 僅支援 KHH（高雄）、TSA（松山），或 [] 表示停用")
    verification = CONFIG.get("verification", {})
    known = {c["id"] for c in CITIES} | set(city_to_region())
    core = verification.get("core_destinations", [])
    if not isinstance(core, list) or any(c not in known for c in core) or len(core) != len(set(core)):
        raise ServiceError("verification.core_destinations 應為不重複的已設定城市代碼，或 [] 表示停用")
    ratio = verification.get("record_jump_threshold_ratio", 1.05)
    if type(ratio) not in (int, float) or not 1 <= ratio <= 1.5:
        raise ServiceError("verification.record_jump_threshold_ratio 應為 1–1.5")
    for key, default, lo, hi in (("jump_daily_limit", 1, 0, 2), ("jump_recheck_days", 7, 1, 30), ("jump_min_drop_twd", 300, 1, 10000),
                                 ("core_recheck_days", 7, 1, 30), ("core_retry_days", 2, 1, 30)):
        if type(verification.get(key, default)) is not int or not lo <= verification.get(key, default) <= hi:
            raise ServiceError(f"verification.{key} 應為 {lo}–{hi} 的整數")
    for key, upper in (("month_limit", 240), ("day_limit", 8), ("run_limit", 6)):
        value = verification.get(key)
        if type(value) is not int or not 3 <= value <= upper:
            raise ServiceError(f"verification.{key} 必須為 3–{upper} 的整數")
    for key in ('candidate_hours','verification_hours'):
        hours = CONFIG.get('schedule',{}).get(key)
        if not isinstance(hours,list) or not hours or any(type(h) is not int or not 0<=h<=23 for h in hours) or len(hours)!=len(set(hours)):
            raise ServiceError(f"schedule.{key} 必須為不重複的 0–23 小時清單")
    if len(CONFIG['schedule']['verification_hours'])>2 or not set(CONFIG['schedule']['verification_hours'])<=set(CONFIG['schedule']['candidate_hours']):
        raise ServiceError('免費方案每日最多兩個驗證時段，且須包含在候選搜尋時段')
    validate_catalog(CONFIG)
    if CONFIG["max_transfers"] != 0:
        raise ServiceError("含托運驗證目前僅接受雙向直飛")
    for key, lo, hi in (("min_days_ahead", 0, 365), ("max_days_ahead", 1, 365),
                        ("page_limit", 1, 1000), ("max_pages", 1, 20), ("dedupe_days", 1, 90),
                        ("max_transfers", 0, 2)):
        value = CONFIG.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
            raise ServiceError(f"config.json 的 {key} 應為 {lo}–{hi} 的整數")
    if CONFIG["max_days_ahead"] < CONFIG["min_days_ahead"]:
        raise ServiceError("最晚出發天數不可早於最早出發天數")
    if "其他國際" not in CONFIG.get("regions", {}):
        raise ServiceError("regions 必須包含其他國際的行程條件")
    if not isinstance(CONFIG.get("destinations"), list) or any(not isinstance(c, str) or not re.fullmatch(r"[A-Z]{3}", c) for c in CONFIG["destinations"]):
        raise ServiceError("destinations 應為大寫三碼城市清單，或 [] 表示不限")
    if not re.fullmatch(r"[a-z]{2}|", CONFIG.get("market", "")):
        raise ServiceError("market 應為空字串或 API 支援的小寫兩碼市場")
    countries = CONFIG.get("excluded_countries", [])
    if not isinstance(countries, list) or any(not isinstance(v, str) or not re.fullmatch(r"[A-Z]{2}", v) for v in countries):
        raise ServiceError("excluded_countries 應為兩碼代碼清單")
    try:
        for key in ("departure_from", "departure_to"):
            if CONFIG.get(key):
                dt.date.fromisoformat(CONFIG[key])
        for key in ("excluded_departure_dates", "excluded_return_dates"):
            if not isinstance(CONFIG.get(key, []), list):
                raise ValueError()
            for value in CONFIG.get(key, []):
                dt.date.fromisoformat(value)
        if CONFIG.get("departure_from") and CONFIG.get("departure_to") and CONFIG["departure_from"] > CONFIG["departure_to"]:
            raise ValueError()
    except (ValueError, TypeError):
        raise ServiceError("日期條件格式錯誤或起訖順序不符，請使用 YYYY-MM-DD") from None
    for spec in CONFIG.get("regions", {}).values():
        days = spec.get("trip_days", [])
        if len(days) != 2 or not all(type(v) is int for v in days) or not 1 <= days[0] <= days[1] <= 60:
            raise ServiceError("regions.*.trip_days 應為 [最短, 最長]，範圍 1–60")
    ranking = CONFIG.get("ranking", {})
    if not 0 < ranking.get("min_drop", 0) < 1 or not 1 <= ranking.get("top_n", 0) <= 30:
        raise ServiceError("ranking.min_drop 或 top_n 設定錯誤")
    if not 1 <= ranking.get("min_history_days", 0) <= 30 or ranking.get("min_saving", -1) < 0:
        raise ServiceError("ranking 的歷史天數或最低節省金額設定錯誤")
    drop = ranking.get("min_record_drop_twd", 100)
    if type(drop) is not int or drop < 1:
        raise ServiceError("ranking.min_record_drop_twd 應為正整數")
    if not ranking["min_drop"] <= ranking.get("big_drop", 0) < 1:
        raise ServiceError("ranking.big_drop 應大於等於 min_drop 且小於 1")
    if type(CONFIG.get("diversity", {}).get("max_per_country")) is not int or CONFIG["diversity"]["max_per_country"] < 1:
        raise ServiceError("diversity.max_per_country 應為正整數")
    budgets = [CONFIG.get("max_price")] + list(CONFIG.get("budgets", {}).values())
    if any(v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0 or not math.isfinite(v)) for v in budgets):
        raise ServiceError("票價上限應為正數，或 null 表示不限制")


def name(code):
    return CITY.get(code, (CATALOG.get(code, {}).get("name", code), ""))[0]


def country(code):
    return CITY.get(code, ("", CATALOG.get(code, {}).get("country_code", "")))[1]


def all_origins():
    return [*CONFIG["origins"], *CONFIG.get("cache_only_origins", [])]


def nation_of(code):
    known = {"日本": "JP", "韓國": "KR", "香港": "HK", "澳門": "MO", "泰國": "TH", "新加坡": "SG",
             "馬來西亞": "MY", "越南": "VN", "菲律賓": "PH", "印尼": "ID", "柬埔寨": "KH", "緬甸": "MM",
             "關島": "GU", "帛琉": "PW", "美國": "US", "加拿大": "CA", "英國": "GB", "法國": "FR",
             "荷蘭": "NL", "奧地利": "AT", "德國": "DE", "捷克": "CZ", "義大利": "IT", "土耳其": "TR",
             "阿聯": "AE", "澳洲": "AU", "紐西蘭": "NZ", "台灣": "TW"}
    return CATALOG.get(code, {}).get("country_code") or known.get(country(code), country(code))


def airline_name(code):
    return AIRLINES.get(code, code or "航空公司待確認")


def excluded(code):
    return nation_of(code) in CONFIG.get("excluded_countries", [])


def hidden(origin, city_id):
    """Outside the current scope. Saved history is kept, so widening the scope later loses nothing."""
    wanted = CONFIG.get("destinations", [])
    return origin not in all_origins() or excluded(city_id) or bool(wanted and city_id not in wanted)


def city_to_region():
    return {c: region for region, spec in CONFIG["regions"].items() for c in spec.get("cities", [])}


def months_ahead(n=None):
    last = TODAY + dt.timedelta(days=CONFIG["max_days_ahead"])
    year, month = TODAY.year, TODAY.month
    result = []
    while (year, month) <= (last.year, last.month):
        result.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return result


def load_catalog(dry=False):
    global CATALOG
    cached = load_json(DATA_DIR / "cities.json", {})
    if cached.get("date") == TODAY_S and isinstance(cached.get("cities"), dict):
        CATALOG = cached["cities"]
        return []
    try:
        rows = request_json("https://api.travelpayouts.com/data/en/cities.json")
        if not isinstance(rows, list) or not rows:
            raise ServiceError("城市資料回傳格式錯誤")
        catalog = {r["code"]: {"name": r.get("name", r["code"]), "country_code": r["country_code"]}
                   for r in rows if isinstance(r, dict) and re.fullmatch(r"[A-Z]{3}", str(r.get("code", "")))
                   and re.fullmatch(r"[A-Z]{2}", str(r.get("country_code", "")))}
        if not catalog:
            raise ServiceError("城市資料沒有有效國別")
        CATALOG = catalog
        if not dry:
            save_json(DATA_DIR / "cities.json", {"date": TODAY_S, "cities": CATALOG})
        return []
    except ServiceError as exc:
        CATALOG = cached.get("cities", {}) if isinstance(cached.get("cities"), dict) else {}
        return [f"城市國別資料更新失敗（{exc}）；僅使用既有可辨識目的地"]


def parse_timestamp(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else None
    except ValueError:
        return None


def route_of(f):
    return f"{f['origin_airport']}-{f['dest_airport']}"


def comparison_key(f):
    proof = f.get("verification")
    signature = ""
    if proof:
        signature = "#" + hashlib.sha256(json.dumps([proof.get("seller"), proof.get("fare_name"), proof.get("policy")],
                                                   ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    return "|".join([route_of(f), f["depart"][:7], f["depart"], f["return"],
                     f["airline"], f["flight"].replace("|", "/") + signature, str(f["transfers"]), str(f["return_transfers"]),
                     f.get("cabin", "economy"), f["currency"], f["market"]])


def trip_ok(f):
    try:
        depart, ret = dt.date.fromisoformat(f["depart"]), dt.date.fromisoformat(f["return"])
        ahead = (depart - TODAY).days
        days = (ret - depart).days + 1
        lo, hi = CONFIG["regions"][f["region"]]["trip_days"]
        valid = CONFIG["min_days_ahead"] <= ahead <= CONFIG["max_days_ahead"] and ret > depart and lo <= days <= hi
        if f["depart"] in CONFIG.get("excluded_departure_dates", []) or f["return"] in CONFIG.get("excluded_return_dates", []):
            valid = False
        for key in ("departure_from", "departure_to"):
            bound = CONFIG.get(key)
            if bound and ((key.endswith("from") and depart < dt.date.fromisoformat(bound))
                          or (key.endswith("to") and depart > dt.date.fromisoformat(bound))):
                valid = False
        return valid, days
    except (ValueError, KeyError, TypeError):
        return False, None


def region_in_scope(dest):
    """The region whose trip rules apply, or None for a destination that is not followed."""
    if not isinstance(dest, str) or not re.fullmatch(r"[A-Z]{3}", dest):
        return None
    dest_city = BY_CODE.get(dest)
    source_country = CATALOG.get(dest, {}).get("country_code")
    if dest in {"TPE", "TSA", "KHH", "RMQ"} or source_country == "TW" or country(dest) == "台灣":
        return None
    if not country(dest) and not source_country or excluded(dest):
        return None
    destinations = CONFIG.get("destinations", [])
    if destinations and dest not in destinations and not (dest_city and set(destinations)&{dest_city['id'],*dest_city['airports']}):
        return None
    return dest_city['region'] if dest_city else city_to_region().get(dest, "其他國際")


def normalize_fare(t, origin, payload_currency=None):
    if not isinstance(t, dict):
        return None
    dest = t.get("destination")
    region = region_in_scope(dest)
    if region is None:
        return None
    dest_city, destinations = BY_CODE.get(dest), CONFIG.get("destinations", [])
    for key in ("transfers", "return_transfers"):
        if type(t.get(key)) is not int or not 0 <= t[key] <= CONFIG["max_transfers"]:
            return None
    if t.get("trip_class") not in (None, 0) or (t.get("one_way") is not None and t.get("one_way") is not False):
        return None
    price = t.get("price")
    if not isinstance(price, (int, float)) or isinstance(price, bool) or not math.isfinite(price) or price <= 0:
        return None
    response_currency = t.get("currency", payload_currency)
    if response_currency is not None and str(response_currency).lower() != "twd":
        return None
    origin_code = t.get("origin") or origin
    if not isinstance(origin_code, str):
        return None
    if origin_code != origin or origin not in all_origins():
        return None
    origin_airport = t.get("origin_airport") or origin_code
    if not isinstance(origin_airport, str):
        return None
    if origin_airport != origin:
        return None
    dest_airport = t.get("destination_airport") or dest
    if not re.fullmatch(r"[A-Z]{3}", str(dest_airport or "")):
        return None
    if dest_city and t.get('destination_airport') and dest_airport not in dest_city['airports']:
        return None
    if destinations and dest_city and dest_city['id'] not in destinations and dest_airport not in destinations:
        return None
    if dest_airport in {'ITM','OKD'}:
        return None
    expiry = parse_timestamp(t.get("expires_at"))
    found = parse_timestamp(t.get("found_at"))
    link = t.get("link", "")
    search_date = None
    if isinstance(link, str):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)
        value = query.get("search_date", [""])[0]
        if re.fullmatch(r"\d{8}", value):
            try:
                search_date = dt.datetime.strptime(value, "%d%m%Y").date()
            except ValueError:
                pass
    now = dt.datetime.now(dt.timezone.utc)
    if t.get("expires_at") and (expiry is None or expiry <= now):
        return None
    if t.get("found_at") and (found is None or found > now + dt.timedelta(minutes=5)
                               or now - found > dt.timedelta(hours=48)):
        return None
    if found is None and search_date and not 0 <= (TODAY - search_date).days <= 2:
        return None
    source_link = "https://www.aviasales.com" + link if isinstance(link, str) and link.startswith("/search/") else ""
    f = {"origin": origin_code, "origin_airport": origin_airport, "dest": dest,
         "dest_airport": dest_airport, "region": region, "price": int(round(price)),
         "airline": str(t.get("airline") or ""), "flight": str(t.get("flight_number") or ""),
         "depart": str(t.get("departure_at") or "")[:10], "return": str(t.get("return_at") or "")[:10],
         "departure_at": str(t.get("departure_at") or ""), "return_at": str(t.get("return_at") or ""),
         "transfers": t["transfers"], "return_transfers": t["return_transfers"], "cabin": "economy",
         "currency": "twd", "market": CONFIG.get("market", ""), "link": source_link,
         "found_at": found.isoformat() if found else None, "expires_at": expiry.isoformat() if expiry else None,
         "source_search_date": search_date.isoformat() if search_date else None,
         "airport_confirmed": bool(t.get("origin_airport") and t.get("destination_airport")),
         "country_code": nation_of(dest), "destination_label": name(dest)}
    ok, days = trip_ok(f)
    if not ok:
        return None
    if f["price"] <= 0:
        return None
    budget = CONFIG.get("budgets", {}).get(dest, CONFIG.get("max_price"))
    if budget is not None and f["price"] > budget:
        return None
    f["days"] = days
    return f


# One run asks about 350 questions; the service allows 600 a minute.
REQUEST_GAP = 0.15
# Usually about 50 seconds are enough. On 2026-12-27 a request took about 2 on average, 700 for a whole run, and
# a limit of 150 turned that slow run into a failed one. A few hung requests of 21 seconds each must fit in as well.
# daily.yml cancels the job after 30 minutes: half of them stay free for the rest of the run.
FETCH_SECONDS = 900
# Losing more than this share of the answers is a reported problem; one lost answer never is.
# A lost month hides the cheapest tickets, a lost date pair only the dearer airlines of those dates.
LOST_MONTHS, LOST_DATES = 0.1, 0.3
# A share says little about fewer questions than this: one lost answer is accepted, two are not.
SMALL_SAMPLE = 10


def fare_page(token, question):
    params = {"direct": str(CONFIG["max_transfers"] == 0).lower(), "sorting": "price", "currency": "twd",
              "one_way": "false", "unique": "false", "limit": CONFIG["page_limit"], **question}
    if CONFIG.get("market"):
        params["market"] = CONFIG["market"]
    payload = request_json("https://api.travelpayouts.com/aviasales/v3/prices_for_dates?" + urllib.parse.urlencode(params),
                           headers={"X-Access-Token": token}, timeout=10, attempts=2)
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise ServiceError("API 回報查詢失敗")
    rows = payload.get("data")
    if rows == {}:
        rows = []
    if not isinstance(rows, list):
        raise ServiceError("API 票價清單格式錯誤")
    if payload.get("currency") and str(payload["currency"]).lower() != "twd":
        raise ServiceError("API 回傳幣別不符 TWD")
    return rows, payload.get("currency")


def fetch_direct_fares(token):
    """A monthly answer holds only the cheapest ticket of each date pair, so it is used to find dates.
    Asking for those exact dates then returns every airline."""
    global FETCH_STATS
    stats = FETCH_STATS = dict.fromkeys(("requests", "successful_queries", "failed_queries", "skipped_queries",
                                         "rejected", "truncated"), 0)
    fares, errors = {}, []
    ready = time.monotonic()
    stop = ready + FETCH_SECONDS

    def ask(label, questions, tolerated):
        """Every row found. Losing too many answers, or having none at all, is one reported problem."""
        nonlocal ready
        found, lost = [], collections.Counter()
        for question in questions:
            for page in range(1, CONFIG["max_pages"] + 1):
                time.sleep(max(0, ready - time.monotonic()))
                if time.monotonic() > stop:
                    stats["skipped_queries"] += 1
                    lost[f"超過 {FETCH_SECONDS} 秒上限"] += 1
                    break
                ready = time.monotonic() + REQUEST_GAP
                stats["requests"] += 1
                try:
                    rows, currency = fare_page(token, {**question, "page": page})
                except ServiceError as exc:
                    stats["failed_queries"] += 1
                    lost[str(exc)] += 1
                    break
                stats["successful_queries"] += 1
                found += [(question["origin"], row) for row in rows if isinstance(row, dict)]
                for row in rows:
                    f = normalize_fare(row, question["origin"], currency)
                    if f is None:
                        stats["rejected"] += 1
                    else:
                        fares.setdefault((comparison_key(f), f["price"]), f)
                if len(rows) < CONFIG["page_limit"]:
                    break
            else:
                stats["truncated"] += 1
        allowed = tolerated * len(questions) if len(questions) >= SMALL_SAMPLE else 1
        if lost.total() > allowed or lost and not stats["successful_queries"]:
            reasons = "、".join(f"{reason} {count} 筆" for reason, count in lost.most_common())
            errors.append(f"{label}查詢 {len(questions)} 筆中有 {lost.total()} 筆沒有結果：{reasons}")
        return found

    cities = CONFIG.get("destinations") or [None]
    months = [{"origin": origin, "departure_at": month, **({"destination": city} if city else {})}
              for month in months_ahead() for origin in all_origins() for city in cities]
    routes = {}
    for origin, row in ask("每月", months, LOST_MONTHS):
        # The dates count even when this very ticket is too old or leaves from another airport.
        city, depart, back = row.get("destination"), str(row.get("departure_at"))[:10], str(row.get("return_at"))[:10]
        if trip_ok({"region": region_in_scope(city), "depart": depart, "return": back})[0]:
            price = row["price"] if type(row.get("price")) in (int, float) else math.inf
            routes.setdefault((origin, city), {}).setdefault((depart, back), price)
    # Every route gets a turn, cheapest dates first, in case the time runs out.
    turns = sorted((turn, price, route, dates) for route, found in routes.items()
                   for turn, (price, dates) in enumerate(sorted((p, d) for d, p in found.items())))
    ask("指定日期", [{"origin": origin, "destination": city, "departure_at": depart, "return_at": back}
                 for _, _, (origin, city), (depart, back) in turns], LOST_DATES)
    if stats["truncated"]:
        errors.append(f"{stats['truncated']} 筆查詢達分頁上限，結果可能截斷")
    return list(fares.values()), errors


def group_today(fares):
    groups = {}
    for f in fares:
        if trip_ok(f)[0]:
            groups.setdefault(comparison_key(f), []).append(f["price"])
    return groups


def update_baseline(baseline, groups, keep_days=30):
    cutoff = (TODAY - dt.timedelta(days=keep_days)).isoformat()
    result = {}
    for key in set(baseline) | set(groups):
        if len(key.split("|")) != 11 or key.split("|")[2] < TODAY_S:
            continue
        rows = [r for r in baseline.get(key, []) if cutoff <= r["d"] <= TODAY_S and (r["d"] != TODAY_S or key not in groups)]
        if key in groups:
            prices = groups[key]
            rows.append({"d": TODAY_S, "med": int(statistics.median(prices)), "min": min(prices), "n": len(prices)})
        if rows:
            result[key] = rows
    return result


def baseline_price(key, groups, baseline):
    cutoff = (TODAY - dt.timedelta(days=30)).isoformat()
    rows = {r["d"]: r["med"] for r in baseline.get(key, []) if cutoff <= r["d"] < TODAY_S}
    if len(rows) < CONFIG["ranking"]["min_history_days"]:
        return None, len(rows), "歷史不足"
    return statistics.median(rows.values()), len(rows), "相同行程歷史觀測"


def validate_state(baseline, seen, state):
    try:
        for key, rows in baseline.items():
            if not isinstance(key, str) or len(key.split("|")) != 11 or not isinstance(rows, list):
                raise ValueError()
            for row in rows:
                dt.date.fromisoformat(row["d"])
                price = row["med"]
                if type(price) not in (int, float) or not math.isfinite(price) or price <= 0:
                    raise ValueError()
        for key, record in seen.items():
            if not isinstance(key, str) or not isinstance(record, dict):
                raise ValueError()
            dt.date.fromisoformat(record["date"])
            if type(record["price"]) not in (int, float) or not math.isfinite(record["price"]) or record["price"] <= 0:
                raise ValueError()
        if state.get("last_daily"):
            dt.date.fromisoformat(state["last_daily"])
        slots=state.get('delivered_slots',[])
        if not isinstance(slots,list):
            raise ValueError()
        for slot in slots:
            if not isinstance(slot,str):
                raise ValueError()
            day, hour=slot.split('|')
            dt.date.fromisoformat(day)
            if not hour.isdigit() or not 0<=int(hour)<=23:
                raise ValueError()
    except (ValueError, TypeError, KeyError):
        raise ServiceError("歷史／已通知狀態結構不符，已保留原檔；請勿帶入作者或舊版的狀態檔") from None


def rank_deals(fares, groups, baseline, learning=None):
    best = {}
    ranking = CONFIG["ranking"]
    for f in fares:
        if not trip_ok(f)[0]:
            continue
        base, n, how = baseline_price(comparison_key(f), groups, baseline)
        if not f["airline"] or not f["flight"] or not f["airport_confirmed"]:
            base, how = None, "識別資訊不足，僅供觀察"
        saving = base - f["price"] if base else 0
        drop = saving / base if base else 0
        is_drop = bool(base and drop >= ranking["min_drop"] and saving >= ranking["min_saving"])
        tag = "🔥大降價" if is_drop and drop >= ranking["big_drop"] else ("📉降價" if is_drop else "🔎低價觀察")
        d = {**f, "base": int(base) if base else None, "drop": drop, "n": n, "how": how,
             "tag": tag, "low_sample": base is None, "is_drop": is_drop}
        route = route_of(f)
        if route not in best or (not d.get("is_new_record"), not is_drop, d["price"]) < (not best[route].get("is_new_record"), not best[route]["is_drop"], best[route]["price"]):
            best[route] = d
    return sorted(best.values(), key=lambda d: (not d.get("is_new_record"), not d["is_drop"], -d["drop"] if d["is_drop"] else 0, d["price"]))


def diversify(ranked, top_n):
    picked, counts = [], {}
    for d in ranked:
        nation = nation_of(d["dest"])
        if counts.get(nation, 0) >= CONFIG["diversity"]["max_per_country"]:
            continue
        picked.append(d)
        counts[nation] = counts.get(nation, 0) + 1
        if len(picked) == top_n:
            break
    return picked


def skyscanner_link(f):
    if f.get("link"):
        return f["link"]
    path = f"{f['origin_airport'].lower()}/{f['dest_airport'].lower()}/{f['depart'][2:].replace('-', '')}/{f['return'][2:].replace('-', '')}/"
    return "https://www.skyscanner.com.tw/transport/flights/" + path + "?adults=1&cabinclass=economy"


def decision_fields(d):
    legs = d.get("verification", {}).get("itinerary")
    times = [leg["departure_time"] for leg in legs] if legs else [d.get("departure_at"), d.get("return_at")]
    return trip_tags.public_fields(d["depart"], d["return"], *times)


def deal_lines(i, d):
    from_label = name(d["origin_airport"]) if d["airport_confirmed"] else name(d["origin"]) + "（機場待確認）"
    status = "雙向直飛" if d["transfers"] == d["return_transfers"] == 0 else f"去程轉機 {d['transfers']} 次／回程轉機 {d['return_transfers']} 次"
    destination_label = d.get('destination_label') or name(d['dest'])
    out = [f"{i}. {d['tag']}｜{from_label} → {destination_label}（{country(d['dest'])}）",
           f"單人來回 NT${d['price']:,}｜{status}",
           f"實際機場 {name(d['origin_airport'])} {d['origin_airport']} ⇄ {name(d['dest_airport'])} {d['dest_airport']}",
           f"{d['depart']} 出發 → {d['return']} 回程起飛｜含首尾 {d['days']} 天",
           trip_tags.label_line(decision_fields(d)),
           f"{d['flight']}｜經濟艙"]
    if d.get("is_new_record"):
        out.insert(1, record_line(d))
    if d["base"]:
        out.append(f"相同可辨識條件歷史中位數 NT${d['base']:,}（{d['n']} 個觀測日）；差額 {d['base'] - d['price']:+,}，低 {d['drop']:.0%}")
    else:
        out.append(f"歷史不足（{d['n']} 個觀測日），本筆為低價觀察，尚無降價證據")
    proof = d.get("verification")
    if proof:
        out += [f"賣家：{proof['seller']}｜票種：{proof['fare_name']}",
                f"去程托運：{proof['outbound_baggage']}；回程托運：{proof['return_baggage']}",
                "每位成人至少一件；重量依票規。來源將此條款標示為整趟來回適用。",
                f"Google Flights 報價／SerpAPI 查核：{proof['checked_at']}",
                "已核對去回班次、機場與此訂票選項行李；未進入賣家結帳，付款附加費與最終庫存仍須訂購前確認。",
                d['link']]
    else:
        out += ["示範候選資料，未通過托運驗證，不可推播。"]
    return out


def fresh_deal(d, seen, mode):
    # Each record is measured against the updated low, so it can only repeat by dropping again.
    if d.get("is_new_record"):
        return True
    record = seen.get(mode + "|" + comparison_key(d))
    if not record:
        return True
    cutoff = (TODAY - dt.timedelta(days=CONFIG["dedupe_days"])).isoformat()
    if record["date"] <= cutoff:
        return True
    previous = record["price"]
    saving = previous - d["price"]
    return saving >= CONFIG["ranking"]["min_saving"] and saving / previous >= CONFIG["ranking"]["min_drop"]


def demo_fares():
    result = []
    for origin, dest, airport, price in [("TPE", "TYO", "NRT", 6200), ("RMQ", "SEL", "ICN", 5400), ("RMQ", "BKK", "BKK", 5800)]:
        dep, ret = TODAY + dt.timedelta(days=30), TODAY + dt.timedelta(days=35)
        f = normalize_fare({"origin": origin, "origin_airport": origin, "destination": dest,
                            "destination_airport": airport, "departure_at": dep.isoformat(),
                            "return_at": ret.isoformat(), "transfers": 0, "return_transfers": 0,
                            "price": price, "airline": "IT", "flight_number": "DEMO"}, origin, "twd")
        if f:
            result.append(f)
    return result


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="台灣出發來回低價機票 → Discord（flight-watch 改造版）")
    parser.add_argument("--mode", choices=["auto", "daily", "alert", "preview", "manual-review", "share-site"], default=os.environ.get("MODE", "auto"))
    parser.add_argument("--alert-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="不發送、不保存狀態")
    special = parser.add_mutually_exclusive_group()
    special.add_argument("--demo", action="store_true", help="假資料；不連網、不發送")
    special.add_argument("--test-discord", action="store_true", help="只送一則連線測試")
    special.add_argument("--check-config", action="store_true", help="檢查設定，不顯示秘密")
    args = parser.parse_args(argv)
    if args.test_discord and args.dry_run:
        parser.error("--test-discord 不可與 --dry-run 合併；測試通知會實際發送")
    return args


def current_hour():
    return dt.datetime.now(TZ).hour


def record_run(info):
    info.update(run_id=os.environ.get('GITHUB_RUN_ID', ''),
                run_attempt=os.environ.get('GITHUB_RUN_ATTEMPT', ''),
                event=os.environ.get('GITHUB_EVENT_NAME', 'local'))
    save_json(LAST_RUN_FILE, info)


def run(args):
    validate_config()
    if args.check_config:
        token_ok = bool(os.environ.get("TRAVELPAYOUTS_TOKEN", "").strip())
        try:
            webhook_url()
            discord_ok = True
        except ServiceError:
            discord_ok = False
        print(json.dumps({"origins": CONFIG["origins"], "horizon_days": CONFIG["max_days_ahead"],
                          "token_configured": token_ok, "discord_configured": discord_ok,
                          "serpapi_configured": bool(os.environ.get("SERPAPI_KEY", "").strip()),
                          "verification_limits": CONFIG["verification"], "schedule":CONFIG['schedule'],
                          "priority_cities":len(CITIES)}, ensure_ascii=False, indent=2))
        return 0 if token_ok and discord_ok and os.environ.get("SERPAPI_KEY", "").strip() else 2
    if args.test_discord:
        deliver("✅ 台灣來回機票監控已連上 Discord", [], "這是連線測試，尚未驗證票價來源。")
        print("Discord 已確認收到測試通知")
        return 0
    if args.mode == "share-site":
        if args.dry_run or args.demo:
            raise ServiceError("share-site 會實際發送，不可與 --dry-run 或 --demo 合併")
        deliver_site(load_json(DATA_DIR / "manual_review.json", {}))
        print("Discord 已確認收到網站連結")
        return 0
    dry = args.dry_run or args.demo or args.mode == "preview"
    mode = "alert" if args.alert_only else args.mode
    due = scheduled_time(CONFIG['schedule']) if mode == 'auto' and not dry else None
    hour = due.hour if due else current_hour()
    slot = (due.date().isoformat() if due else TODAY_S) + '|' + str(hour)
    scheduled_for = due.isoformat(timespec='minutes') if due else None
    auto = mode == 'auto'
    if auto and os.environ.get('GITHUB_EVENT_NAME') == 'workflow_dispatch':
        mode = 'daily'
        auto = False
    if mode in {"auto", "preview"}:
        mode = "daily" if args.mode == "preview" or hour in CONFIG['schedule']['verification_hours'] else "alert"
    if auto and due is None and hour not in CONFIG['schedule']['candidate_hours']:
        print('目前不在設定的候選搜尋時段，未查詢 API')
        if not dry:
            record_run({'at':dt.datetime.now(TZ).isoformat(timespec='minutes'), 'mode':mode,
                        'status':'outside-schedule', 'scheduled_for':None, 'sent':0})
        return 0
    state = load_json(STATE_FILE, {}) if not args.demo else {}
    if mode == "daily" and slot in state.get('delivered_slots',[]) and not dry:
        print("這個時段的摘要已送達，不重複推播")
        record_run({'at':dt.datetime.now(TZ).isoformat(timespec='minutes'), 'mode':mode,
                    'status':'already-delivered', 'scheduled_for':scheduled_for, 'slot':slot, 'sent':0})
        return 0
    if not dry:
        webhook_url()
    token = os.environ.get("TRAVELPAYOUTS_TOKEN", "").strip()
    if not args.demo and not token:
        raise ServiceError("缺少 TRAVELPAYOUTS_TOKEN；請依 README 在本機 .env 設定")
    audit = {"candidate_count": 0, "attempted": 0, "verified": 0, "queries": 0}
    review_fares = []
    history = load_json(DATA_DIR/'destination_history.json',{}) if not args.demo else {}
    price_history.validate(history)
    lows, new_lows, audit_state, sections, bag_state = {}, {}, {}, {}, {}
    bag_file = DATA_DIR/'bag_history.json'
    if args.demo:
        fares, errors, baseline, seen = demo_fares(), [], {}, {}
        review_fares = list(fares)
    else:
        errors = load_catalog(dry)
        fares, fetch_errors = fetch_direct_fares(token)
        errors += fetch_errors
        source_complete = not errors
        review_fares = list(fares)
        candidate_count = len(fares)
        bag_state = load_json(bag_file, {}) or load_json(BAG_SEED_FILE, {})
        audit_state = load_json(DATA_DIR/'verification_audit.json',{})
        plans = build_search_plans(fares,CONFIG,TODAY,trip_ok,audit_state)
        group_coverage = coverage(plans)
        try:
            if mode == 'manual-review' or (mode == "alert" and hour not in CONFIG['schedule']['verification_hours']):
                fares, audit = [], {"candidate_count": candidate_count, "attempted": 0, "verified": 0, "queries": 0,
                                    "groups":group_coverage,
                                    "skip_reason": ('手動比價模式，只取得快取候選，不使用 SerpAPI 額度' if mode == 'manual-review' else
                                                    "保留免費額度，此時段只蒐集候選；10／20 點時段才做含托運驗證")}
                if not dry:
                    save_json(DATA_DIR/'candidate_coverage.json', {'at':dt.datetime.now(TZ).isoformat(),
                              'cache_candidates':candidate_count, 'groups':group_coverage,
                              'planned_routes':sum(g['planned_routes'] for g in group_coverage.values())})
            else:
                # Reserve one three-request chain for the daily digest and another
                # for the evening check, rather than spending the quota at midnight.
                limits = {**CONFIG["verification"], "run_limit": min(3, CONFIG["verification"]["run_limit"])}
                fares, audit = verify_candidates(plans, DATA_DIR, limits,
                                                 {key:route['best']['price'] for key,route in history.get('routes',{}).items()},
                                                 bag_prices.lows(bag_state))
            if audit.get("failed"):
                errors.append(f"{audit['failed']} 組即時查核失敗，詳見 verification_audit.json")
        except ServiceError as exc:
            fares, audit = [], {"candidate_count": candidate_count, "attempted": 0, "verified": 0, "queries": 0}
            errors.append(str(exc))
        fares = [f for f in fares if ready_to_send(f) and (CONFIG.get("budgets", {}).get(f["dest"], CONFIG.get("max_price")) is None
                 or f["price"] <= CONFIG.get("budgets", {}).get(f["dest"], CONFIG.get("max_price")))]
        baseline, seen = load_json(BASELINE_FILE, {}), load_json(SEEN_FILE, {})
        baseline, sections = verified_records.split(baseline)
        validate_state(baseline, seen, state)
        verified_records.validate(sections)
        lows = verified_records.seed(sections.get(verified_records.LOWS, {}), audit_state.get('watchlist', {}),
                                     price_history.airport_cities(history))
        new_lows, fares = verified_records.compare(lows, fares, CONFIG["ranking"].get("min_record_drop_twd", 100))
        cutoff = (TODAY - dt.timedelta(days=CONFIG["dedupe_days"])).isoformat()
        seen = {key: record for key, record in seen.items() if record["date"] >= cutoff}
    groups = group_today(fares)
    ranked = rank_deals(fares, groups, baseline)
    fresh = [d for d in ranked if fresh_deal(d, seen, mode)]
    if mode == "alert":
        fresh = [d for d in fresh if d["is_drop"] or d.get("is_new_record")]
    top = diversify(fresh, CONFIG["ranking"]["top_n"])
    prefix = "【示範假資料／未發送】" if args.demo else ("【預覽／未發送】" if dry else "")
    heading = prefix + f"✈ 台灣出發來回機票{ {'daily':'日報','manual-review':'手動比價清單'}.get(mode,'降價快報')} {TODAY_S}"
    at = dt.datetime.now(TZ).isoformat(timespec="minutes")
    review = manual_review.build_report(review_fares, at, name=name, airline_name=airline_name,
                                        errors=errors, run_id=os.environ.get('GITHUB_RUN_ID',''),
                                        run_attempt=os.environ.get('GITHUB_RUN_ATTEMPT',''))
    previous_review = load_json(DATA_DIR/'manual_review.json',{}) if not args.demo else {}
    history, review = with_history(history,review,previous_review)
    checked = visited_routes(load_json(DATA_DIR/'verification_audit.json',{}).get('visits',{}), TODAY_S) if not args.demo else set()
    price_history.mark_suspected(review, TODAY_S, CONFIG['ranking'].get('min_record_drop_twd',100), checked)
    def public_deal(d):
        return verified_records.public_deal(d, origin_name=name(d['origin_airport']), airline=airline_name(d['airline']),
                                            city_name=d.get('destination_label') or name(d['dest']))
    deals = [public_deal(d) for d in ranked if d.get('verification') and (d['is_drop'] or d.get('is_new_record'))]
    deals = verified_records.keep_deals(sections.get(verified_records.DEALS, []), deals, TODAY_S)
    review['verified_deals'] = deals
    def recover(entries):
        return verified_records.recover_fares(entries, price_history.airport_cities(history), name=name, airline_name=airline_name)
    passed = [public_deal(d) for d in fares if d.get('verification')]
    watched = recover(audit_state.get('watchlist', {}).items())
    bag_fares = verified_records.keep_fares(sections.get(verified_records.FARES, watched), passed, TODAY_S, audit.get('records', []))
    checks = sections.get(verified_records.CHECKS)
    if checks is None and not args.demo:
        # First run with this section: start from the checks recovered from older saved states.
        checks = verified_records.add_checks(recover(load_json(CHECKS_SEED_FILE, [])), watched)
    checks = verified_records.add_checks(checks or [], passed)
    review['verified_fares'], review['verified_checks'] = bag_fares, checks
    bag_state = bag_prices.observe(bag_state, bag_prices.rows([d for d in review_fares if trip_ok(d)[0]], at, name=name, airline_name=airline_name), at)
    review['bag_dates'] = bag_prices.published(bag_state, at)
    for section in ('verified_deals', 'verified_fares', 'verified_checks', 'bag_dates'):
        review[section] = [d for d in review[section] if not hidden(d['origin'], d['city_id'])]
    review['history_routes'] = [r for r in review['history_routes'] if not hidden(*r['key'].split('|'))]
    review = prepare(review)
    dashboard = render_dashboard(review)
    review_entries = manual_review.entries(review) if mode in {'daily','manual-review'} else []
    if not dry:
        save_json(DATA_DIR/'destination_history.json',history)
        save_json(bag_file, bag_state)
        if source_complete:
            save_snapshot(review, dashboard)
    footer = (f"查詢時間：{at}｜快取候選 {audit.get('cache_candidates',audit['candidate_count'])} 筆，查核 {audit['attempted']} 組，"
              f"通過含托運驗證 {len(fares)} 筆，選出 {len(top)} 筆。\n"
              f"本輪 SerpAPI 查詢 {audit['queries']} 次；免費額度內輪流抽查，未覆蓋所有航班／平台，非全市場最低價。")
    if audit.get('groups'):
        footer += '\n各地快取候選：' + '、'.join(f"{g['name']} {g['cache_candidates']}" for g in audit['groups'].values())
        footer += '\n已排入城市／出發機場查詢計畫；沒有快取不代表沒有航班，尚未查核不代表含行李。'
    if audit.get('records'):
        footer += '\n本輪查核：' + describe_checks(audit['records'])
    if audit.get("skip_reason"):
        footer += "\n" + audit["skip_reason"]
    if not fares:
        if errors:
            footer += "\n抓取不完整或失敗，不能判定沒有便宜票。"
        elif audit.get('attempted', 0) == 0:
            footer += "\n本輪尚未即時核對新票價，不能判定沒有便宜票。"
        else:
            footer += "\n本輪已查核，但未取得符合含托運條件的票價；不代表市場沒有機票。"
    elif not top:
        footer += "\n目前沒有新的符合通知條件項目（可能已通知或尚無明顯降價）。"
    if errors:
        footer += f"\n⚠ {len(errors)} 項資料來源問題／截斷；此次不是完整搜尋，請查看執行紀錄。"
    if scheduled_for:
        footer += '\n原排程時段：' + scheduled_for + '（依此時段執行，允許 GitHub 延遲啟動）'
    if mode in {'daily','manual-review'}:
        footer += f"\n另附手動比價：{len(review['cities'])} 城市、{review['options_count']} 組日期；快取參考價，雙向托運未確認。"
        footer += f"\n目的地歷史比較：{review['history_new_lows']} 條路線創觀測新低；另附互動表格。"
    print(heading)
    for i, d in enumerate(top, 1):
        print("\n".join(deal_lines(i, d)))
    for _, card in review_entries:
        print(card)
    print(footer)
    for error in errors:
        print("WARNING:", error)
    if dry:
        return 1 if errors else 0
    info = {"at": at, "mode": mode, "fares": len(fares), "selected": len(top), "sent": 0,
            "errors": errors, "fetch": FETCH_STATS, "verification": audit, "status": "pending",
            "scheduled_for":scheduled_for, "slot":slot, "discord_acknowledged":False,
            "review_cities":len(review['cities']), "review_options":review['options_count'],
            "review_selected":len(review_entries), "review_sent":0,
            "history_routes":len(review['history_routes']),"history_new_lows":review['history_new_lows'],
            "dashboard_sent":False}
    if mode != 'manual-review':
        baseline = update_baseline(baseline, groups)
        # A record waiting for delivery keeps its old low, so a failed alert is retried.
        waiting = {d['record_route'] for d in top if d['is_new_record']}
        lows = {key: lows[key] if key in waiting else low for key, low in new_lows.items()}
        book = {verified_records.DEALS: deals, verified_records.FARES: bag_fares,
                verified_records.CHECKS: checks}
        save_json(BASELINE_FILE, {**baseline, **book, verified_records.LOWS: lows})
    record_run(info)
    problem = "partial-data" if errors else None
    notify_problem = problem and (state.get("problem") != problem or state.get("problem_date") != TODAY_S)
    recovery = mode != 'manual-review' and not problem and bool(state.get("problem"))
    if not (mode in {"daily", "manual-review"} or top or notify_problem or recovery):
        info["status"] = "partial" if errors else "no-new-alerts"
        record_run(info)
        return 1 if errors else 0
    if recovery:
        footer += "\n✅ 資料來源已恢復。"
    # Validate freshness again immediately before external delivery.
    if any(not ready_to_send(d) for d in top):
        raise ServiceError("查核證據過期或不完整，已停止本輪票價推播")
    entries = [(mode + "|" + comparison_key(d), "\n".join(deal_lines(i, d))) for i, d in enumerate(top, 1)] + review_entries
    selected = {mode + "|" + comparison_key(d): d for d in top}

    def confirmed(keys):
        verified_keys = [key for key in keys if key in selected]
        for key in verified_keys:
            seen[key] = {"date": TODAY_S, "price": selected[key]["price"]}
            if selected[key]['is_new_record']:
                lows[selected[key]['record_route']] = new_lows[selected[key]['record_route']]
        if any(selected[key]['is_new_record'] for key in verified_keys):
            save_json(BASELINE_FILE, {**baseline, **book, verified_records.LOWS: lows})
        if verified_keys:
            save_json(SEEN_FILE, seen)
        info["sent"] += len(verified_keys)
        info['review_sent'] += sum(key.startswith('manual-review|') for key in keys)
        info['discord_acknowledged'] = True
        record_run(info)

    try:
        deliver(heading, entries, footer, on_sent=confirmed)
        if mode in {'daily','manual-review'}:
            info['dashboard_receipt'] = deliver_dashboard(dashboard)
            info['dashboard_sent'] = True
            record_run(info)
    except ServiceError:
        info["status"] = "delivery-failed"
        record_run(info)
        raise
    if mode == "daily":
        state["last_daily"] = TODAY_S
        slot_cutoff = (TODAY - dt.timedelta(days=2)).isoformat()
        state['delivered_slots'] = [s for s in state.get('delivered_slots',[]) if s.split('|')[0] >= slot_cutoff] + [slot]
    if mode != 'manual-review':
        state["problem"], state["problem_date"] = problem, TODAY_S
        save_json(STATE_FILE, state)
    info["status"] = "partial" if errors else "sent"
    record_run(info)
    print("Discord 已確認收到本次通知")
    return 1 if errors else 0


def save_snapshot(review, dashboard):
    """What the website publishes. Each run replaces all of it, unlike the histories."""
    save_json(DATA_DIR/'manual_review.json', review)
    (DATA_DIR/'manual_review.md').write_text(manual_review.markdown(review), encoding='utf-8')
    (DATA_DIR/'flight-prices.html').write_text(dashboard, encoding='utf-8')


def main(argv=None):
    args = parse_args(argv)
    try:
        if args.check_config or args.demo or args.test_discord:
            return run(args)
        with run_lock(ROOT / ".run.lock"):
            return run(args)
    except (ServiceError, OSError) as exc:
        print(f"ERROR: {exc}" if isinstance(exc, ServiceError) else "ERROR: 本機檔案讀寫失敗；請檢查權限與磁碟空間", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
