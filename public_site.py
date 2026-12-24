"""Export only public fare fields into a dedicated, otherwise empty directory."""
import argparse
import datetime as dt
from email.utils import format_datetime
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

from price_dashboard import prepare, render
from trip_tags import label_line
from verification import google_link
from runtime import SITE
import bag_prices

FEED_TITLE = '台灣出發機票：已驗證降價與破紀錄'


QUOTE_FIELDS = ('origin origin_name city_id city_name destination depart return price '
                'departure_time return_time airline outbound_flight airport_confirmed '
                'source_observed_at baggage_status source at '
                'leave_days holiday_data_available holiday_text trip_tags_text time_band_text group_id '
                'price_tier hist_min_90d hist_max_90d hist_percentile trend_points '
                'is_new_record suspected_record_low').split()
# Baggage-verified offers stay a separate list and never mix with cached quotes.
DEAL_FIELDS = ('origin origin_name city_id city_name destination depart return price airline flight '
               'departure_time return_time seller baggage checked_at is_new_record previous_record record_saving base '
               'leave_days holiday_data_available holiday_text trip_tags_text time_band_text group_id').split()


def pick(value, fields):
    result = {}
    for key in fields:
        if key in value:
            item = value[key]
            if not isinstance(item, (str, int, float, bool, type(None))):
                raise ValueError('Unexpected nested public field')
            if isinstance(item, float) and not math.isfinite(item):
                raise ValueError('Nonfinite public value')
            result[key] = item
    return result


def safe_links(value):
    links = {}
    for name, url in value.get('links', {}).items():
        parsed = urlsplit(url)
        allowed = ((name == 'google' and parsed.hostname == 'www.google.com' and parsed.path == '/travel/flights')
                   or (name == 'skyscanner' and parsed.hostname == 'www.skyscanner.com.tw' and parsed.path.startswith('/transport/flights/')))
        if allowed and parsed.scheme == 'https' and not parsed.username and not parsed.password:
            links[name] = url
    return links


def quote(value):
    result = pick(value, QUOTE_FIELDS)
    if not isinstance(result.get('price'), (int, float)) or isinstance(result['price'], bool) or result['price'] <= 0:
        raise ValueError('Invalid public fare price')
    for field in ('depart', 'return'):
        dt.date.fromisoformat(result[field])
    result['links'] = safe_links(value)
    return result


CHECK_FIELDS = [f for f in DEAL_FIELDS if f not in {'flight', 'departure_time', 'return_time', 'seller', 'baggage', 'is_new_record',
                                                    'previous_record', 'record_saving', 'base'}]

BAG_FIELDS = [*CHECK_FIELDS, *('flight departure_time return_time bag_text rule_source observed_at '
                               'hist_min_90d hist_max_90d hist_percentile price_tier hist_low_price hist_low_day hist_status').split()]


def verified_quote(value, fields=DEAL_FIELDS):
    result = pick(value, fields)
    if type(result.get('price')) not in (int, float) or result['price'] <= 0:
        raise ValueError('Invalid verified fare price')
    for field in ('depart', 'return'):
        dt.date.fromisoformat(result[field])
    if dt.datetime.fromisoformat(result['checked_at']).utcoffset() is None:
        raise ValueError('Verification timestamp needs a timezone')
    return result


def feed(public):
    """RSS 2.0 of verified drops and records, built only from the public report."""
    def add(parent, tag, text, **attributes):
        # XML 1.0 forbids most control characters even when escaped.
        ET.SubElement(parent, tag, attributes).text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]', '', text)
    root = ET.Element('rss', version='2.0')
    channel = ET.SubElement(root, 'channel')
    add(channel, 'title', FEED_TITLE)
    add(channel, 'link', SITE)
    add(channel, 'description', '通過雙向托運查核的來回票；價格與座位以訂票平台為準。')
    add(channel, 'language', 'zh-TW')
    add(channel, 'lastBuildDate', format_datetime(dt.datetime.fromisoformat(public['at'])))
    for deal in public['verified_deals']:
        item = ET.SubElement(channel, 'item')
        kind = '🏆 破紀錄新低' if deal['is_new_record'] else '📉 降價'
        route = f"{deal['origin_name']} → {deal['city_name']}"
        lines = [f"{route}（{deal['origin']} → {deal['destination']}）", f"{deal['depart']} 出發，{deal['return']} 回程",
                 f"含托運總價 NT${deal['price']:,}（單人來回，{deal['airline']} {deal['flight']}，{deal['seller']}）", label_line(deal)]
        if deal['is_new_record']:
            lines.append(f"原最低紀錄 NT${deal['previous_record']:,}，再省 NT${deal['record_saving']:,}")
        elif deal['base']:
            lines.append(f"歷史中位數 NT${deal['base']:,}")
        add(item, 'title', f"{kind}｜{route} NT${deal['price']:,}")
        add(item, 'link', deal['link'] or SITE)
        add(item, 'description', '；'.join(lines))
        identity = '|'.join(str(deal[k]) for k in ('origin', 'city_id', 'destination', 'depart', 'return', 'flight', 'price', 'checked_at'))
        add(item, 'guid', hashlib.sha256(identity.encode()).hexdigest()[:32], isPermaLink='false')
        add(item, 'pubDate', format_datetime(dt.datetime.fromisoformat(deal['checked_at'])))
    ET.indent(root)
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)


