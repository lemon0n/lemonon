# -*- coding: utf-8 -*-
"""国家队重点 ETF 实时监控（复刻 etf-panda 信号口径）。

数据链：
  · 实时价/成交额/外盘/内盘/份额：腾讯 qt.gtimg.cn（主）/ 东财 push2（副，P1 后补）
  · 20 日均额：本地累积（首次用 etf-panda 基线），每天把当日成交额写入历史
  · 汇金持仓：2025 年报固定历史标签，页面必须标注“非当前持仓”

产物：data/live/national_etf.json
       data/live/national_etf_history.json（按 code/date 累积成交额，供 20 日均额与 spark）
"""
from __future__ import annotations

import datetime
import json
import os

import requests
import yaml

from ... import config

ROOT = config.ROOT
LIVE = os.path.join(ROOT, 'data', 'live')
OUT = os.path.join(LIVE, 'national_etf.json')
HIST = os.path.join(LIVE, 'national_etf_history.json')
CFG = os.path.join(ROOT, 'config', 'national', 'national_etf.yaml')

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                    '(KHTML, like Gecko) Chrome/120.0 Safari/537.36'}
LOT = 100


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
    if hm < 9 * 60 + 15:
        return '盘前'
    if hm < 9 * 60 + 30:
        return '集合竞价'
    if hm <= 11 * 60 + 30:
        return '盘中'
    if hm < 13 * 60:
        return '午间休市'
    if hm <= 15 * 60:
        return '盘中'
    return '盘后'


def _done_ratio(now):
    """交易进度：9:30-11:30 + 13:00-15:00 共 240 分钟。"""
    if now.weekday() >= 5:
        return 1.0
    hm = now.hour * 60 + now.minute
    if hm < 9 * 60 + 30:
        return 0.0
    if hm <= 11 * 60 + 30:
        return max(0.0, (hm - 9 * 60 - 30) / 240.0)
    if hm < 13 * 60:
        return 120 / 240.0
    if hm <= 15 * 60:
        return min(1.0, (120 + (hm - 13 * 60)) / 240.0)
    return 1.0


def load_config():
    with open(CFG, encoding='utf-8') as f:
        return yaml.safe_load(f) or {}


