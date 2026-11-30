# -*- coding: utf-8 -*-
"""大盘动态：指数分时、两市成交额（今日/昨日同时点/预估）、涨停/炸板/跌停。

数据链：
  · 指数点位/成交额：腾讯 qt.gtimg.cn（主），腾讯分时备用域名
  · 指数分时：腾讯 minute（proxy.finance.qq.com 优先）
  · 涨停/炸板/跌停家数：东财涨停池（主）

产物：data/live/market_pulse.json
      data/live/market_pulse_history.json（按日期保存沪深合计分时成交额，用于昨日同时点）
"""
from __future__ import annotations

import datetime
import json
import os

import requests

from ... import config

ROOT = config.ROOT
LIVE = os.path.join(ROOT, 'data', 'live')
OUT = os.path.join(LIVE, 'market_pulse.json')
HIST = os.path.join(LIVE, 'market_pulse_history.json')

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                    '(KHTML, like Gecko) Chrome/120.0 Safari/537.36'}
MINUTE_HOSTS = ['https://proxy.finance.qq.com/ifzqgtimg',
                'https://ifzq.gtimg.cn',
                'https://web.ifzq.gtimg.cn']
INDICES = [
    ('sh000001', '上证指数'), ('sz399001', '深证成指'),
    ('sz399006', '创业板指'), ('sh000688', '科创50'),
    ('sh000300', '沪深300'), ('sz399905', '中证500'),
]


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


def _done(now):
    if now.weekday() >= 5:
        return 1.0
    hm = now.hour * 60 + now.minute
    if hm < 9 * 60 + 30:
        return 0.0
    if hm <= 11 * 60 + 30:
        return max(0.0, (hm - 9 * 60 - 30) / 240.0)
    if hm < 13 * 60:
        return 0.5
    if hm <= 15 * 60:
        return min(1.0, (120 + (hm - 13 * 60)) / 240.0)
    return 1.0


def _load_json(path, default):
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


def fetch_quotes():
    out = {}
    try:
        r = requests.get('https://qt.gtimg.cn/q=' + ','.join(s for s, _ in INDICES),
                         headers=UA, timeout=10)
        r.encoding = 'gbk'
    except Exception:
        return out
    for seg in r.text.split(';'):
        if '="' not in seg:
            continue
        b = seg.split('="', 1)[1].rstrip('"').split('~')
        if len(b) < 40:
            continue
        code = str(b[2])
        try:
            out[code] = dict(price=float(b[3]), prev=float(b[4]),
                             pct=float(b[32]), amount_wan=float(b[37] or 0),
                             ts=str(b[30] or ''))
        except (TypeError, ValueError):
            continue
    return out


def fetch_minute(symbol):
    for host in MINUTE_HOSTS:
        try:
            js = requests.get(host + '/appstock/app/minute/query?code=' + symbol,
                              headers=UA, timeout=8).json()
            node = list((js.get('data') or {}).values())[0] if js.get('data') else {}
            rows = ((node.get('data') or {}).get('data')) or []
            if not rows:
                continue
            out = []
            for line in rows:
                parts = str(line).split()
                if len(parts) < 4:
                    continue
                hm = parts[0][:2] + ':' + parts[0][2:4]
                try:
                    out.append([hm, round(float(parts[1]), 2),
                                round(float(parts[3]) / 1e8, 2)])
                except ValueError:
                    continue
            if out:
                return out
        except Exception:
            continue
    return []


