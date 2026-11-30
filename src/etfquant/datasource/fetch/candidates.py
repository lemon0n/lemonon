# -*- coding: utf-8 -*-
"""新方向候选：候选池日线/相对强弱统计（页面展示用，不进研究决策）。

产物：data/live/candidates.json
  funds[]: code/name/sector/category/last/closes/volume/closes_n,
           pct5/pct20/rs5/rs20/up5/up20/med20/vol20/avg_amount/insufficient
  window/benchmark/source/fetched_at
"""
from __future__ import annotations

import datetime
import json
import os
import statistics

import requests
import yaml

from ... import config
from .. import akshare_adapter as live

ROOT = config.ROOT
LIVE = os.path.join(ROOT, 'data', 'live')
OUT = os.path.join(LIVE, 'candidates.json')
CFG = os.path.join(ROOT, 'config', 'candidates.yaml')
BENCH = '000300'
BARS_FOR_STATS = 60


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
        json.dump(doc, f, ensure_ascii=False)
    os.replace(tmp, path)


def load_config():
    with open(CFG, encoding='utf-8') as f:
        return (yaml.safe_load(f) or {}).get('candidates') or []



SINA = ('https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/'
        'CN_MarketData.getKLineData')
_UA = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://finance.sina.com.cn'}


def _sina_rows(symbol, n=90):
    try:
        r = requests.get(SINA, headers=_UA,
                         params={'symbol': symbol, 'scale': 240, 'ma': 'no',
                                 'datalen': n}, timeout=8)
        rows = r.json()
    except Exception:
        return None
    if not isinstance(rows, list) or len(rows) < 5:
        return None
    out = []
    for a in rows:
        try:
            out.append(dict(date=str(a['day'])[:10], open=float(a['open']),
                            close=float(a['close']), high=float(a['high']),
                            low=float(a['low']), volume=float(a.get('volume') or 0)))
        except (KeyError, TypeError, ValueError):
            continue
    return out or None

def _bench_returns(n=21):
    """沪深300 近 n 个交易日收益，用于相对强弱。"""
    rows = _sina_rows('sh' + BENCH, 60)
    if rows is None:
        try:
            df = live.fetch_index_daily(BENCH, n=120)
            rows = [dict(close=float(x)) for x in df['close'].tolist()]
        except Exception:
            return None
    if not rows or len(rows) < n:
        return None
    closes = [float(x['close']) for x in rows]
    out = {}
    for k in (5, 20):
        if len(closes) > k:
            out['pct%d' % k] = closes[-1] / closes[-1 - k] - 1
    out['closes'] = closes[-BARS_FOR_STATS:]
    return out


def _stats(rows):
    closes = [float(r['close']) for r in rows]
    vols = [float(r.get('volume') or 0) for r in rows]
    if len(closes) < 46:
        return dict(insufficient=True, closes=closes[-BARS_FOR_STATS:],
                    volume=vols[-BARS_FOR_STATS:], closes_n=len(closes))
    def pct(k):
        return closes[-1] / closes[-1 - k] - 1
    rets = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - 20, len(closes))]
    rets5 = rets[-5:]
    rets20 = rets
    up5 = sum(1 for r in rets5 if r > 0) / max(1, len(rets5))
    up20 = sum(1 for r in rets20 if r > 0) / max(1, len(rets20))
    med20 = statistics.median(rets20) if rets20 else 0.0
    vol20 = statistics.pstdev(rets20) * (252 ** 0.5) if len(rets20) > 2 else None
    avg_amount = sum(v * c for v, c in zip(vols[-20:], closes[-20:])) / min(20, len(closes))
    return dict(insufficient=False, closes=closes[-BARS_FOR_STATS:],
                volume=vols[-BARS_FOR_STATS:], closes_n=len(closes),
                pct5=round(pct(5) * 100, 2), pct20=round(pct(20) * 100, 2),
                up5=round(up5 * 100, 1), up20=round(up20 * 100, 1),
                med20=round(med20 * 100, 2),
                vol20=round(vol20 * 100, 2) if vol20 is not None else None,
                avg_amount_yi=round(avg_amount / 1e8, 2))


def build():
    now = _now_bj()
    bench = _bench_returns() or {}
    funds, errors = [], []
    for c in load_config():
        code = str(c['code'])
        rows = _sina_rows(('sh' if code[0] in '56' else 'sz') + code, 90)
        if rows is None:
            try:
                df = live.fetch_daily(code, n=90)
                rows = df.to_dict('records') if df is not None else None
            except Exception:
                rows = None
        if not rows or len(rows) < 30:
            errors.append('%s 日线失败' % code)
            continue
        st = _stats(rows)
        item = dict(code=code, name=c.get('name'), sector=c.get('sector'),
                    category=c.get('category'), last=round(float(rows[-1]['close']), 3),
                    **st)
        if not st['insufficient'] and bench.get('pct5') is not None:
            item['rs5'] = round(item['pct5'] - bench['pct5'] * 100, 2)
            item['rs20'] = round(item['pct20'] - bench['pct20'] * 100, 2)
        funds.append(item)
    doc = dict(schema=1,
               fetched_at=now.strftime('%Y-%m-%d %H:%M:%S'),
               data_date=str(now.date()),
               benchmark=dict(code=BENCH, pct5=round((bench.get('pct5') or 0) * 100, 2),
                              pct20=round((bench.get('pct20') or 0) * 100, 2)),
               source='腾讯/新浪 ETF 日线（主），东财日线（副）；相对强弱基准沪深300',
               funds=funds, errors=errors)
    _save(OUT, doc)
    print('新方向候选：%d 只（失败 %d），基准 5日 %s%% / 20日 %s%%'
          % (len(funds), len(errors), doc['benchmark']['pct5'],
             doc['benchmark']['pct20']))
    return 0 if funds else 1


def main(argv=None):
    try:
        return build()
    except Exception as exc:
        print('候选池抓取失败：%s: %s' % (type(exc).__name__, exc))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
