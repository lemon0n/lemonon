# -*- coding: utf-8 -*-
"""V3 轻量因子实验室：从数据湖日线计算 ETF 因子并排名。

不引入 AlphaAgent/RD-Agent，只做可解释的基础因子：
  · 动量：ret5 / ret20
  · 趋势：MA5/10/20 排列、收盘距 MA20
  · 波动：20 日年化波动
  · 位置：近 20 日收盘分位
输出 data/lake/factors.json + SQLite factor_snapshot。
"""
from __future__ import annotations

import json
import os
from datetime import datetime

from . import lake


def _load_bars(conn, code):
    rows = conn.execute(
        'SELECT trade_date, close FROM fact_bar_daily WHERE code=? ORDER BY trade_date',
        (code,)).fetchall()
    return [dict(date=r[0], close=float(r[1])) for r in rows if r[1] is not None]


def _ma(vals, n):
    if len(vals) < n:
        return None
    return sum(vals[-n:]) / n


def _pct(a, b):
    if a is None or b in (None, 0):
        return None
    return (a / b - 1.0) * 100


def _ret(vals, n):
    if len(vals) <= n:
        return None
    return _pct(vals[-1], vals[-1 - n])


def _vol(vals, n=20):
    if len(vals) < n + 1:
        return None
    rets = [vals[i] / vals[i - 1] - 1 for i in range(len(vals) - n, len(vals))
            if vals[i - 1] > 0]
    if len(rets) < 2:
        return None
    mean = sum(rets) / len(rets)
    var = sum((x - mean) ** 2 for x in rets) / (len(rets) - 1)
    return (var ** 0.5) * (252 ** 0.5) * 100


def _rank_pct(values):
    """0–1 百分位；None 给 0.5。"""
    valid = sorted(v for v in values if v is not None)
    if not valid:
        return [0.5 for _ in values]
    out = []
    for v in values:
        if v is None:
            out.append(0.5)
        else:
            out.append(sum(1 for x in valid if x <= v) / len(valid))
    return out


def compute() -> dict:
    conn = lake.connect()
    try:
        metas = {r[0]: dict(name=r[1], category=r[2]) for r in conn.execute(
            'SELECT code,name,category FROM dim_etf')}
        raw, data_date = [], ''
        for code in metas:
            bars = _load_bars(conn, code)
            if len(bars) < 5:
                continue
            closes = [b['close'] for b in bars]
            data_date = max(data_date, bars[-1]['date'])
            ma5, ma10, ma20 = _ma(closes, 5), _ma(closes, 10), _ma(closes, 20)
            last = closes[-1]
            raw.append(dict(
                code=code, name=metas[code]['name'], category=metas[code]['category'],
                last=round(last, 4),
                ret5=_ret(closes, 5), ret20=_ret(closes, 20),
                vol20=_vol(closes, 20),
                ma5_gap=_pct(last, ma5), ma10_gap=_pct(last, ma10),
                ma20_gap=_pct(last, ma20),
                pos20=(sum(1 for x in closes[-20:] if x <= last) / len(closes[-20:])
                       if len(closes) >= 20 else None),
                bars=len(closes),
                trend=bool(ma5 and ma10 and ma20 and ma5 > ma10 > ma20)))
        if not raw:
            return dict(generated_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                        data_date=data_date or None, factors=[], note='数据湖没有足够日线')
        ret_rank = _rank_pct([x['ret20'] for x in raw])
        vol_rank = _rank_pct([-(x['vol20'] or 0) for x in raw])
        for i, x in enumerate(raw):
            momentum = 40 * ret_rank[i]
            trend = 30 if x['trend'] else (15 if (x['ma20_gap'] or 0) > 0 else 0)
            low_vol = 20 * vol_rank[i]
            pos = x.get('pos20')
            position = 10 * (1 - abs((pos if pos is not None else 0.5) - 0.6))
            score = max(0.0, min(100.0, momentum + trend + low_vol + position))
            x['score'] = round(score, 1)
            x['grade'] = 'A' if score >= 75 else ('B' if score >= 60 else
                                                  ('C' if score >= 50 else 'D'))
            x['factor_notes'] = '动量%.0f/40 + 趋势%d/30 + 低波%.0f/20 + 位置%.0f/10' % (
                momentum, trend, low_vol, position)
        raw.sort(key=lambda x: (-x['score'], x['code']))
        out = dict(generated_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                   data_date=data_date or None, factors=raw,
                   note='基础因子排名，只作研究参考，不直接生成交易')
        path = os.path.join(lake.LAKE, 'factors.json')
        os.makedirs(lake.LAKE, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        for x in raw:
            conn.execute(
                'INSERT OR REPLACE INTO factor_snapshot'
                '(code,trade_date,score,grade,factors_json,generated_at)'
                ' VALUES(?,?,?,?,?,?)',
                (x['code'], data_date or '', x['score'], x['grade'],
                 json.dumps(x, ensure_ascii=False), out['generated_at']))
        conn.commit()
        return out
    finally:
        conn.close()


def load() -> dict:
    path = os.path.join(lake.LAKE, 'factors.json')
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return dict(generated_at=None, data_date=None, factors=[],
                    note='尚未计算因子')
