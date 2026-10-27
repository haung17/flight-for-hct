"""Portable interactive report with embedded public fare observations only."""
import json
from pathlib import Path


def render(report):
    payload = json.dumps(report,ensure_ascii=False,allow_nan=False)
    for value, escaped in [('&','\\u0026'),('<','\\u003c'),('>','\\u003e'),('\u2028','\\u2028'),('\u2029','\\u2029')]:
        payload = payload.replace(value,escaped)
    template = Path(__file__).with_name('dashboard_template.html').read_text(encoding='utf-8')
    return template.replace('<!--REPORT_DATA-->',payload)
