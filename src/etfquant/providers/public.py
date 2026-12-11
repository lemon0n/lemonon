# -*- coding: utf-8 -*-
"""V3 公开数据源适配器（可选，AKShare / 新浪）。

用途：给本地行情链增加一个与东财独立的公开来源，主要解决：
  · 东财 push2 被限流时，ETF 日线仍可从新浪取到；
  · 指数/ETF 历史行情多源交叉校验；
  · 不引入 QuantMind 运行时。

注意：
  · AKShare 是开源封装，上游接口仍可能限流/变更；
  · 只做个人研究，不保证 SLA；
  · 需要 `pip install akshare`，未安装时自动跳过。
"""
from __future__ import annotations

import importlib.util
import json
import os
from datetime import datetime

from .. import lake

CACHE = os.path.join(lake.LAKE, 'public', 'akshare')


def _has_akshare() -> bool:
    return importlib.util.find_spec('akshare') is not None


def _symbol(code: str) -> str:
    code = str(code).strip().lower()
    if code.startswith(('sh', 'sz')):
        return code
    if code[:1] in ('5', '6', '9'):
        return 'sh' + code
    return 'sz' + code


def _cache(name, payload):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, '%s-%s.json' % (
        name, datetime.now().strftime('%Y%m%d')))
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return path


def status() -> dict:
    if not _has_akshare():
        return dict(enabled=False, provider='akshare',
                    reason='未安装 akshare：pip install akshare')
    try:
        import akshare as ak
        return dict(enabled=True, provider='akshare', version=getattr(ak, '__version__', ''),
                    sources=['sina'], note='公开数据源，无 SLA；东财限流时可作备用')
    except Exception as exc:
        return dict(enabled=False, provider='akshare', reason=str(exc))


def etf_hist(code, days=260, ingest=False) -> dict:
    if not _has_akshare():
        return dict(ok=False, reason='未安装 akshare')
    try:
        import akshare as ak
        sym = _symbol(code)
        df = ak.fund_etf_hist_sina(symbol=sym)
        if df is None or len(df) == 0:
            return dict(ok=False, code=str(code), reason='新浪返回空')
        df = df.tail(max(5, int(days))).copy()
        rows = []
        for _, r in df.iterrows():
            rows.append(dict(
                date=str(r.get('date'))[:10],
                open=float(r.get('open') or 0), high=float(r.get('high') or 0),
                low=float(r.get('low') or 0), close=float(r.get('close') or 0),
                volume=float(r.get('volume') or 0), amount=float(r.get('amount') or 0)))
        doc = dict(ok=True, provider='akshare:sina', code=str(code), symbol=sym,
                   fetched_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                   rows=rows)
        if ingest:
            conn = lake.connect()
            try:
                lake.upsert_bars(conn, code, rows, source='akshare:sina')
                conn.commit()
                doc['ingested'] = len(rows)
                lake.write_status(conn)
            finally:
                conn.close()
        doc['cache'] = _cache('etf_hist_%s' % sym, doc)
        return doc
    except Exception as exc:
        return dict(ok=False, code=str(code),
                    reason='%s: %s' % (type(exc).__name__, exc))


def index_spot() -> dict:
    if not _has_akshare():
        return dict(ok=False, reason='未安装 akshare')
    try:
        import akshare as ak
        df = ak.stock_zh_index_spot_sina()
        rows = []
        for _, r in df.iterrows():
            rows.append(dict(
                code=str(r.get('代码') or ''), name=str(r.get('名称') or ''),
                last=float(r.get('最新价') or 0),
                change_pct=float(r.get('涨跌幅') or 0),
                volume=float(r.get('成交量') or 0)))
        doc = dict(ok=True, provider='akshare:sina', count=len(rows), rows=rows,
                   fetched_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        doc['cache'] = _cache('index_spot', doc)
        return doc
    except Exception as exc:
        return dict(ok=False, reason='%s: %s' % (type(exc).__name__, exc))