def public_report(report):
    report = prepare(report)
    # Rebuild each level: future internal fields never become public by default.
    timestamp = dt.datetime.fromisoformat(report['at'])
    if timestamp.utcoffset() is None:
        raise ValueError('Observation timestamp needs a timezone')
    result = pick(report, ['at', 'source_candidates', 'options_count', 'history_new_lows'])
    result['incomplete'] = bool(report.get('source_errors'))
    result['cities'] = [dict(pick(c, ['id', 'name', 'date_pairs_found']),
                             options=[quote(q) for q in c['options']]) for c in report['cities']]
    result['route_quotes'] = [quote(q) for q in report['route_quotes']]
    result['route_comparisons'] = [dict(pick(c, ['key', 'origin', 'city_id', 'city_name', 'delta', 'status', 'label']),
                                        current=quote(c['current']),
                                        previous_low=quote(c['previous_low']) if c['previous_low'] else None)
                                   for c in report['route_comparisons']]
    result['verified_deals'] = [{**verified_quote(d), 'link': google_link(d.get('link'))} for d in report['verified_deals']]
    result['verified_fares'] = [{**verified_quote(d), 'links': safe_links(d)} for d in report['verified_fares']]
    result['verified_checks'] = [verified_quote(d, CHECK_FIELDS) for d in report['verified_checks']]
    result['bag_dates'] = []
    for row in report['bag_dates']:
        row = verified_quote({**row, 'checked_at': row['observed_at']}, BAG_FIELDS)
        if row.get('rule_source') not in bag_prices.SOURCES:
            row['rule_source'] = None
        # Seen in the cache, never checked: checked_at was only needed to validate the time above.
        del row['checked_at']
        result['bag_dates'].append(row)
    result['groups'] = [pick(g, ['id', 'name']) for g in report['groups']]
    result['history_routes'] = []
    for route in report['history_routes']:
        daily = {}
        for day, observation in route['daily'].items():
            dt.date.fromisoformat(day)
            daily[day] = pick(quote(observation), ['price', 'depart', 'return'])
        result['history_routes'].append(dict(pick(route, ['key', 'first_at', 'last_at', 'present']),
                                             best=quote(route['best']), daily=daily))
    if not result['cities'] or not result['route_comparisons']:
        raise ValueError('Refusing to replace the website with an empty report')
    return result


def build(report, output):
    public = public_report(report)
    html = render(public).replace('此檔為當次快照；每輪推播會附上新版',
        '每日排程更新；重新整理頁面可讀取已發布的最新資料')
    html = html.replace('</head>', '<meta name="description" content="台灣出發的來回機票參考價：搜尋目的地、比較旅行日期與歷史最低紀錄。免費瀏覽，價格與托運須向訂票平台確認。">\n'
                        f'<link rel="alternate" type="application/rss+xml" title="{FEED_TITLE}" href="deals.xml">\n</head>')
    html = html.replace('</header>', '</header><p id="freshness" class="notice" hidden></p>')
    html = html.replace('render();\n</script>', '''const age=Date.now()-Date.parse(report.at);
if(age>36*3600*1000){$('freshness').hidden=false;$('freshness').textContent='資料已超過 36 小時未更新，請先查看上方時間；票價與座位以訂票平台為準。'}
render();
</script>''')
    html = html.replace('未列出的目的地表示', '此站免費分享定期蒐集的參考資料，搜尋與篩選不會發出即時查價請求。金額為新台幣、每位成人來回經濟艙參考價；購買前請再次確認日期、總價及去回程托運行李。未列出的目的地表示')
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise ValueError('Use a new empty output directory; never upload an existing data folder')
    output.mkdir(parents=True, exist_ok=True)
    (output / 'index.html').write_text(html, encoding='utf-8')
    (output / 'deals.xml').write_bytes(feed(public))
    (output / '_headers').write_text('/*\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: no-referrer\n  X-Frame-Options: DENY\n  Cache-Control: public, max-age=0, must-revalidate\n', encoding='utf-8')
    return public


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--report', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    source = json.loads(Path(args.report).read_text(encoding='utf-8-sig'))
    published = build(source, args.output)
    print(f"Public site built: {len(published['cities'])} cities; observed {published['at']}")
