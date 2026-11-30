# -*- coding: utf-8 -*-
"""wj 口径：宽基 ETF 成交额 → 国家队净买入归因（仅上交所标的）。

方法：
  · 每只 ETF 的日频「净申购(亿)」≈ (当日份额 − 前日份额) × 当日收盘价 / 1e8；
    份额来自上交所每日 ETF 份额披露（可回溯，仅沪市）。
  · 对「成交额(亿) → 净申购(亿)」做线性回归，得到弹性 b 与 R²；
    b ≥ 0.8 且 R² ≥ 0.7 → 一档（成交额可反推），其余 → 二档（只用份额实测）。
  · 最新一日：一档用 a+b×当日成交额估算，二档用份额实测；乘 w 得到国家队净买入估计。
  · 波段：按沪深300 极值回撤/反弹 1.5% 切段，输出每段净买入合计。

限制（页面必须标注）：
  · 只覆盖沪市 ETF；深市份额历史不可回溯，不做归因（用户已确认）。
  · 份额变动含散户/机构申赎，国家队是其中一部分；w 是假设不是实测。
  · 成交额用「成交量 × 收盘价」近似（Sina 日线无 amount），与真实成交额差 ~1-3%。
"""
from __future__ import annotations

import datetime
import json
import math
import os

import numpy as np
import requests
import yaml

from ... import config
from . import national

ROOT = config.ROOT
LIVE = os.path.join(ROOT, 'data', 'live')
OUT = os.path.join(LIVE, 'national_flow.json')
CACHE = os.path.join(LIVE, 'sse_shares_cache.json')
UNIVERSE = os.path.join(ROOT, 'config', 'national', 'wj_universe.json')

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                    '(KHTML, like Gecko) Chrome/120.0 Safari/537.36'}
SINA_KLINE = ('https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/'
              'CN_MarketData.getKLineData')
INDEX_CODE = '000300'
N_DAYS = 22


def _now_bj():
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo('Asia/Shanghai'))
    except Exception:
        return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))


