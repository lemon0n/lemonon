# -*- coding: utf-8 -*-
"""计划历史：追加/去重/最近列表（不写真实 data 目录）。"""
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from etfquant.llm import plan_history  # noqa: E402


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _final(run_suffix='a'):
    trades = [
        _Obj(symbol='588170', name='科创芯片', action='REDUCE',
             current_weight=0.3504, target_weight=0.1201),
        _Obj(symbol='512000', name='券商ETF', action='HOLD',
             current_weight=0.1466, target_weight=0.1466),
    ]
    orders = [_Obj(symbol='588170', side='sell', status='draft',
                   target_weight=0.1201, note='限价')]
    return _Obj(status='APPROVED', as_of='2026-11-27T11:00:00',
                orders=orders,
                model_proposal=_Obj(cash_target_weight=0.5861, trades=trades))


def test_append_and_dedup(tmp_path, monkeypatch):
    monkeypatch.setattr(plan_history, 'PATH', str(tmp_path / 'plan_history.jsonl'))
    ctx = dict(meta=dict(data_date='2026-11-26', run_date='2026-11-27'))
    r1 = plan_history.append(_final(), ctx, run_id='run1', trade_date='2026-11-26')
    assert r1['targets'][0]['code'] == '588170'
    assert r1['cash_target_weight'] == 0.5861
    plan_history.append(_final(), ctx, run_id='run1', trade_date='2026-11-26')
    lines = open(plan_history.PATH, encoding='utf-8').read().strip().splitlines()
    assert len(lines) == 1                     # 同一 run_id 覆盖
    plan_history.append(_final(), ctx, run_id='run2', trade_date='2026-11-26')
    recs = plan_history.recent(5)
    assert [r['run_id'] for r in recs] == ['run2', 'run1']


def test_non_publishable_not_written(tmp_path, monkeypatch):
    monkeypatch.setattr(plan_history, 'PATH', str(tmp_path / 'plan_history.jsonl'))
    ctx = dict(meta=dict(data_date='2026-11-26', run_date='2026-11-27'))
    out = plan_history.append(_final(), ctx, run_id='mock', trade_date='2026-11-26',
                              publishable=False)
    assert out is None
    assert plan_history.recent(5) == []

def test_guard_skips_non_data_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(plan_history, 'PATH', str(tmp_path / 'plan_history.jsonl'))
    ctx = dict(meta=dict(data_date='2026-11-26', run_date='2026-11-27'))
    out = plan_history.append(_final(), ctx, run_id='tmp', trade_date='2026-11-26',
                              run_dir=str(tmp_path / 'some-run'))
    assert out is None
    assert plan_history.recent(5) == []
