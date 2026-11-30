# -*- coding: utf-8 -*-
"""计划历史（复盘对照）：每次 finish 追加一条，只存权重/方向，不存金额。

文件：data/plan_history.jsonl（本地数据，已 gitignore）
用途：页面「复盘对照」展示 上次目标 → 当前权重 → 今日目标 → 漂移 + 可执行性核对。
注意：这是计划，不是成交回报；页面对此有明确标注。
"""
from __future__ import annotations

import datetime
import json
import os

from .. import config

ROOT = config.ROOT
PATH = os.path.join(ROOT, 'data', 'plan_history.jsonl')
MAX_RECORDS = 20


def _now(now=None):
    if now is not None:
        return now
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo('Asia/Shanghai'))
    except Exception:
        return datetime.datetime.now()


def _f(v):
    try:
        return round(float(v), 4)
    except (TypeError, ValueError):
        return None


def _read():
    out = []
    try:
        with open(PATH, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    return out


def append(final, context, *, run_id: str, trade_date: str,
           now=None, publishable: bool = True, run_dir: str | None = None):
    """把本轮计划写入历史；同一 run_id 覆盖（重复 finish 不重复记录）。

    只记录真实 data/runs 下的运行，避免测试/演示目录污染历史。
    """
    if not publishable:
        return None
    if run_dir:
        real = os.path.realpath(run_dir)
        base = os.path.realpath(os.path.join(ROOT, 'data', 'runs'))
        if not (real == base or real.startswith(base + os.sep)):
            return None
    meta = (context or {}).get('meta') or {}
    proposal = getattr(final, 'model_proposal', None)
    targets, cash_target = [], None
    if proposal is not None:
        cash_target = _f(getattr(proposal, 'cash_target_weight', None))
        for t in (getattr(proposal, 'trades', None) or []):
            action = getattr(t, 'action', None)
            targets.append(dict(
                code=str(getattr(t, 'code', None) or getattr(t, 'symbol', '') or ''),
                name=getattr(t, 'name', None),
                action=(getattr(action, 'value', None) or str(action or '')),
                current_weight=_f(getattr(t, 'current_weight', None)),
                target_weight=_f(getattr(t, 'target_weight', None))))
    orders = []
    for o in (getattr(final, 'orders', None) or []):
        orders.append(dict(code=str(getattr(o, 'symbol', '') or ''),
                           side=getattr(o, 'side', None),
                           status=getattr(o, 'status', None),
                           target_weight=_f(getattr(o, 'target_weight', None)),
                           note=getattr(o, 'note', None)))
    rec = dict(
        run_id=run_id,
        data_date=str(meta.get('data_date') or trade_date),
        run_date=str(meta.get('run_date') or ''),
        expected_data_date=meta.get('expected_data_date'),
        status=getattr(final, 'status', None),
        as_of=str(getattr(final, 'as_of', '') or ''),
        recorded_at=_now(now).strftime('%Y-%m-%d %H:%M:%S'),
        cash_target_weight=cash_target,
        targets=targets,
        orders=orders,
        note='计划快照，不是成交回报；执行与否需结合权重漂移与次日行情核对')
    records = [r for r in _read() if r.get('run_id') != run_id]
    records.append(rec)
    records = records[-MAX_RECORDS:]
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    os.replace(tmp, PATH)
    return rec


def recent(n: int = 10):
    """最近 n 条，新的在前。"""
    return list(reversed(_read()))[:max(0, int(n))]