def _load_hist():
    try:
        with open(HIST, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_json(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _wj_seed_hist():
    """用 wj 种子里的 21 日成交额作为初始 spark / 均值基线（只对上交所标的）。"""
    out = {}
    path = os.path.join(ROOT, 'config', 'national', 'wj_seed.json')
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return out
    for key, item in (doc.get('etfs') or {}).items():
        code = str(key).split('.')[0]
        turnover = item.get('turnover') or {}
        rows = []
        for day in sorted(turnover):
            try:
                rows.append(dict(day=day, amount_yi=round(float(turnover[day]) / 1e8, 2)))
            except (TypeError, ValueError):
                continue
        if rows:
            out[code] = rows[-30:]
    return out


def fetch_quotes(funds):
    """腾讯批量行情：价格/涨跌/成交额(万)/外盘/内盘/份额/时间。"""
    out = {}
    codes = [str(f['tcode']) for f in funds]
    for i in range(0, len(codes), 60):
        chunk = codes[i:i + 60]
        try:
            r = requests.get('https://qt.gtimg.cn/q=' + ','.join(chunk),
                             headers=UA, timeout=10)
            r.encoding = 'gbk'
        except Exception as exc:
            continue
        for seg in r.text.split(';'):
            if '="' not in seg:
                continue
            body = seg.split('="', 1)[1].rstrip('"').split('~')
            if len(body) < 80:
                continue
            code = str(body[2])[-6:]
            try:
                price = float(body[3])
                prev_close = float(body[4]) if body[4] else 0.0
                pct = float(body[32])
                amount_wan = float(body[37]) if body[37] else 0.0
                outer = float(body[7]) if body[7] else 0.0
                inner = float(body[8]) if body[8] else 0.0
                shares = float(body[72]) if body[72] else 0.0
            except (TypeError, ValueError):
                continue
            if price <= 0:
                continue
            ts = str(body[30] or '')
            quote_date = '%s-%s-%s' % (ts[0:4], ts[4:6], ts[6:8]) if len(ts) >= 8 else ''
            if abs(pct) < 1e-6 and prev_close > 0:
                pct = (price / prev_close - 1) * 100
            out[code] = dict(price=round(price, 3), pct=round(pct, 2),
                             prev_close=round(prev_close, 3),
                             amount_yi=round(amount_wan / 1e4, 2),
                             outer=outer, inner=inner,
                             shares_yi=round(shares / 1e8, 2),
                             ts=ts, quote_date=quote_date)
    return out



SINA_KLINE = ('https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/'
              'CN_MarketData.getKLineData')


def _prev_session_info(tcode):
    """上一交易日：收盘、前收、成交量 → 估算成交额（仅盘前使用）。"""
    try:
        r = requests.get(SINA_KLINE, headers=dict(UA, Referer='https://finance.sina.com.cn'),
                         params={'symbol': tcode, 'scale': 240, 'ma': 'no',
                                 'datalen': 3}, timeout=8)
        rows = r.json()
    except Exception:
        return None
    if not isinstance(rows, list) or len(rows) < 2:
        return None
    try:
        last = float(rows[-1]['close'])
        prev = float(rows[-2]['close'])
        vol = float(rows[-1].get('volume') or 0)
    except (KeyError, TypeError, ValueError):
        return None
    if last <= 0 or prev <= 0:
        return None
    return dict(date=str(rows[-1].get('day') or '')[:10],
                close=round(last, 3),
                pct=round((last / prev - 1) * 100, 2),
                amount_yi=round(vol * last / 1e8, 2))



def _em_quotes(funds):
    """东财 ulist 副通道：价格/涨跌/成交额；外盘内盘/份额暂缺。"""
    secids = []
    for f in funds:
        code = str(f['code'])
        secids.append(('1.' if code[0] in '56' else '0.') + code)
    out = {}
    url = ('https://push2.eastmoney.com/api/qt/ulist.np/get'
           '?fltt=2&invt=2&fields=f2,f3,f5,f6,f12,f13,f14,f18&secids='
           + ','.join(secids))
    try:
        r = requests.get(url, headers=dict(UA, Referer='https://quote.eastmoney.com/'),
                         timeout=10)
        diff = ((r.json().get('data') or {}).get('diff') or [])
        items = diff if isinstance(diff, list) else list(diff.values())
    except Exception:
        return out
    for it in items:
        code = str(it.get('f12') or '')[-6:]
        try:
            price = float(it.get('f2'))
            pct = float(it.get('f3'))
            amount = float(it.get('f6')) / 1e8
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        out[code] = dict(price=round(price, 3), pct=round(pct, 2),
                         amount_yi=round(amount, 2), outer=0.0, inner=0.0,
                         shares_yi=None, ts='', quote_date='', em_fallback=True)
    return out


def build():
    now = _now_bj()
    cfg = load_config() or {}
    funds = cfg.get('funds') or []
    quotes = fetch_quotes(funds)
    if len(quotes) < len(funds):
        for code, q in _em_quotes(funds).items():
            quotes.setdefault(code, q)
    seed_hist = _wj_seed_hist()
    hist = _load_hist()
    baseline_date = str(cfg.get('baseline_date') or '')
    done = _done_ratio(now)
    rows = []
    for f in funds:
        code = str(f['code'])
        q = dict(quotes.get(code) or {})
        if now.weekday() < 5 and (now.hour * 60 + now.minute) < 9 * 60 + 30:
            info = _prev_session_info(str(f.get('tcode') or ''))
            if info:
                q.update(price=info['close'], pct=info['pct'],
                         amount_yi=info['amount_yi'], quote_date=info['date'],
                         prev_session=True)
        amount = float(q.get('amount_yi') or 0.0)
        series = list(hist.get(code) or seed_hist.get(code) or [])
        # 成交额写入历史（盘前用上一交易日日期，避免把旧数据写到今天）
        hist_day = str(q.get('quote_date') or now.strftime('%Y-%m-%d'))[:10]
        if amount > 0:
            series = [x for x in series if x.get('day') != hist_day]
            series.append(dict(day=hist_day, amount_yi=round(amount, 2)))
            series = sorted(series, key=lambda x: x.get('day') or '')[-40:]
        amount_basis = ('prev_session:%s' % hist_day
                        if q.get('prev_session') else ('today' if amount > 0 else None))
        base20 = None
        if len(series) >= 20:
            base20 = round(sum(float(x['amount_yi']) for x in series[-20:]) / 20, 2)
        if base20 is None:
            base20 = f.get('avg20_seed')
        ratio = None
        if base20 and done >= 0.05 and amount > 0:
            ratio = round(amount / (float(base20) * done), 2)
        net = None
        if q and (q.get('outer') or 0) + (q.get('inner') or 0) > 0:
            net = round((q['outer'] - q['inner']) / (q['outer'] + q['inner'])
                        * amount, 2)
        signal = '—'
        if ratio is not None:
            if ratio >= 1.8 and (net or 0) > 0:
                signal = '强信号'
            elif ratio >= 1.3 and (net or 0) > 0:
                signal = '有迹象'
            elif ratio >= 1.8:
                signal = '放量但方向不对'
            elif ratio >= 1.3:
                signal = '活跃但证据不足'
            else:
                signal = '未放量'
        rows.append(dict(
            code=code, name=f.get('name'), index=f.get('index'),
            group=f.get('group'), huijin_yi=f.get('huijin_yi'),
            price=q.get('price'), pct=q.get('pct'),
            amount_yi=amount if amount > 0 else None,
            amount_basis=amount_basis,
            base20_yi=base20, ratio=ratio, net_yi=net, signal=signal,
            shares_yi=q.get('shares_yi'), ts=q.get('ts'),
            quote_date=q.get('quote_date'), hist=series[-30:]))
        if series:
            hist[code] = series[-40:]
    # 池合计
    total = sum(float(r['amount_yi'] or 0) for r in rows)
    base_total = sum(float(r['base20_yi'] or 0) for r in rows)
    surge = sum(1 for r in rows if (r['ratio'] or 0) >= 1.8)
    net_total = round(sum(float(r['net_yi'] or 0) for r in rows), 2)
    ratio_all = round(total / (base_total * done), 2) if base_total and done >= 0.05 else None
    verdict = '未到判定时点'
    if ratio_all is None:
        verdict_reason = ('20 日均额缺失，无法计算放量倍数' if not base_total
                          else '成交进度 %.1f%%，不足 5%%，暂不计算放量倍数' % (done * 100))
    else:
        if ratio_all >= 1.8 and net_total > 0:
            verdict = '强信号'
        elif ratio_all >= 1.3 and net_total > 0:
            verdict = '有迹象'
        elif ratio_all >= 1.8:
            verdict = '放量但方向不对'
        elif ratio_all >= 1.3:
            verdict = '活跃但证据不足'
        else:
            verdict = '未放量'
        verdict_reason = '放量 %.2f×，主动净买入 %+.2f 亿' % (ratio_all, net_total)
    doc = dict(
        schema=1,
        fetched_at=now.strftime('%Y-%m-%d %H:%M:%S'),
        data_date=now.strftime('%Y-%m-%d'),
        phase=_phase(now),
        quote_date=(next((r.get('quote_date') for r in rows if r.get('quote_date')), None)),
        done_ratio=round(done, 3),
        baseline_date=baseline_date,
        source='腾讯实时行情（主）；20日均额=本地累积/wj种子；汇金=2025年报固定标签',
        note=('主动净买入=(外盘-内盘)/(外盘+内盘)×成交额，是二级市场替代指标，'
              '不是申赎/官方资金；汇金持仓为停止披露前的历史标签；量价推测仅供参考'),
        totals=dict(amount_yi=round(total, 2), base20_yi=round(base_total, 2),
                    ratio=ratio_all, net_yi=net_total, surge=surge,
                    count=len(rows), verdict=verdict,
                    verdict_reason=verdict_reason),
        funds=rows,
        errors=[] if quotes else ['腾讯实时行情失败，本表无数据'],
    )
    _save_json(OUT, doc)
    _save_json(HIST, hist)
    if not quotes:
        return 1
    print('国家队重点ETF：%d 只，成交 %.1f 亿，放量倍数 %s，净买入 %s 亿，结论 %s'
          % (len(rows), total, ratio_all, net_total, verdict))
    return 0


def main(argv=None):
    try:
        return build()
    except Exception as exc:
        print('国家队重点ETF抓取失败：%s: %s' % (type(exc).__name__, exc))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
