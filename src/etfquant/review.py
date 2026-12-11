# -*- coding: utf-8 -*-
"""V3 复盘中心：把数据湖里的计划历史/研究运行/报告/调度整理成复盘数据。

输出 data/lake/review.json，供研究工作台展示；不生成交易。
"""
from __future__ import annotations

import json
import os
from datetime import datetime

from . import lake


def build() -> dict:
    conn = lake.connect()
    try:
        plans = []
        try:
            for row in conn.execute(
                    'SELECT run_id,data_date,run_date,status,cash_target_weight,'
                    'targets_json,orders_json,recorded_at FROM plan_history '
                    'ORDER BY recorded_at DESC LIMIT 20'):
                plans.append(dict(
                    run_id=row[0], data_date=row[1], run_date=row[2],
                    status=row[3], cash_target_weight=row[4],
                    targets=json.loads(row[5] or '[]'),
                    orders=json.loads(row[6] or '[]'),
                    recorded_at=row[7]))
        except Exception:
            pass
        runs = []
        try:
            for row in conn.execute(
                    'SELECT run_id,data_date,trade_date,status,provider '
                    'FROM research_run ORDER BY data_date DESC LIMIT 20'):
                runs.append(dict(run_id=row[0], data_date=row[1], trade_date=row[2],
                                 status=row[3], provider=row[4]))
        except Exception:
            pass
        reports = []
        try:
            for row in conn.execute(
                    'SELECT report_id,trade_date,status,title,path FROM report '
                    'ORDER BY trade_date DESC LIMIT 20'):
                reports.append(dict(report_id=row[0], trade_date=row[1],
                                    status=row[2], title=row[3], path=row[4]))
        except Exception:
            pass
        schedule = []
        try:
            for row in conn.execute(
                    'SELECT stage,started_at,ended_at,status FROM schedule_run '
                    'ORDER BY id DESC LIMIT 30'):
                schedule.append(dict(stage=row[0], started_at=row[1],
                                     ended_at=row[2], status=row[3]))
        except Exception:
            pass
        status_count = {}
        for r in runs:
            status_count[r['status']] = status_count.get(r['status'], 0) + 1
        action_count = {}
        for p in plans:
            for o in p.get('orders') or []:
                action_count[o.get('side') or '—'] = \
                    action_count.get(o.get('side') or '—', 0) + 1
        out = dict(generated_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                   plans=plans, runs=runs, reports=reports, schedule=schedule,
                   status_count=status_count, action_count=action_count,
                   note='计划/运行复盘，不是成交回报；执行与否需结合次日行情')
        os.makedirs(lake.LAKE, exist_ok=True)
        path = os.path.join(lake.LAKE, 'review.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        return out
    finally:
        conn.close()


def load() -> dict:
    path = os.path.join(lake.LAKE, 'review.json')
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return dict(generated_at=None, plans=[], runs=[], reports=[], schedule=[],
                    status_count={}, action_count={}, note='尚未生成复盘')
