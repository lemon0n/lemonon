# -*- coding: utf-8 -*-
"""风险指标纯函数：样本不足返回 None，正常样本可计算。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

import pytest

from etfquant.analytics import risk_metrics as rm


def test_insufficient_samples_return_none():
    out = rm.compute([0.01])
    assert out['sample_n'] == 1
    assert out['annual_return'] is None
    assert out['sharpe'] is None
    assert out['max_drawdown'] == pytest.approx(0.0, abs=1e-12)


def test_max_drawdown_and_var():
    returns = [0.10, -0.20, 0.05, -0.10, 0.02]
    assert rm.max_drawdown(returns) == pytest.approx(-0.244, abs=1e-9)
    assert rm.value_at_risk(returns, 0.95) >= 0
    assert rm.conditional_var(returns, 0.95) >= 0


def test_compute_has_all_metrics_with_benchmark():
    r = [0.01, -0.005, 0.002, 0.004, -0.001] * 10
    b = [0.008, -0.003, 0.001, 0.002, 0.0] * 10
    out = rm.compute(r, b)
    assert out['sample_n'] == 50
    assert out['annual_return'] is not None
    assert out['annual_volatility'] is not None
    assert out['sharpe'] is not None
    assert out['beta'] is not None
    assert out['tracking_error'] is not None


def test_mismatched_benchmark_does_not_crash():
    out = rm.compute([0.01, 0.02], [0.01])
    assert out['beta'] is None
    assert out['tracking_error'] is None