def _em_pool(kind, date_code):
    """东财涨停池 / 炸板池 / 跌停池家数。"""
    urls = {
        'zt': ('https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989'
               '&dpt=wz.ztzt&Pageindex=0&pagesize=1&sort=fbt%3Aasc&date=' + date_code),
        'zb': ('https://push2ex.eastmoney.com/getTopicZBPool?ut=7eea3edcaed734bea9cbfc24409ed989'
               '&dpt=wz.ztzt&Pageindex=0&pagesize=1&sort=fbt%3Aasc&date=' + date_code),
        'dt': ('https://push2ex.eastmoney.com/getTopicDTPool?ut=7eea3edcaed734bea9cbfc24409ed989'
               '&dpt=wz.ztzt&Pageindex=0&pagesize=1&sort=fund%3Aasc&date=' + date_code),
    }
    try:
        d = requests.get(urls[kind], headers=dict(UA, Referer='https://quote.eastmoney.com/'),
                         timeout=8).json()
        data = d.get('data') or {}
        return int(data.get('total') or 0)
    except Exception:
        return None


def build():
    now = _now_bj()
    quotes = fetch_quotes()
    minute = {}
    for symbol, name in INDICES:
        rows = fetch_minute(symbol)
        if rows:
            minute[symbol] = rows[::5][-60:]          # 5 分钟粒度，控制页面体积
    # 两市成交额（沪 + 深）
    sh = quotes.get('000001') or {}
    sz = quotes.get('399001') or {}
    amount_today = round((float(sh.get('amount_wan') or 0)
                          + float(sz.get('amount_wan') or 0)) / 1e4, 2)
    done = _done(now)
    hist = _load_json(HIST, {})
    today_key = now.strftime('%Y-%m-%d')
    # 今日沪深合计分时
    series = {}
    for symbol in ('sh000001', 'sz399001'):
        for hm, price, amt in minute.get(symbol, []):
            series[hm] = round(series.get(hm, 0.0) + amt, 2)
    if series:
        hist[today_key] = series
        hist = dict(sorted(hist.items())[-30:])
        _save(HIST, hist)
    prev_same = None
    prev_date = None
    prev_days = [d for d in hist if d < today_key]
    if prev_days:
        prev_date = prev_days[-1]
        prev_map = hist[prev_date]
        cur_hm = now.strftime('%H:%M')
        candidates = [hm for hm in prev_map if hm <= cur_hm]
        if candidates:
            prev_same = prev_map[candidates[-1]]
    est = round(amount_today / done, 2) if done >= 0.1 else None
    date_code = now.strftime('%Y%m%d')
    limits = dict(zt=_em_pool('zt', date_code), zb=_em_pool('zb', date_code),
                  dt=_em_pool('dt', date_code))
    if limits.get('zt') is not None and limits.get('zb') is not None:
        total = (limits['zt'] or 0) + (limits['zb'] or 0)
        limits['seal'] = round(limits['zt'] / total * 100, 1) if total else None
    indices = []
    for symbol, name in INDICES:
        q = quotes.get(symbol[2:]) or {}
        if not q:
            continue
        indices.append(dict(code=symbol[2:], name=name, price=q['price'],
                            pct=q['pct'], amount_yi=round(q['amount_wan'] / 1e4, 2),
                            minute=minute.get(symbol, [])))
    doc = dict(schema=1,
               fetched_at=now.strftime('%Y-%m-%d %H:%M:%S'),
               data_date=today_key,
               phase=_phase(now),
               done_ratio=round(done, 3),
               source='腾讯指数行情/分时（主）；东财涨停池（家数）',
               indices=indices,
               amount=dict(today=amount_today, prev_same=prev_same,
                           prev_date=prev_date, est=est,
                           unit='亿元', note='预估=今日累计/交易进度，收盘后即为实际值'),
               limit=limits,
               errors=[] if quotes else ['腾讯指数行情失败，本块无数据'])
    _save(OUT, doc)
    print('大盘动态：%d 个指数，两市成交 %.0f 亿，涨停 %s/炸板 %s/跌停 %s'
          % (len(indices), amount_today, limits.get('zt'), limits.get('zb'), limits.get('dt')))
    return 0 if indices else 1


def main(argv=None):
    try:
        return build()
    except Exception as exc:
        print('大盘动态抓取失败：%s: %s' % (type(exc).__name__, exc))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
