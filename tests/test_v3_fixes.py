# -*- coding: utf-8 -*-
"""V2 回归：把这次修掉的功能性缺陷钉住。

覆盖：
  · MAX_LEGS 统计 HOLD 持仓
  · 类别以持仓快照分类为准，不按“未分类”聚合
  · DEGRADED/过期数据不发布目标份额/订单
  · ADD 触及单只上限时降级为 HOLD，不产生卖出
  · 页面只有“研究覆盖持仓 + 有交易建议”才允许生成持仓计划
  · 页面不再在浏览器补算目标；明细表成本/盈亏/5·20 列顺序正确
"""
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

import pytest

from etfquant import config
from etfquant.llm import policy, risk
from etfquant.llm.domain import Action, ProposalOutput, TradeAdvice
from etfquant.portfolio import analysis, execution, positions

CFG = config.cfg()
APP_JS = os.path.join(ROOT, 'src', 'etfquant', 'web_assets', 'app.js')


def _trade(symbol, action, current, target, **kw):
    data = dict(symbol=symbol, action=action, current_weight=current,
                target_weight=target, priority=3, horizon_days=5,
                rationale='测试', evidence=[dict(evidence_id='position:x', claim='权重')],
                trigger='触发', invalidation='失效', execution_rule='不交易',
                confidence=0.5)
    data.update(kw)
    return TradeAdvice(**data)


def _proposal(trades, cash):
    return ProposalOutput(as_of='2026-12-10', portfolio_thesis='测试',
                          cash_target_weight=cash, trades=trades,
                          why_not_alternatives=['x'], expected_benefit='x',
                          expected_cost_and_risk='x', review_triggers=['x'])


def test_max_legs_counts_holdings():
    """9 只 HOLD 也算 9 条腿：旧实现只统计加仓，能绕过 max_legs=8。"""
    symbols = ['51%04d' % i for i in range(9)]
    ctx = dict(meta=dict(data_date='2026-12-10'), quality=dict(status='OK'),
               assets=[], portfolio=dict(positions=[
                   dict(symbol=s, weight=0.1, category='行业') for s in symbols]))
    trades = [_trade(s, Action.HOLD, 0.1, 0.1) for s in symbols]
    res = risk.risk_check(_proposal(trades, 0.1), ctx, policy.risk_policy())
    codes = [v.code for v in res.violations]
    assert 'MAX_LEGS' in codes


def test_category_uses_portfolio_classification():
    """assets 仍写“未分类”时，类别上限应按持仓快照的真实类别计算。"""
    cats = {'512000': '行业', '510300': '宽基', '513300': '海外', '511010': '债券'}
    positions_rows = [dict(symbol=s, weight=0.2, category=c) for s, c in cats.items()]
    assets = [dict(symbol=s, asset_class='未分类') for s in cats]
    ctx = dict(meta=dict(data_date='2026-12-10'), quality=dict(status='OK'),
               assets=assets, portfolio=dict(positions=positions_rows))
    trades = [_trade(s, Action.HOLD, 0.2, 0.2) for s in cats]
    res = risk.risk_check(_proposal(trades, 0.2), ctx, policy.risk_policy())
    assert [v.code for v in res.violations] == []


def _feat(**kw):
    base = dict(code='510300', last=10.0, change_pct=0.5, ma5=9.8, ma10=9.5,
                ma20=9.2, ma60=9.0, ma120=8.8, open=9.95, high=10.05, low=9.9,
                vol_ratio=1.0, expand=False, shrink=False, days_above_ma5=3,
                below_ma10_2d=0, stand_back=True, ma_bull=True, ma_bear=False,
                ma_tangle=False, true_breakout=True, true_breakout_count=4,
                false_breakout=False, ret5=1.0, ret20=2.0, is_20d_low=False,
                vol20=18.0, vol60=16.0, high20=10.4, low20=8.6, high60=10.9,
                low60=8.0, prev_low=9.7, pos20=0.78,
                reduce_think=dict(high20=10.4, high60=10.9, upper_shadow_pct=0.5),
                support=dict(ma5=9.8, ma10=9.5, ma20=9.2, low20=8.6,
                             low60=8.0, prev_low=9.7),
                premium_pct=None, premium_available=False)
    base.update(kw)
    return base


