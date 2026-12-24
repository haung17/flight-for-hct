"""Price-bearing cached candidates for human comparison, never verified offers."""
import datetime as dt
import math
import re
import urllib.parse

from destination_search import BY_CODE
from price_history import table_markdown
from trip_tags import label_line


NOTICE = '快取參考價｜雙向托運未確認｜非保證可訂總價，請開啟連結核對含行李結帳價。'


def safe_text(value, limit=100):
    return re.sub(r'[\r\n\[\]<>*_`]', ' ', str(value or '')).strip()[:limit]


def source_time(value, date):
    """Keep the source's clock as supplied; do not invent a time zone or time."""
    if not isinstance(value, str) or not re.match(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}', value):
        return date + '（起飛時刻未提供）'
    try:
        parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return date + '（起飛時刻未提供）'
    if parsed.date().isoformat() != date:
        return date + '（起飛時刻未確認）'
    zone = parsed.strftime(' UTC%z') if parsed.tzinfo else '（時區未提供）'
    return parsed.strftime('%Y-%m-%d %H:%M') + zone


def search_links(fare):
    origin, destination = fare['origin_airport'], fare['dest_airport']
    dep, ret = fare['depart'], fare['return']
    query = f'{origin} to {destination} round trip {dep} return {ret} 1 adult economy nonstop TWD'
    google = 'https://www.google.com/travel/flights?' + urllib.parse.urlencode({'q':query, 'hl':'zh-TW', 'curr':'TWD'})
    path = f"{origin.lower()}/{destination.lower()}/{dep[2:].replace('-', '')}/{ret[2:].replace('-', '')}/"
    sky = 'https://www.skyscanner.com.tw/transport/flights/' + path + '?adults=1&cabinclass=economy&preferdirects=true'
    return {'google':google, 'skyscanner':sky}


def build_report(fares, at, *, name, airline_name, errors=(), run_id='', run_attempt=''):
    groups = {}
    routes = {}
    def option(fare):
        return {
            'origin':fare['origin_airport'], 'destination':fare['dest_airport'],
            'origin_name':safe_text(name(fare['origin_airport'])),
            'depart':fare['depart'], 'return':fare['return'], 'price':fare['price'],
            'departure_time':source_time(fare.get('departure_at'),fare['depart']),
            'return_time':source_time(fare.get('return_at'),fare['return']),
            'airline':safe_text(airline_name(fare.get('airline',''))),
            'outbound_flight':safe_text(' '.join(filter(None,[fare.get('airline',''),fare.get('flight','')]))),
            'airport_confirmed':bool(fare.get('airport_confirmed')),
            'source_observed_at':safe_text(fare.get('found_at') or fare.get('source_search_date') or '來源未提供'),
            'links':search_links(fare), 'baggage_status':'unconfirmed', 'source':'Travelpayouts / Aviasales cache',
        }
    for fare in fares:
        price = fare.get('price')
        if (fare.get('candidate_kind', 'cache') != 'cache' or type(price) not in (int, float)
                or not math.isfinite(price) or price <= 0):
            continue
        city = BY_CODE.get(fare['dest_airport']) or BY_CODE.get(fare['dest'])
        city_id = city['id'] if city else fare['dest']
        label = city['name'] if city else name(fare['dest'])
        group = groups.setdefault(city_id, {'id':city_id, 'name':safe_text(label), 'by_dates':{}})
        dates = (fare['depart'], fare['return'])
        current = group['by_dates'].get(dates)
        order = lambda f: (f['price'], f['origin_airport'], f['dest_airport'], f.get('flight',''))
        if current is None or order(fare) < order(current):
            group['by_dates'][dates] = fare
        route_key = fare['origin_airport']+'|'+city_id
        if route_key not in routes or order(fare) < order(routes[route_key][2]):
            routes[route_key] = (city_id,safe_text(label),fare)
    cities = []
    for group in groups.values():
        choices = sorted(group['by_dates'].values(), key=lambda f:(f['price'],f['depart'],f['return'],f['origin_airport']))[:3]
        options = [option(fare) for fare in choices]
        cities.append({'id':group['id'], 'name':group['name'], 'date_pairs_found':len(group['by_dates']), 'options':options})
    cities.sort(key=lambda c:(c['options'][0]['price'],c['id']))
    return {'at':at, 'run_id':run_id, 'run_attempt':run_attempt, 'notice':NOTICE,
            'source_candidates':len(fares), 'source_errors':list(errors), 'cities':cities,
            'route_quotes':[{'city_id':city,'city_name':label,**option(fare)} for city,label,fare in routes.values()],
            'options_count':sum(len(c['options']) for c in cities)}


def city_card(city):
    options = city['options']
    count = f"3 組最低參考價日期" if len(options)==3 else f"僅找到 {len(options)} 組不同日期，未湊滿 3 組"
    lines = [f"**手動比價｜{city['name']} {city['id']}｜{count}**", NOTICE]
    for i, item in enumerate(options,1):
        airport_note = '' if item['airport_confirmed'] else '（來源機場待確認，可能為城市代碼）'
        lines += ['', f"**{i}. 單人經濟艙來回參考 NT${item['price']:,}**",
                  f"{item['origin_name']} {item['origin']} ⇄ {item['destination']}{airport_note}",
                  f"去程起飛：{item['departure_time']}；回程起飛：{item['return_time']}",
                  f"來源航空：{item['airline']}｜去程班號：{item['outbound_flight'] or '未提供'}｜回程班號未提供",
                  *([label_line(item)] if 'leave_days' in item else []),
                  *(['⚡ 疑似破紀錄（待確認托運）'] if item.get('suspected_record_low') else []),
                  f"來源標示雙向直飛；快取觀測時間：{item['source_observed_at']}",
                  f"[Google Flights 查詢]({item['links']['google']}) · [Skyscanner 查詢]({item['links']['skyscanner']})"]
    return '\n'.join(lines)


def entries(report):
    result = []
    for city in report['cities']:
        text = city_card(city)
        comparisons = [r for r in report.get('route_comparisons',[]) if r['city_id']==city['id']]
        for row in comparisons:
            prior = row['previous_low']
            note = (f"先前最低 NT${prior['price']:,}，差額 {row['delta']:+,}" if prior else '開始累積歷史')
            text += f"\n歷史比較 {row['origin']}：{row['label']}；{note}（跨日期參考價）"
        result.append(('manual-review|'+city['id'],text))
    return result


def markdown(report):
    lines = ['# 本輪機票手動比價清單', '', f"擷取時間：{report['at']}",
             f"有效快取候選 {report['source_candidates']} 筆；{len(report['cities'])} 個城市；{report['options_count']} 組日期。",
             NOTICE, '每城市按本輪找到的參考價排序，最多三組不同去回日期；不是全市場最低價。連結是查詢入口，不保證重現快取票價或班次。']
    if report['source_errors']:
        lines += [f"本輪 {len(report['source_errors'])} 項來源問題，結果不完整。"]
    if not report['cities']:
        lines += ['本輪沒有取得符合日期與航線條件的快取候選，無法列出三組；不代表沒有機票。']
    if report.get('route_comparisons'):
        lines += ['',table_markdown(report)]
    for city in report['cities']:
        lines += ['', city_card(city)]
    return '\n\n'.join(lines)+'\n'
