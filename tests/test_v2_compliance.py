# -*- coding: utf-8 -*-
"""V2 合规修复回归：分类回退、no-op 交易、腿数、REJECTED 报告。"""
import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest

from etfquant import config
from etfquant.llm import domain, policy, report, risk
from etfquant.portfolio import execution, positions
import llm_helpers as H

CFG = config.cfg()


def _snap(rows, cash):
    last = {r['code']: dict(last=r['last'], change_pct=0.0) for r in rows}
    port = dict(rows=[{k: v for k, v in r.items() if k != 'last'} for r in rows],
                cash=cash)
    return positions.market_value(port, last)


def _row(code, shares, cost, last, category='宽基'):
    return dict(code=code, name=code, category=category,
                shares=shares, cost=cost, last=last, settle='T+1')


def _leg(code, action, last, category='宽基'):
    return dict(code=code, name=code, category=category, action=action,
                last=last, rule_ids=['R-D1'], level='D')


def test_category_falls_back_to_portfolio_when_asset_unclassified():
    ctx = dict(portfolio=dict(positions=[dict(symbol='512000', category='行业')]))
    assets = {'512000': dict(asset_class='未分类')}
    assert risk._category_of('512000', assets, ctx) == '行业'


def test_noop_band_trade_does_not_publish_target_shares():
    cfg = copy.deepcopy(CFG)
    cfg['risk']['execution']['rebalance_band_pct'] = 2.0   # 构造原始 1.49pp < 2pp 场景
    snap = _snap([_row('510300', 200, 9.0, 10.0)], 100000.0)
    plan = execution.plan([_leg('510300', 'TRIM', 10.0)], snap, cfg)
    d = plan['decisions'][0]
    assert d['delta_shares'] == 0
    assert d['published'] is False
    assert d['target_shares'] is None
    assert d['target_weight'] is None
    assert d['draft_target_shares'] is not None


def test_max_legs_counts_all_open_legs_not_only_adds():
    codes = ['510300', '510500', '159915', '510050', '510880',
             '513100', '513500', '159920', '513300']
    cats = ['宽基'] * 5 + ['海外'] * 4
    assets = [H.asset(c, category=cat) for c, cat in zip(codes, cats)]
    holdings = [H.position(c, weight=0.1, category=cat) for c, cat in zip(codes, cats)]
    ctx = H.context(assets=assets, positions=holdings, cash_weight=0.1)
    trades = [H.trade(c, 'HOLD', 0.1, 0.1, evidence_id=H.ev_position(ctx, c))
              for c in codes]
    proposal = domain.ProposalOutput(**H.proposal(ctx, trades, cash=0.1))
    result = risk.risk_check(proposal, ctx, policy.risk_policy())
    assert 'MAX_LEGS' in {v.code for v in result.violations}
    assert result.status == 'NEEDS_REPAIR'


def test_rejected_positions_report_does_not_show_targets():
    ctx = H.context(assets=[H.asset('510300')],
                    positions=[H.position('510300', weight=0.2)], cash_weight=0.8)
    trades = [H.trade('510300', 'HOLD', 0.2, 0.2, evidence_id=H.ev_position(ctx))]
    proposal = domain.ProposalOutput(**H.proposal(ctx, trades, cash=0.8))
    revised = domain.RevisedProposal(**H.revised(proposal))
    final = domain.FinalPlan(as_of=ctx['meta']['as_of'], trade_date=ctx['meta']['data_date'],
                             status='REJECTED', model_proposal=revised)
    text = report.render_positions(final, H.research(ctx), ctx)
    assert '风控未通过：本次不发布目标权重与动作清单' in text
    assert '## 三、本次需要动的仓位' in text
