# -*- coding: utf-8 -*-
"""纸面账本：复用持仓、T+1、费用、净值与计划复盘。"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

import pytest

from etfquant import config
from etfquant.paper import ledger, review

CFG = config.cfg()


def _port():
    return dict(rows=[dict(code='512000', name='券商ETF', category='行业',
                           shares=1000, cost=0.5, settle='T+1')],
                cash=1000.0)


def test_paper_buy_is_t_plus_1_and_cash_includes_fee(tmp_path):
    db = str(tmp_path / 'paper.sqlite3')
    ledger.init_from_positions(_port(), CFG, date='2026-12-08', db_path=db)
    out = ledger.execute([dict(symbol='512000', side='BUY', quantity=100,
                               reference_price=1.0, status='DRAFT')],
                         trade_date='2026-12-09', run_id='r1', cfg=CFG, db_path=db)
    assert out[0]['status'] == 'FILLED'
    st = ledger.status(db_path=db)
    pos = st['positions'][0]
    assert pos['shares'] == pytest.approx(1100)
    assert pos['available'] == pytest.approx(1000)   # 当日买入不可卖
    # 1000 - 100*1.0001（1bp 滑点）- 5 佣金
    assert st['cash'] == pytest.approx(894.99)


def test_paper_sell_unlocks_next_day(tmp_path):
    db = str(tmp_path / 'paper.sqlite3')
    ledger.init_from_positions(_port(), CFG, date='2026-12-08', db_path=db)
    ledger.execute([dict(symbol='512000', side='BUY', quantity=100,
                         reference_price=1.0, status='DRAFT')],
                   trade_date='2026-12-09', run_id='r1', cfg=CFG, db_path=db)
    # 同日卖出只能卖原有 1000 份，新买 100 份不可卖
    out = ledger.execute([dict(symbol='512000', side='SELL', quantity=1100,
                               reference_price=1.0, status='DRAFT')],
                         trade_date='2026-12-09', run_id='r2', cfg=CFG, db_path=db)
    assert out[0]['status'] == 'PARTIAL'
    assert out[0]['quantity'] == pytest.approx(1000)
    # 下一日快照解锁，剩余 100 份可卖
    ledger.snapshot('2026-12-10', {'512000': 1.0}, db_path=db)
    st = ledger.status(db_path=db)
    assert st['positions'][0]['available'] == pytest.approx(100)


def test_paper_snapshot_and_review(tmp_path):
    db = str(tmp_path / 'paper.sqlite3')
    ledger.init_from_positions(_port(), CFG, date='2026-12-08', db_path=db)
    snap = ledger.snapshot('2026-12-09', {'512000': 1.0}, db_path=db)
    assert snap['nav'] == pytest.approx(2000.0)
    run = tmp_path / 'run'
    run.mkdir()
    plan = dict(trade_date='2026-12-09', model_proposal=dict(trades=[
        dict(symbol='512000', action='HOLD', target_weight=0.5)]),
        orders=[dict(symbol='512000', side='BUY', quantity=100,
                     reference_price=1.0, status='DRAFT')])
    (run / '06_final_plan.json').write_text(json.dumps(plan), encoding='utf-8')
    out = review.review(str(run), db_path=db)
    assert out['nav'] == pytest.approx(2000.0)
    assert out['fill_rate'] == 0.0
    assert out['targets'][0]['symbol'] == '512000'
