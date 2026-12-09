# -*- coding: utf-8 -*-
"""组合风险指标（纯函数）。

输入是日收益率序列（小数，0.01 = 1%），输出常用风险指标：
年化收益/波动、最大回撤、Calmar、Sharpe、Sortino、VaR/CVaR、Beta/Alpha、
跟踪误差、信息比率。所有指标都带样本数；样本不足返回 None，不伪造。

口径：
  · 一年 252 个交易日；
  · 无风险利率默认 2.5%（年化）；
  · VaR/CVaR 用历史模拟法（不假设正态）；
  · Beta/Alpha 只有在收益序列与基准等长、且基准方差 >0 时才算。
"""
from __future__ import annotations

from typing import Iterable

import numpy as np

TRADING_DAYS = 252
DEFAULT_RISK_FREE = 0.025


def _clean(values: Iterable[float]) -> np.ndarray:
    arr = np.asarray([float(v) for v in values if v is not None], dtype=float)
    arr = arr[np.isfinite(arr)]
    return arr


def daily_returns(values: Iterable[float]) -> np.ndarray:
    """净值序列 → 日收益率序列。"""
    arr = _clean(values)
    if len(arr) < 2:
        return np.array([], dtype=float)
    prev = arr[:-1]
    with np.errstate(divide='ignore', invalid='ignore'):
        out = np.where(prev != 0, (arr[1:] - prev) / prev, 0.0)
    return out[np.isfinite(out)]


def total_return(returns: Iterable[float]) -> float | None:
    arr = _clean(returns)
    if len(arr) == 0:
        return None
    return float(np.prod(1.0 + arr) - 1.0)


def annualized_return(returns: Iterable[float], periods: int = TRADING_DAYS) -> float | None:
    arr = _clean(returns)
    if len(arr) < 2:
        return None
    total = np.prod(1.0 + arr)
    if total <= 0:
        return None
    return float(total ** (periods / len(arr)) - 1.0)


def annualized_volatility(returns: Iterable[float], periods: int = TRADING_DAYS) -> float | None:
    arr = _clean(returns)
    if len(arr) < 2:
        return None
    return float(np.std(arr, ddof=1) * np.sqrt(periods))


def downside_volatility(returns: Iterable[float], periods: int = TRADING_DAYS) -> float | None:
    arr = _clean(returns)
    if len(arr) < 2:
        return None
    downside = arr[arr < 0]
    if len(downside) < 2:
        return None
    return float(np.std(downside, ddof=1) * np.sqrt(periods))


def max_drawdown(returns: Iterable[float]) -> float | None:
    """最大回撤（负数，-0.2 = -20%）。"""
    arr = _clean(returns)
    if len(arr) == 0:
        return None
    nav = np.concatenate([[1.0], np.cumprod(1.0 + arr)])
    peak = np.maximum.accumulate(nav)
    dd = nav / peak - 1.0
    return float(np.min(dd))


def sharpe_ratio(returns: Iterable[float], risk_free: float = DEFAULT_RISK_FREE,
                 periods: int = TRADING_DAYS) -> float | None:
    ann = annualized_return(returns, periods)
    vol = annualized_volatility(returns, periods)
    if ann is None or vol is None or vol <= 0:
        return None
    return float((ann - risk_free) / vol)


def sortino_ratio(returns: Iterable[float], risk_free: float = DEFAULT_RISK_FREE,
                  periods: int = TRADING_DAYS) -> float | None:
    ann = annualized_return(returns, periods)
    dvol = downside_volatility(returns, periods)
    if ann is None or dvol is None or dvol <= 0:
        return None
    return float((ann - risk_free) / dvol)


def calmar_ratio(returns: Iterable[float], periods: int = TRADING_DAYS) -> float | None:
    ann = annualized_return(returns, periods)
    mdd = max_drawdown(returns)
    if ann is None or mdd is None or mdd >= 0:
        return None
    return float(ann / abs(mdd))


def value_at_risk(returns: Iterable[float], level: float = 0.95) -> float | None:
    """历史模拟 VaR（正数表示损失幅度）。"""
    arr = _clean(returns)
    if len(arr) < 2:
        return None
    return float(max(0.0, -np.percentile(arr, (1.0 - level) * 100.0)))


def conditional_var(returns: Iterable[float], level: float = 0.95) -> float | None:
    """历史模拟 CVaR（尾部平均损失，正数）。"""
    arr = _clean(returns)
    if len(arr) < 2:
        return None
    q = np.percentile(arr, (1.0 - level) * 100.0)
    tail = arr[arr <= q]
    if len(tail) == 0:
        return None
    return float(max(0.0, -np.mean(tail)))


def beta_alpha(returns: Iterable[float], benchmark: Iterable[float],
               risk_free: float = DEFAULT_RISK_FREE,
               periods: int = TRADING_DAYS) -> tuple[float | None, float | None]:
    r = _clean(returns)
    b = _clean(benchmark)
    if len(r) < 2 or len(r) != len(b):
        return None, None
    var = np.var(b, ddof=1)
    if var <= 0:
        return None, None
    beta = float(np.cov(r, b, ddof=1)[0, 1] / var)
    alpha = float((np.mean(r) - risk_free / periods) - beta *
                  (np.mean(b) - risk_free / periods))
    return beta, alpha * periods


def tracking_error(returns: Iterable[float], benchmark: Iterable[float],
                   periods: int = TRADING_DAYS) -> float | None:
    r = _clean(returns)
    b = _clean(benchmark)
    if len(r) < 2 or len(r) != len(b):
        return None
    diff = r - b
    if len(diff) < 2:
        return None
    return float(np.std(diff, ddof=1) * np.sqrt(periods))


def information_ratio(returns: Iterable[float], benchmark: Iterable[float],
                      periods: int = TRADING_DAYS) -> float | None:
    r = _clean(returns)
    b = _clean(benchmark)
    if len(r) < 2 or len(r) != len(b):
        return None
    diff = r - b
    te = tracking_error(r, b, periods)
    if te is None or te <= 0:
        return None
    ann_diff = float(np.mean(diff) * periods)
    return float(ann_diff / te)


def compute(returns: Iterable[float], benchmark: Iterable[float] | None = None,
            risk_free: float = DEFAULT_RISK_FREE,
            periods: int = TRADING_DAYS) -> dict:
    """一次算完常用指标；样本不足的字段为 None。"""
    r = _clean(returns)
    b = _clean(benchmark) if benchmark is not None else None
    beta, alpha = beta_alpha(r, b, risk_free, periods) if b is not None else (None, None)
    te = tracking_error(r, b, periods) if b is not None else None
    ir = information_ratio(r, b, periods) if b is not None else None
    return dict(
        sample_n=int(len(r)),
        total_return=total_return(r),
        annual_return=annualized_return(r, periods),
        annual_volatility=annualized_volatility(r, periods),
        downside_volatility=downside_volatility(r, periods),
        max_drawdown=max_drawdown(r),
        calmar=calmar_ratio(r, periods),
        sharpe=sharpe_ratio(r, risk_free, periods),
        sortino=sortino_ratio(r, risk_free, periods),
        var_95=value_at_risk(r, 0.95),
        var_99=value_at_risk(r, 0.99),
        cvar_95=conditional_var(r, 0.95),
        cvar_99=conditional_var(r, 0.99),
        beta=beta,
        alpha=alpha,
        tracking_error=te,
        information_ratio=ir,
        benchmark_n=(int(len(b)) if b is not None else None),
    )
