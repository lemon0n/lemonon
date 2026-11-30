# -*- coding: utf-8 -*-
"""wj 归因：回归、波段与只覆盖沪市的口径（不联网）。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from etfquant.datasource.fetch import national_flow  # noqa: E402


def test_regress_detects_linear():
    x = [10, 20, 30, 40, 50, 60, 70, 80]
    y = [2 * v + 1 for v in x]
    reg = national_flow._regress(x, y)
    assert abs(reg['b'] - 2) < 1e-6
    assert abs(reg['a'] - 1) < 1e-6
    assert reg['r2'] == 1.0


def test_regress_needs_enough_points():
    assert national_flow._regress([1, 2, 3], [1, 2, 3]) is None


def test_bands_split_by_benchmark_move():
    rows = [
        dict(date='2026-11-02', close=100.0, net_yi=1.0),
        dict(date='2026-11-03', close=101.0, net_yi=2.0),
        dict(date='2026-11-04', close=102.0, net_yi=3.0),   # +2% → 切段
        dict(date='2026-11-05', close=101.0, net_yi=-1.0),
        dict(date='2026-11-06', close=100.0, net_yi=-2.0),   # -1.96% → 切段
    ]
    segs = national_flow._bands(rows, threshold=0.015)
    assert len(segs) >= 2
    assert segs[0]['start'] == '2026-11-02'
    assert segs[0]['net_yi'] == 6.0
    for s in segs:
        assert 'bench_pct' in s and 'days' in s


def test_universe_only_sh():
    uni = national_flow._load_universe()
    assert uni, 'config/national/wj_universe.json 应存在'
    assert all(u['symbol'].startswith('sh') for u in uni)
    assert all(len(u['code']) == 6 for u in uni)
