# -*- coding: utf-8 -*-
"""市场洞察综合层：评分/分组/矛盾/触发（不联网）。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from etfquant import market_insight  # noqa: E402


def _market():
    return dict(
        breadth=dict(up_ratio=62.0, advance=3000, decline=1800,
                     limit_up=60, limit_down=5, amount_yi=15000),
        pulse=dict(indices=[dict(name='上证指数', pct=1.1), dict(name='深证成指', pct=1.5)],
                   amount=dict(today=15000, prev_same=12000),
                   limit=dict(zt=60, zb=12, dt=5, seal=83.0),
                   phase='盘中', fetched_at='2026-11-30 14:00:00'),
        fundflow=dict(indices={'沪深300': dict(latest=dict(main=45.0, super=20.0, large=25.0))},
                      sectors=dict(inflow=[dict(name='电子', main_yi=80.0)],
                                   outflow=[dict(name='煤炭', main_yi=-10.0)]),
                      fetched_at='2026-11-30 14:00:00'),
        national_etf=dict(totals=dict(verdict='有迹象', ratio=1.5, amount_yi=800.0,
                                      net_yi=30.0, surge=3),
                          phase='盘中', quote_date='2026-11-30'),
        national_flow=dict(latest=dict(date='2026-11-27', net_sub_yi=200.0,
                                       net_team_yi=80.0, w=0.4)),
        national_team=dict(rotation=[dict(group='沪深300', flag='逆势申购')]),
        heat=[dict(name='电子', cap=1000.0, chg=2.0), dict(name='煤炭', cap=500.0, chg=-2.0)],
        flow=[dict(sector='电子', turnover=800.0), dict(sector='煤炭', turnover=200.0)],
        candidates=dict(funds=[dict(code='512480', name='半导体ETF', sector='电子',
                                    rs5=1.2, rs20=3.4)]),
        regime=dict(regime='震荡区间', fit_lo=60, fit_hi=70),
        news_sentiment=dict(score=58),
    )


def test_synthesize_with_full_data():
    syn = market_insight.synthesize(_market())
    assert syn['available'] is True
    assert 0 <= syn['score'] <= 100
    assert syn['stance'] in ('偏多', '中性', '偏空')
    assert syn['bullets'] and any(b['k'] == '国家队' for b in syn['bullets'])
    assert len(syn['scenarios']) == 3
    assert syn['recommendation']
    assert 'market.pulse' in syn['refs']


def test_conflict_index_up_but_flow_out():
    m = _market()
    m['fundflow']['indices'] = {'沪深300': dict(latest=dict(main=-50.0, super=-20.0, large=-30.0))}
    syn = market_insight.synthesize(m)
    assert any('主力资金净流出' in c for c in syn['conflicts'])


def test_national_without_ratio_does_not_affect_score():
    """开盘不足 5% 时国家队结论未成立，不参与综合分。"""
    early = _market()
    early['national_etf']['totals'] = dict(verdict='未到判定时点', ratio=None,
                                           amount_yi=10.0, net_yi=1.0, surge=0)
    absent = _market()
    absent['national_etf']['totals'] = dict(verdict=None, ratio=None,
                                            amount_yi=10.0, net_yi=1.0, surge=0)
    assert market_insight.synthesize(early)['score'] == market_insight.synthesize(absent)['score']


def test_missing_core_data_marks_unavailable():
    syn = market_insight.synthesize(dict(breadth={}))
    assert syn['available'] is False
    assert syn['reason']


def test_triggers_detected():
    m = _market()
    m['pulse']['indices'] = [dict(name='上证指数', pct=2.3)]
    syn = market_insight.synthesize(m)
    ids = {t['id'] for t in syn['triggers']}
    assert 'index_move' in ids