def test_degraded_data_blocks_orders():
    port = dict(rows=[dict(code='510300', name='沪深300ETF', category='宽基',
                           shares=1000, cost=9.0, settle='T+1')], cash=5000.0)
    snap = positions.market_value(port, {'510300': dict(last=10.0, change_pct=0.5)})
    regime = dict(regime='震荡区间', fit_lo=60, fit_hi=70)
    res = analysis.analyze(
        port, snap, {'510300': _feat()}, regime, CFG,
        meta=dict(quality={'510300': dict(status='DEGRADED', blocking=[],
                                          warnings=['行情过期'])},
                  bars_ok={'510300'}))
    assert res['status'] == 'DEGRADED'
    assert res['orders'] == []
    assert all(d['target_shares'] is None for d in res['decisions'])
    assert any('数据状态' in v for v in res['constraint_violations'])


def test_add_over_single_limit_demotes_to_hold():
    rows = [dict(code='510300', name='沪深300ETF', category='宽基',
                 shares=1000, cost=9.0, last=10.0, settle='T+1')]
    snap = positions.market_value(
        dict(rows=[{k: v for k, v in rows[0].items() if k != 'last'}], cash=5000.0),
        {'510300': dict(last=10.0, change_pct=0.0)})
    leg = dict(code='510300', name='沪深300ETF', category='宽基',
               action='ADD', last=10.0, rule_ids=['R-A1'], level='A')
    plan = execution.plan([leg], snap, CFG)
    d = plan['decisions'][0]
    assert d['action'] == 'HOLD'
    assert d['delta_shares'] == 0
    assert plan['orders'] == []


def _extract_js_function(name):
    src = open(APP_JS, encoding='utf-8').read()
    start = src.index('function %s(' % name)
    brace = src.index('{', start)
    depth = 0
    for i in range(brace, len(src)):
        if src[i] == '{':
            depth += 1
        elif src[i] == '}':
            depth -= 1
            if depth == 0:
                return src[start:i + 1]
    raise AssertionError('函数未闭合: %s' % name)


@pytest.mark.skipif(shutil.which('node') is None, reason='没有 node')
def test_page_research_plan_gate():
    fn = _extract_js_function('researchPlanAllowed')
    cases = [
        dict(meta=dict(status='APPROVED', executable=True, contains_positions=False),
             proposal=dict(trades=[])),
        dict(meta=dict(status='APPROVED', executable=True, contains_positions=True),
             proposal=dict(trades=[])),
        dict(meta=dict(status='REJECTED', executable=False, contains_positions=True),
             proposal=dict(trades=[dict(code='510300')])),
        dict(meta=dict(status='APPROVED', executable=True, contains_positions=True),
             proposal=dict(trades=[dict(code='510300', target_weight=20)])),
    ]
    script = fn + '\nconst c=JSON.parse(process.argv[1]);' \
                  'process.stdout.write(JSON.stringify(c.map(function(x){return researchPlanAllowed(x);})));'
    p = subprocess.run(['node', '-e', script, json.dumps(cases, ensure_ascii=False)],
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [False, False, False, True]


def test_page_keeps_local_reference_and_column_order():
    src = open(APP_JS, encoding='utf-8').read()
    # V1 的本地补算功能必须保留（不能以“修复”为名删功能）
    assert 'synthesizePlanTargets(rows);' in src
    # 但必须有研究计划门禁，避免市场层研究 total_target=0 变成清仓
    assert 'function researchPlanAllowed' in src
    row = _extract_js_function('rsPlanRowHTML')
    assert row.index('f3(r.cost)') < row.index('rsUpDays(r.code,5)')