def _save(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _sina_kline(symbol, n=N_DAYS + 5):
    try:
        r = requests.get(SINA_KLINE, headers=dict(UA, Referer='https://finance.sina.com.cn'),
                         params={'symbol': symbol, 'scale': 240, 'ma': 'no',
                                 'datalen': n}, timeout=10)
        rows = r.json()
    except Exception:
        return []
    out = []
    for a in rows if isinstance(rows, list) else []:
        try:
            out.append(dict(date=str(a['day'])[:10], open=float(a['open']),
                            high=float(a['high']), low=float(a['low']),
                            close=float(a['close']), volume=float(a.get('volume') or 0)))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _load_universe():
    try:
        doc = json.load(open(UNIVERSE, encoding='utf-8'))
    except (OSError, ValueError):
        return []
    out = []
    for e in doc.get('etfs') or []:
        code = str(e.get('code') or '')
        if code.endswith('.SH'):
            out.append(dict(code=code.split('.')[0], symbol='sh' + code.split('.')[0],
                            name=e.get('name') or code, group=e.get('group') or '',
                            index=e.get('index') or ''))
    return out


def _load_cache():
    try:
        with open(CACHE, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _sse_day(date_code, codes, cache):
    """取某日上交所 ETF 份额（万份→亿份），只保留关心的代码；带缓存。"""
    if date_code in cache:
        return {c: cache[date_code].get(c) for c in codes}
    rows = None
    try:
        rows = national._fetch_day_curl(date_code)
        if not rows:
            rows = national._fetch_day_requests(date_code)
    except Exception:
        rows = None
    day = {}
    if rows:
        for r in rows:
            code = str(r.get('SEC_CODE') or '')
            if code not in codes:
                continue
            try:
                day[code] = round(float(r['TOT_VOL']) / 1e4, 2)  # 万份 → 亿份
            except (TypeError, ValueError):
                continue
    cache[date_code] = day
    return day


def _regress(x, y):
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if len(x) < 8 or len(set(x.tolist())) < 3:
        return None
    b, a = np.polyfit(x, y, 1)
    pred = a + b * x
    sst = float(((y - y.mean()) ** 2).sum())
    sse = float(((y - pred) ** 2).sum())
    r2 = 1 - sse / sst if sst > 0 else 0.0
    return dict(a=round(float(a), 4), b=round(float(b), 4), r2=round(float(r2), 3),
                n=int(len(x)))


def _bands(rows, threshold=0.015):
    """按基准指数极值回撤/反弹切段（简化：段内累计涨跌 ±1.5% 断段）。"""
    segments, cur = [], None
    for r in rows:
        close = r['close']
        if cur is None:
            cur = dict(start=r['date'], start_close=close, end=r['date'],
                       end_close=close, net=0.0, days=0)
        cur['end'] = r['date']
        cur['end_close'] = close
        cur['net'] += float(r.get('net_yi') or 0.0)
        cur['days'] += 1
        if abs(close / cur['start_close'] - 1) >= threshold:
            segments.append(cur)
            cur = None
    if cur:
        segments.append(cur)
    for s in segments:
        s['bench_pct'] = round((s['end_close'] / s['start_close'] - 1) * 100, 2)
        s['net_yi'] = round(s['net'], 2)
        s.pop('net', None)
        s.pop('start_close', None)
        s.pop('end_close', None)
    return segments


def build():
    now = _now_bj()
    universe = _load_universe()
    if not universe:
        return 1
    bench = _sina_kline('sh' + INDEX_CODE, N_DAYS + 5)
    dates = [b['date'] for b in bench][-N_DAYS:]
    if not dates:
        return 1
    cache = _load_cache()
    codes = [u['code'] for u in universe]
    shares = {}
    for d in dates:
        shares[d] = _sse_day(d.replace('-', ''), codes, cache)
    _save(CACHE, cache)

    per_etf, daily = [], []
    for u in universe:
        bars = _sina_kline(u['symbol'], N_DAYS + 5)
        closes = {b['date']: b for b in bars}
        rows = []
        for i, d in enumerate(dates):
            bar = closes.get(d)
            sh_t = (shares.get(d) or {}).get(u['code'])
            sh_p = (shares.get(dates[i - 1]) or {}).get(u['code']) if i > 0 else None
            if not bar or sh_t is None or sh_p is None:
                continue
            turnover_yi = bar['volume'] * bar['close'] / 1e8
            flow_yi = (sh_t - sh_p) * bar['close']  # 亿份×元=亿元
            rows.append(dict(date=d, turnover_yi=round(turnover_yi, 2),
                             flow_yi=round(flow_yi, 2), close=bar['close']))
        if len(rows) < 8:
            continue
        reg = _regress([r['turnover_yi'] for r in rows],
                       [r['flow_yi'] for r in rows])
        if not reg:
            continue
        tier = 1 if (reg['b'] >= 0.8 and reg['r2'] >= 0.7) else 2
        per_etf.append(dict(code=u['code'], name=u['name'], group=u['group'],
                            index=u['index'], tier=tier, regression=reg,
                            rows=rows[-N_DAYS:]))

    if not per_etf:
        _save(OUT, dict(schema=1, fetched_at=now.strftime('%Y-%m-%d %H:%M:%S'),
                        window=[dates[0], dates[-1]], per_etf=[], daily=[],
                        segments=[], latest=None,
                        notes=['上交所份额或 ETF 日线不可用，本轮无法归因']))
        return 1

    # 逐日归因：一档用回归估算，二档用份额实测
    by_date = {}
    for etf in per_etf:
        for r in etf['rows']:
            net = (etf['regression']['a'] + etf['regression']['b'] * r['turnover_yi']
                   if etf['tier'] == 1 else r['flow_yi'])
            by_date.setdefault(r['date'], 0.0)
            by_date[r['date']] += net
    bench_map = {b['date']: b for b in bench}
    daily = []
    for d in sorted(by_date):
        b = bench_map.get(d) or {}
        daily.append(dict(date=d, net_yi=round(by_date[d], 2),
                          close=round(float(b.get('close') or 0), 2),
                          pct=round(float(b.get('pct') or 0), 2)))
    # 基准日涨跌
    for i, row in enumerate(daily):
        if i > 0 and daily[i - 1]['close']:
            row['pct'] = round((row['close'] / daily[i - 1]['close'] - 1) * 100, 2)
    segments = _bands(daily)
    # 最新一日：成交额相对窗口均值 → w
    latest_date = daily[-1]['date'] if daily else None
    w = None
    latest = None
    if latest_date:
        t = [r['turnover_yi'] for etf in per_etf for r in etf['rows']
             if r['date'] == latest_date]
        hist = [r['turnover_yi'] for etf in per_etf for r in etf['rows']
                if r['date'] != latest_date]
        if t and hist:
            ratio = (sum(t) / len(t)) / (sum(hist) / len(hist))
            w = round(min(0.75, max(0.35, 0.35 + 0.40 * (ratio - 1) / (3.6667 - 1))), 3)
        net = sum(r['net_yi'] for r in daily if r['date'] == latest_date)
        latest = dict(date=latest_date, net_sub_yi=round(net, 2),
                      w=w, net_team_yi=round(net * w, 2) if w is not None else None)
    doc = dict(
        schema=1,
        fetched_at=now.strftime('%Y-%m-%d %H:%M:%S'),
        window=[dates[0], dates[-1]],
        source='上交所 ETF 份额（日频）+ Sina ETF 日线（成交量×收盘价≈成交额）',
        notes=['只覆盖沪市 ETF；深市份额历史不可回溯，不做归因（已确认）',
               '净申购=(份额变化×收盘价)；国家队净买入=净申购×w，w 为假设不是实测',
               '成交额由成交量×收盘价近似，与真实成交额差约 1-3%'],
        per_etf=per_etf,
        daily=daily,
        segments=segments,
        latest=latest,
    )
    _save(OUT, doc)
    print('wj归因：%d 只沪市ETF，窗口 %s~%s，最新净申购 %.1f 亿，w=%s，国家队约 %s 亿'
          % (len(per_etf), dates[0], dates[-1],
             latest['net_sub_yi'] if latest else 0, w,
             latest['net_team_yi'] if latest else '—'))
    return 0


def main(argv=None):
    try:
        return build()
    except Exception as exc:
        print('wj归因失败：%s: %s' % (type(exc).__name__, exc))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
