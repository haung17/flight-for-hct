"""Export only public fare fields into a dedicated, otherwise empty directory."""
import argparse
import datetime as dt
import json
import math
from pathlib import Path
from urllib.parse import urlsplit

from price_dashboard import render


QUOTE_FIELDS = ('origin origin_name city_id city_name destination depart return price '
                'departure_time return_time airline outbound_flight airport_confirmed '
                'source_observed_at baggage_status source at').split()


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


def quote(value):
    result = pick(value, QUOTE_FIELDS)
    if not isinstance(result.get('price'), (int, float)) or isinstance(result['price'], bool) or result['price'] <= 0:
        raise ValueError('Invalid public fare price')
    for field in ('depart', 'return'):
        dt.date.fromisoformat(result[field])
    result['links'] = {}
    for name, url in value.get('links', {}).items():
        parsed = urlsplit(url)
        allowed = ((name == 'google' and parsed.hostname == 'www.google.com' and parsed.path == '/travel/flights')
                   or (name == 'skyscanner' and parsed.hostname == 'www.skyscanner.com.tw' and parsed.path.startswith('/transport/flights/')))
        if allowed and parsed.scheme == 'https' and not parsed.username and not parsed.password:
            result['links'][name] = url
    return result


def public_report(report):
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
    html = html.replace('</head>', '<meta name="description" content="台灣出發的來回機票參考價：搜尋目的地、比較旅行日期與歷史最低紀錄。免費瀏覽，價格與托運須向訂票平台確認。">\n</head>')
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
