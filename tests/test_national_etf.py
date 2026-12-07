# -*- coding: utf-8 -*-
"""国家队重点 ETF 信号：口径与盘前处理（不联网）。"""
import datetime
import json
import os
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from etfquant.datasource.fetch import national_etf  # noqa: E402


def _cfg(tmp_path):
    doc = dict(baseline_date='20261104', funds=[
        dict(code='510300', tcode='sh510300', name='沪深300ETF', index='沪深300',
             group='core', huijin_yi=700.0, avg20_seed=100.0),
        dict(code='510050', tcode='sh510050', name='上证50ETF', index='上证50',
             group='core', huijin_yi=400.0, avg20_seed=50.0),
    ])
    p = tmp_path / 'national_etf.yaml'
    p.write_text(yaml.safe_dump(doc, allow_unicode=True), encoding='utf-8')
    return str(p)


def _patch(tmp_path, monkeypatch, now):
    monkeypatch.setattr(national_etf, 'CFG', _cfg(tmp_path))
    monkeypatch.setattr(national_etf, 'OUT', str(tmp_path / 'national_etf.json'))
    monkeypatch.setattr(national_etf, 'HIST', str(tmp_path / 'hist.json'))
    monkeypatch.setattr(national_etf, '_now_bj', lambda: now)
    monkeypatch.setattr(national_etf, '_wj_seed_hist', lambda: {})


def test_signal_strength_and_totals(tmp_path, monkeypatch):
    now = datetime.datetime(2026, 11, 27, 10, 30,
                            tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
    _patch(tmp_path, monkeypatch, now)
    monkeypatch.setattr(national_etf, 'fetch_quotes', lambda funds: {
        '510300': dict(price=4.0, pct=1.0, amount_yi=200.0, outer=60.0, inner=40.0,
                       shares_yi=500.0, ts='20261127103000', quote_date='2026-11-27'),
        '510050': dict(price=3.0, pct=0.5, amount_yi=25.0, outer=10.0, inner=15.0,
                       shares_yi=100.0, ts='20261127103000', quote_date='2026-11-27'),
    })
    assert national_etf.main() == 0
    d = json.load(open(str(tmp_path / 'national_etf.json'), encoding='utf-8'))
    row = [x for x in d['funds'] if x['code'] == '510300'][0]
    # done=0.25；ratio=200/(100*0.25)=8；net=(60-40)/100*200=40
    assert row['ratio'] == 8.0
    assert row['net_yi'] == 40.0
    assert row['signal'] == '强信号'
    assert d['totals']['amount_yi'] == 225.0
    assert d['totals']['surge'] == 2
    assert d['phase'] == '盘中'


def test_preopen_uses_prev_session(tmp_path, monkeypatch):
    now = datetime.datetime(2026, 11, 30, 8, 50,
                            tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
    _patch(tmp_path, monkeypatch, now)
    monkeypatch.setattr(national_etf, 'fetch_quotes', lambda funds: {
        '510300': dict(price=4.162, pct=0.0, amount_yi=0.0, outer=0.0, inner=0.0,
                       shares_yi=500.0, ts='20261130090000', quote_date='2026-11-30'),
        '510050': dict(price=2.962, pct=0.0, amount_yi=0.0, outer=0.0, inner=0.0,
                       shares_yi=100.0, ts='20261130090000', quote_date='2026-11-30'),
    })
    monkeypatch.setattr(national_etf, '_prev_session_info',
                        lambda tcode: dict(date='2026-11-27', close=4.162, pct=5.13,
                                           amount_yi=126.0))
    assert national_etf.main() == 0
    d = json.load(open(str(tmp_path / 'national_etf.json'), encoding='utf-8'))
    row = d['funds'][0]
    assert row['pct'] == 5.13
    assert row['amount_basis'] == 'prev_session:2026-11-27'
    assert d['totals']['ratio'] is None      # 盘前不计算放量倍数
    assert d['phase'] == '盘前'


def test_early_session_verdict_explains_why(tmp_path, monkeypatch):
    """开盘不足 5% 不计算放量倍数，结论必须写明原因，不能只写「没看出」。"""
    now = datetime.datetime(2026, 11, 27, 9, 30,
                            tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
    _patch(tmp_path, monkeypatch, now)
    monkeypatch.setattr(national_etf, 'fetch_quotes', lambda funds: {
        '510300': dict(price=4.0, pct=0.3, amount_yi=5.0, outer=3.0, inner=2.0,
                       shares_yi=500.0, ts='20261127093000', quote_date='2026-11-27'),
        '510050': dict(price=3.0, pct=0.1, amount_yi=1.0, outer=0.6, inner=0.4,
                       shares_yi=100.0, ts='20261127093000', quote_date='2026-11-27'),
    })
    assert national_etf.main() == 0
    d = json.load(open(str(tmp_path / 'national_etf.json'), encoding='utf-8'))
    assert d['totals']['ratio'] is None
    assert d['totals']['verdict'] == '未到判定时点'
    assert '不足 5%' in d['totals']['verdict_reason']


def test_signal_thresholds():
    assert national_etf._done_ratio(
        datetime.datetime(2026, 11, 27, 10, 30)) == 0.25
    assert national_etf._done_ratio(
        datetime.datetime(2026, 11, 27, 15, 30)) == 1.0
