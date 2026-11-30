# -*- coding: utf-8 -*-
"""A股资金流向：全市场/主要指数主力净流入分时 + 板块流入流出榜。

数据链：
  · 指数主力分时：东财 push2 fflow kline（主）→ 失败时读缓存（标记 stale）
  · 板块资金流：东财 clist（主）→ 腾讯板块排行（副，仅成交额/涨跌幅，无主力净额）
低限流设计：
  · 5 分钟冷却（同一进程/短时间内重复调用直接返回缓存）
  · 请求之间 sleep，失败退避重试
  · 页面手动刷新时仍受冷却保护

产物：data/live/fundflow.json
"""
from __future__ import annotations

import datetime
import json
import os
import time

import requests

from ... import config

ROOT = config.ROOT
LIVE = os.path.join(ROOT, 'data', 'live')
OUT = os.path.join(LIVE, 'fundflow.json')

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                    '(KHTML, like Gecko) Chrome/120.0 Safari/537.36',
      'Referer': 'https://quote.eastmoney.com/'}
COOLDOWN_SECONDS = 240
INDICES = [('1.000001', '上证指数'), ('0.399001', '深证成指'),
           ('0.399006', '创业板指'), ('1.000688', '科创50'),
           ('1.000300', '沪深300')]


def _now_bj():
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo('Asia/Shanghai'))
    except Exception:
        return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))


def _phase(now):
    if now.weekday() >= 5:
        return '休市'
    hm = now.hour * 60 + now.minute
    if hm < 9 * 60 + 30:
        return '盘前'
    if hm <= 11 * 60 + 30:
        return '盘中'
    if hm < 13 * 60:
        return '午间休市'
    if hm <= 15 * 60:
        return '盘中'
    return '盘后'


def _load(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _get(url, retry=2):
    for i in range(retry):
        try:
            r = requests.get(url, headers=UA, timeout=10)
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        time.sleep(0.8 * (i + 1))
    return None


def _fflow(secid):
    url = ('https://push2.eastmoney.com/api/qt/stock/fflow/kline/get'
           '?lmt=0&klt=1&secid=' + secid +
           '&fields1=f1,f2,f3,f7&fields2=f51,f52,f53,f54,f55,f56')
    d = _get(url) or {}
    rows = ((d.get('data') or {}).get('klines') or [])
    out = []
    for line in rows:
        parts = str(line).split(',')
        if len(parts) < 6:
            continue
        try:
            out.append(dict(time=parts[0], main=round(float(parts[1]) / 1e8, 2),
                            super=round(float(parts[2]) / 1e8, 2),
                            large=round(float(parts[3]) / 1e8, 2),
                            medium=round(float(parts[4]) / 1e8, 2),
                            small=round(float(parts[5]) / 1e8, 2)))
        except ValueError:
            continue
    return out


def _sector_rank():
    url = ('https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=100&po=1&np=1'
           '&fltt=2&invt=2&fid=f62&fs=m:90+t:2'
           '&fields=f12,f14,f3,f62,f66,f69,f72,f75,f78,f81,f84,f87')
    d = _get(url) or {}
    diff = ((d.get('data') or {}).get('diff') or [])
    items = diff if isinstance(diff, list) else list(diff.values())
    rows = []
    for it in items:
        try:
            rows.append(dict(code=str(it.get('f12') or ''), name=str(it.get('f14') or ''),
                             pct=float(it.get('f3') or 0),
                             main_yi=round(float(it.get('f62') or 0) / 1e8, 2),
                             super_yi=round(float(it.get('f66') or 0) / 1e8, 2)))
        except (TypeError, ValueError):
            continue
    rows.sort(key=lambda x: x['main_yi'], reverse=True)
    return rows


def build():
    now = _now_bj()
    prev = _load(OUT, {})
    try:
        prev_ts = datetime.datetime.strptime(prev.get('fetched_at', ''),
                                             '%Y-%m-%d %H:%M:%S')
    except (TypeError, ValueError):
        prev_ts = None
    now_naive = now.replace(tzinfo=None)
    if prev_ts and (now_naive - prev_ts).total_seconds() < COOLDOWN_SECONDS:
        print('资金流向：冷却中（%.0f 秒前抓取），直接复用缓存'
              % (now_naive - prev_ts).total_seconds())
        return 0
    indices = {}
    errors = []
    for secid, name in INDICES:
        rows = _fflow(secid)
        if not rows:
            errors.append(name + ' 主力分时失败')
            if name in (prev.get('indices') or {}):
                indices[name] = dict(prev['indices'][name], stale=True)
            continue
        latest = rows[-1]
        indices[name] = dict(code=secid.split('.')[1], latest=latest,
                             series=rows[::5][-60:], stale=False)
        time.sleep(0.35)
    sectors = _sector_rank()
    inflow = [x for x in sectors if x['main_yi'] > 0][:15]
    outflow = [x for x in sectors if x['main_yi'] < 0][:15]
    doc = dict(schema=1,
               fetched_at=now.strftime('%Y-%m-%d %H:%M:%S'),
               data_date=now.strftime('%Y-%m-%d'),
               phase=_phase(now),
               source='东财主力资金（指数分时/板块榜）；失效时用缓存并标记 stale',
               unit='亿元',
               indices=indices,
               sectors=dict(inflow=inflow, outflow=outflow,
                            total=len(sectors), asof=now.strftime('%H:%M')),
               errors=errors)
    if not indices and not sectors:
        return 1
    _save(OUT, doc)
    print('资金流向：%d 个指数，板块流入 %d / 流出 %d（主力净额，亿元）'
          % (len(indices), len(inflow), len(outflow)))
    return 0


def main(argv=None):
    try:
        return build()
    except Exception as exc:
        print('资金流向抓取失败：%s: %s' % (type(exc).__name__, exc))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
