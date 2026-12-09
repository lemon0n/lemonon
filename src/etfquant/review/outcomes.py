# -*- coding: utf-8 -*-
"""复盘一次运行：计算计划后的 1/5/20 日收益、超额与方向命中率。

边界：
  · 只读取本次运行的 context/final_plan，不重新生成建议；
  · 行情由 loader 读取；取不到就标记缺失，不编造收益；
  · 观点回填只做“清仓/目标归零 → CLOSED”，其余标记 reviewed。
"""
from __future__ import annotations

import json
import os
from datetime import datetime

TRADING_ACTIONS = {'BUY', 'ADD', 'SELL', 'REDUCE', 'EXIT'}


def _load(path: str) -> dict:
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def _returns_after(df, base_date: str, horizons=(1, 5, 20)) -> dict:
    """从 base_date 收盘起算，未来第 n 个交易日收益。"""
    if df is None or len(df) == 0:
        return {}
    try:
        d = df.copy()
        d['date'] = d['date'].astype(str).str[:10]
        d = d.sort_values('date')
        idx = d.index[d['date'] <= base_date]
        if len(idx) == 0:
            return {}
        pos = d.index.get_loc(idx[-1])
        base = float(d['close'].iloc[pos])
        out = {}
        for n in horizons:
            j = pos + n
            if j < len(d) and base:
                out[n] = float(d['close'].iloc[j]) / base - 1.0
        return out
    except Exception:
        return {}


def _action_hit(action: str, ret: float | None) -> bool | None:
    if ret is None or action not in TRADING_ACTIONS:
        return None
    if action in ('BUY', 'ADD'):
        return ret > 0
    return ret < 0


def review_run(run_dir: str, *, db_path: str | None = None,
               bars_loader=None) -> dict:
    if bars_loader is None:
        from ..datasource import loader
        bars_loader = loader.daily
    context = _load(os.path.join(run_dir, 'context.json'))
    plan = _load(os.path.join(run_dir, '06_final_plan.json'))
    data_date = str((context.get('meta') or {}).get('data_date') or
                    plan.get('trade_date') or '')
    proposal = plan.get('model_proposal') or {}
    trades = proposal.get('trades') or []

    bench = None
    try:
        bench = bars_loader('000300')
    except Exception:
        bench = None
    bench_ret = _returns_after(bench, data_date) if bench is not None else {}

    rows, hits, misses = [], 0, 0
    for t in trades:
        code = str(t.get('symbol') or '')
        action = str(t.get('action') or '')
        try:
            df = bars_loader(code)
        except Exception:
            df = None
        rets = _returns_after(df, data_date) if df is not None else {}
        hit = _action_hit(action, rets.get(1))
        if hit is True:
            hits += 1
        elif hit is False:
            misses += 1
        rows.append(dict(symbol=code, action=action,
                         target_weight=t.get('target_weight'),
                         ret_1d=rets.get(1), ret_5d=rets.get(5),
                         ret_20d=rets.get(20),
                         bench_1d=bench_ret.get(1),
                         excess_1d=(rets.get(1) - bench_ret[1])
                         if rets.get(1) is not None and bench_ret.get(1) is not None else None,
                         hit=hit))

    # 观点回填：清仓/目标归零的 thesis 关闭，其余标记 reviewed。
    closed = reviewed = 0
    try:
        from ..llm import memory
        active = memory.active_theses(path=db_path) if db_path else memory.active_theses()
        close_ids, keep_ids = [], []
        by_symbol = {r['symbol']: r for r in rows}
        for th in active:
            sym = str(th.get('symbol') or '')
            row = by_symbol.get(sym)
            if row and (row['action'] in ('EXIT', 'CLEAR') or
                        (row.get('target_weight') is not None and
                         float(row['target_weight']) <= 1e-9)):
                close_ids.append(th['thesis_id'])
            else:
                keep_ids.append(th['thesis_id'])
        if close_ids:
            closed = memory.close_theses(close_ids, data_date, reason='CLEARED',
                                         outcome='计划清仓', path=db_path) if db_path \
                else memory.close_theses(close_ids, data_date, reason='CLEARED',
                                         outcome='计划清仓')
        if keep_ids:
            reviewed = memory.mark_reviewed(keep_ids, data_date, path=db_path) if db_path \
                else memory.mark_reviewed(keep_ids, data_date)
    except Exception:
        pass

    total = hits + misses
    out = dict(run_id=os.path.basename(str(run_dir).rstrip('/\\')),
               data_date=data_date, generated_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
               hit_rate=(round(hits / total, 4) if total else None),
               hits=hits, misses=misses, closed_theses=closed, reviewed_theses=reviewed,
               rows=rows)
    with open(os.path.join(run_dir, 'review.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    with open(os.path.join(run_dir, 'review.md'), 'w', encoding='utf-8') as f:
        f.write('# 运行复盘 · %s\n\n' % data_date)
        f.write('- 方向命中：%s（%d 命中 / %d 未命中）\n' % (
            '—' if out['hit_rate'] is None else '%.1f%%' % (out['hit_rate'] * 100),
            hits, misses))
        f.write('- 关闭观点：%d；标记复核：%d\n\n' % (closed, reviewed))
        f.write('| 代码 | 动作 | 1 日 | 5 日 | 20 日 | 超额(1日) | 命中 |\n')
        f.write('|---|---|---:|---:|---:|---:|---|\n')
        for r in rows:
            def p(v):
                return '—' if v is None else '%+.2f%%' % (v * 100)
            f.write('| %s | %s | %s | %s | %s | %s | %s |\n' % (
                r['symbol'], r['action'], p(r['ret_1d']), p(r['ret_5d']),
                p(r['ret_20d']), p(r['excess_1d']),
                '—' if r['hit'] is None else ('是' if r['hit'] else '否')))
    return out
