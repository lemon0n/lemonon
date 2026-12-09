# -*- coding: utf-8 -*-
"""计划 vs 纸面成交/持仓：成交率、滑点、权重漂移。"""
from __future__ import annotations

import json
import os

from . import db


def _load(path: str, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def review(run_dir: str, db_path: str | None = None) -> dict:
    plan = _load(os.path.join(run_dir, '06_final_plan.json'), {})
    orders_doc = _load(os.path.join(run_dir, 'orders.json'), {})
    plan_orders = plan.get('orders') or orders_doc.get('orders') or []
    proposal = plan.get('model_proposal') or {}
    trades = proposal.get('trades') or []
    run_id = os.path.basename(str(run_dir).rstrip('\\/'))

    conn = db.connect(db_path)
    try:
        acc = conn.execute('SELECT * FROM paper_account WHERE id = 1').fetchone()
        rows = conn.execute('SELECT * FROM paper_positions').fetchall()
        fills = conn.execute('SELECT * FROM paper_orders WHERE run_id = ? ORDER BY id',
                             (run_id,)).fetchall()
    finally:
        conn.close()

    cash = float(acc['cash']) if acc else 0.0
    holdings = {str(r['symbol']): r for r in rows}
    mv = sum(float(r['shares']) * float(r['last_price'] or 0) for r in rows)
    nav = cash + mv
    weights = ({k: (float(v['shares']) * float(v['last_price'] or 0) / nav)
                for k, v in holdings.items()} if nav > 0 else {})

    targets = []
    for t in trades:
        code = str(t.get('symbol') or '')
        target = float(t.get('target_weight') or 0)
        current = float(weights.get(code) or 0)
        targets.append(dict(symbol=code, action=t.get('action'),
                            target_weight=round(target, 4),
                            paper_weight=round(current, 4),
                            drift=round(current - target, 4)))

    planned = [o for o in plan_orders if str(o.get('status') or 'DRAFT') == 'DRAFT']
    filled = [o for o in fills if str(o.get('status')) in ('FILLED', 'PARTIAL')]
    fill_rate = (len(filled) / len(planned)) if planned else None
    return dict(run_id=run_id, nav=round(nav, 2), cash=round(cash, 2),
                market_value=round(mv, 2),
                fill_rate=(round(fill_rate, 4) if fill_rate is not None else None),
                planned_orders=len(planned), filled_orders=len(filled),
                targets=targets,
                fills=[dict(symbol=f['symbol'], side=f['side'], quantity=f['quantity'],
                            price=f['price'], fee=f['fee'], status=f['status'])
                       for f in fills])
