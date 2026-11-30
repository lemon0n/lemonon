# -*- coding: utf-8 -*-
"""大盘动态/资金流向：纯函数与注入。"""
import datetime
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from etfquant import webgen  # noqa: E402
from etfquant.datasource.fetch import market_pulse  # noqa: E402


def test_pulse_progress_and_phase():
    t = lambda h, m: datetime.datetime(2026, 11, 30, h, m)
    assert market_pulse._phase(t(12, 30)) == '午间休市'
    assert market_pulse._phase(t(10, 0)) == '盘中'
    assert market_pulse._done(t(10, 30)) == 0.25
    assert market_pulse._done(t(11, 30)) == 0.5
    assert market_pulse._done(t(15, 30)) == 1.0


def test_pulse_minute_parse(monkeypatch):
    class R:
        status_code = 200
        def json(self):
            return {'data': {'sh000001': {'data': {'data': [
                '0930 3600.00 100 1000000.00',
                '0935 3610.00 200 250000000.00',
            ]}}}}
    import requests
    monkeypatch.setattr(requests, 'get', lambda *a, **k: R())
    rows = market_pulse.fetch_minute('sh000001')
    assert rows[0][0] == '09:30'
    assert rows[-1][2] == 2.5


def test_webgen_injects_pulse_and_fundflow(tmp_path, monkeypatch):
    from etfquant import config
    monkeypatch.setattr(config, 'ROOT', str(tmp_path))
    live = tmp_path / 'data' / 'live'
    live.mkdir(parents=True)
    (live / 'market_pulse.json').write_text(json.dumps(
        dict(indices=[dict(code='000001', name='上证指数', minute=[])]),
        ensure_ascii=False), encoding='utf-8')
    (live / 'fundflow.json').write_text(json.dumps(
        dict(indices={'上证指数': {}}, sectors={'inflow': [{'name': '电子'}],
                                               'outflow': []}),
        ensure_ascii=False), encoding='utf-8')
    assert webgen._market_pulse()['indices']
    assert webgen._fundflow()['sectors']['inflow']
