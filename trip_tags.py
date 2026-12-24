"""Decision labels: leave days, Taiwan holidays, and departure-time bands."""
import datetime as dt
from pathlib import Path
import re

from runtime import load_json

HOLIDAYS = load_json(Path(__file__).with_name('holidays.json'), {})


def trip_summary(depart, back, data=None):
    data = HOLIDAYS if data is None else data
    first, last = dt.date.fromisoformat(depart), dt.date.fromisoformat(back)
    days = [first+dt.timedelta(days=n) for n in range((last-first).days+1)]
    spans = [(h['name'], dt.date.fromisoformat(h['start']), dt.date.fromisoformat(h['end'])) for h in data.get('taiwan', [])]
    # Only a holiday's start year counts: a New Year break may spill into an unpublished year.
    available = {d.year for d in days} <= {start.year for _, start, _ in spans}
    if not available:
        spans = []
    makeup = set(data.get('makeup_workdays', []))
    def is_off(day):
        if day.isoformat() in makeup:
            return False
        return day.weekday() >= 5 or any(start <= day <= end for _, start, end in spans)
    leave = sum(not is_off(d) for d in days)
    names = list(dict.fromkeys(name for name, start, end in spans if start <= last and end >= first))
    tags = []
    if names:
        tags.append('連假可飛')
    if leave <= 2 and len(days) >= 4:
        tags.append('請假≤2天')
    if leave == 0 and len(days) <= 4:
        tags.append('週末快閃')
    return {'total_days': len(days), 'leave_days': leave, 'holiday_days': len(days)-leave, 'holiday_names': names,
            'holiday_data_available': available, 'trip_tags': tags}


def clock(value):
    """Local departure clock as supplied by the source; None when it is not explicit."""
    match = re.match(r'\d{4}-\d{2}-\d{2}[T ]([01]\d|2[0-3]):([0-5]\d)', value) if isinstance(value, str) else None
    return int(match[1])*60+int(match[2]) if match else None


def time_band_tags(outbound, inbound):
    out, back = clock(outbound), clock(inbound)
    tags = []
    if out is not None and back is not None and 6*60 <= out < 12*60 and 16*60 <= back < 23*60:
        tags.append('早去晚回')
    if any(t is not None and (t >= 23*60 or t < 6*60) for t in (out, back)):
        tags.append('紅眼班機')
    return tags


def public_fields(depart, back, outbound=None, inbound=None):
    """Flat values only, so they can pass the public site's non-nested allowlist."""
    trip = trip_summary(depart, back)
    return {'leave_days': trip['leave_days'], 'holiday_data_available': trip['holiday_data_available'],
            'holiday_text': '、'.join(trip['holiday_names']), 'trip_tags_text': '、'.join(trip['trip_tags']),
            'time_band_text': '、'.join(time_band_tags(outbound, inbound))}


def annotate(report):
    """Label every quote of a cached-price report in place."""
    times = {(q['origin'], q['city_id']): q for q in report['route_quotes']}
    for item in [o for c in report['cities'] for o in c['options']] + report['route_quotes']:
        item.update(public_fields(item['depart'], item['return'], item.get('departure_time'), item.get('return_time')))
    for row in report['route_comparisons']:
        source = times.get((row['origin'], row['city_id']), {})
        row['current'].update(public_fields(row['current']['depart'], row['current']['return'],
                                            source.get('departure_time'), source.get('return_time')))
    for route in report['history_routes']:
        route['best'].update(public_fields(route['best']['depart'], route['best']['return']))
    return report


def label_line(item):
    tags = '、'.join(filter(None, [item['trip_tags_text'], item['time_band_text']]))
    note = f"（{item['holiday_text']}）" if item['holiday_text'] else ('' if item['holiday_data_available'] else '（未含國定假日資料）')
    return f"請假 {item['leave_days']} 天{note}" + (f"｜{tags}" if tags else '')
