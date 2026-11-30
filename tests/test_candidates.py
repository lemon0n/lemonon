# -*- coding: utf-8 -*-
"""候选池：统计口径、Sina 解析与 webgen 注入。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from etfquant import webgen  # noqa: E402
from etfquant.datasource.fetch import candidates  # noqa: E402


def _rows(n=60, step=0.01):
    return [dict(date='2026-01-%02d' % (i % 28 + 1), close=1.0 + i * step,
                 open=1.0, high=1.0, low=1.0, volume=1e6) for i in range(n)]


def test_stats_insufficient_when_short():
    st = candidates._stats(_rows(20))
    assert st['insufficient'] is True


def test_stats_computes_returns_and_volume():
    st = candidates._stats(_rows(60))
    assert st['insufficient'] is False
    assert st['pct5'] > 0 and st['pct20'] > 0
    assert 0 <= st['up5'] <= 100 and 0 <= st['up20'] <= 100
    assert st['avg_amount_yi'] > 0


def test_sina_rows_parse(monkeypatch):
    class R:
        def json(self):
            return [dict(day='2026-11-%02d' % (i + 1), open='1.0', close='1.1',
                         high='1.2', low='0.9', volume='1000') for i in range(5)]
    import requests
    monkeypatch.setattr(requests, 'get', lambda *a, **k: R())
    rows = candidates._sina_rows('sh512480', 5)
    assert rows and rows[0]['close'] == 1.1


def test_webgen_injects_candidates(tmp_path, monkeypatch):
    from etfquant import config
    monkeypatch.setattr(config, 'ROOT', str(tmp_path))
    live = tmp_path / 'data' / 'live'
    live.mkdir(parents=True)
    (live / 'candidates.json').write_text(json.dumps(
        dict(funds=[dict(code='512480', name='半导体ETF')]), ensure_ascii=False),
        encoding='utf-8')
    d = webgen._candidates()
    assert d and d['funds'][0]['code'] == '512480'
