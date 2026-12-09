# -*- coding: utf-8 -*-
"""纸面账户账本：复用现有持仓/现金，执行订单草案并记录净值。

边界：
  · 只做纸面成交，不接券商；
  · A 股 ETF：T+1、100 份整手、佣金 0.5bp/最低 ¥5、免印花税、滑点按配置；
  · 买入当日不可卖；下一交易日 `snapshot` 时解锁；
  · 成交价取订单 reference_price，不承诺真实成交。
"""
from __future__ import annotations

from datetime import datetime
from typing import Iterable

from .. import config
from . import db


def _now() -> str:
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _fee(value: float, cfg: dict) -> float:
    c = (cfg.get('risk') or {}).get('constraints') or {}
    rate = float(c.get('commission_bps', 0.5)) / 10000.0
    minimum = float(c.get('min_commission_cny', 5.0))
    return round(max(abs(value) * rate, minimum), 2) if value else 0.0


def _slip(cfg: dict) -> float:
    c = (cfg.get('risk') or {}).get('constraints') or {}
    return float(c.get('slippage_bps', 1.0)) / 10000.0


def _lot(cfg: dict) -> int:
    c = (cfg.get('risk') or {}).get('constraints') or {}
    return int(c.get('lot_size', 100))


def init_from_positions(port: dict, cfg: dict | None = None, *, date: str | None = None,
                        db_path: str | None = None, force: bool = False) -> dict:
    """用现有持仓/现金初始化纸面账户；已存在则默认不覆盖。"""
    cfg = cfg or config.cfg()
    date = date or datetime.now().strftime('%Y-%m-%d')
    conn = db.connect(db_path)
    try:
        exists = conn.execute('SELECT id FROM paper_account WHERE id = 1').fetchone()
        if exists and not force:
            return status(db_path=db_path)
        if exists and force:
            conn.execute('DELETE FROM paper_account')
            conn.execute('DELETE FROM paper_positions')
        cash = float(port.get('cash') or 0)
        initial = cash
        conn.execute('INSERT INTO paper_account (id, cash, initial_cash, updated_at) '
                     'VALUES (1,?,?,?)', (cash, initial, _now()))
        for row in port.get('rows') or []:
            shares = float(row.get('shares') or 0)
            if shares <= 0:
                continue
            conn.execute(
                'INSERT OR REPLACE INTO paper_positions '
                '(symbol, name, shares, available, cost, last_price, updated_at) '
                'VALUES (?,?,?,?,?,?,?)',
                (str(row.get('code')), row.get('name') or str(row.get('code')),
                 shares, shares, float(row.get('cost') or 0), None, _now()))
        conn.commit()
    finally:
        conn.close()
    return status(db_path=db_path)


def _position(conn, symbol: str):
    return conn.execute('SELECT * FROM paper_positions WHERE symbol = ?',
                        (symbol,)).fetchone()


def execute(orders: Iterable[dict], *, trade_date: str, run_id: str = '',
            cfg: dict | None = None, db_path: str | None = None) -> list[dict]:
    """执行订单草案；orders 每项需 symbol/side/quantity/reference_price/status。"""
    cfg = cfg or config.cfg()
    slip = _slip(cfg)
    conn = db.connect(db_path)
    results = []
    try:
        acc = conn.execute('SELECT * FROM paper_account WHERE id = 1').fetchone()
        if acc is None:
            raise ValueError('纸面账户未初始化：先运行 paper init')
        cash = float(acc['cash'])
        for o in orders:
            symbol = str(o.get('symbol') or o.get('code') or '')
            side = str(o.get('side') or '').upper()
            qty = float(o.get('quantity') or 0)
            price = float(o.get('reference_price') or 0)
            status = str(o.get('status') or 'DRAFT')
            if not symbol or qty <= 0 or price <= 0:
                continue
            if status != 'DRAFT':
                results.append(dict(symbol=symbol, side=side, quantity=qty,
                                    status='SKIPPED', reason='订单非 DRAFT'))
                continue
            pos = _position(conn, symbol)
            shares = float(pos['shares']) if pos else 0.0
            available = float(pos['available']) if pos else 0.0
            cost = float(pos['cost']) if pos else 0.0
            if side == 'BUY':
                fill = price * (1 + slip)
                fee = _fee(fill * qty, cfg)
                total = fill * qty + fee
                if total > cash + 1e-9:
                    results.append(dict(symbol=symbol, side=side, quantity=qty,
                                        status='SKIPPED', reason='现金不足'))
                    continue
                new_shares = shares + qty
                new_cost = ((cost * shares) + fill * qty) / new_shares if new_shares else 0.0
                conn.execute(
                    'INSERT OR REPLACE INTO paper_positions '
                    '(symbol, name, shares, available, cost, last_price, updated_at) '
                    'VALUES (?,?,?,?,?,?,?)',
                    (symbol, (pos['name'] if pos else symbol), new_shares,
                     available, new_cost, fill, _now()))
                cash -= total
                conn.execute('INSERT INTO paper_cash_ledger '
                             '(date,event,amount,note,created_at) VALUES (?,?,?,?,?)',
                             (trade_date, 'BUY', -total, symbol, _now()))
                result_status = 'FILLED'
            elif side == 'SELL':
                sell_qty = min(qty, available)
                if sell_qty <= 0:
                    results.append(dict(symbol=symbol, side=side, quantity=qty,
                                        status='SKIPPED', reason='T+1 可卖不足'))
                    continue
                fill = price * (1 - slip)
                fee = _fee(fill * sell_qty, cfg)
                proceeds = fill * sell_qty - fee
                cash += proceeds
                new_shares = shares - sell_qty
                conn.execute(
                    'UPDATE paper_positions SET shares=?, available=?, last_price=?, updated_at=? '
                    'WHERE symbol=?',
                    (new_shares, available - sell_qty, fill, _now(), symbol))
                conn.execute('INSERT INTO paper_cash_ledger '
                             '(date,event,amount,note,created_at) VALUES (?,?,?,?,?)',
                             (trade_date, 'SELL', proceeds, symbol, _now()))
                result_status = 'FILLED' if abs(sell_qty - qty) < 1e-9 else 'PARTIAL'
                qty = sell_qty
            else:
                results.append(dict(symbol=symbol, side=side, quantity=qty,
                                    status='SKIPPED', reason='未知方向'))
                continue
            conn.execute(
                'INSERT INTO paper_orders '
                '(run_id,trade_date,symbol,side,quantity,price,fee,status,note,created_at) '
                'VALUES (?,?,?,?,?,?,?,?,?,?)',
                (run_id, trade_date, symbol, side, qty, price, fee, result_status, '', _now()))
            results.append(dict(symbol=symbol, side=side, quantity=qty,
                                price=round(price, 3), fee=fee, status=result_status))
        conn.execute('UPDATE paper_account SET cash=?, updated_at=? WHERE id=1',
                     (cash, _now()))
        conn.commit()
        return results
    finally:
        conn.close()


def unlock(date: str, db_path: str | None = None) -> int:
    """下一交易日解锁 T+1：只解锁 updated_at 早于 date 的持仓。"""
    conn = db.connect(db_path)
    try:
        cur = conn.execute(
            "UPDATE paper_positions SET available = shares "
            "WHERE substr(updated_at,1,10) < ? AND available < shares", (date,))
        conn.commit()
        return cur.rowcount or 0
    finally:
        conn.close()


def snapshot(date: str, prices: dict[str, float], *, db_path: str | None = None) -> dict:
    """按给定价格估值并写入每日净值。"""
    unlock(date, db_path=db_path)
    conn = db.connect(db_path)
    try:
        acc = conn.execute('SELECT * FROM paper_account WHERE id = 1').fetchone()
        if acc is None:
            raise ValueError('纸面账户未初始化')
        rows = conn.execute('SELECT * FROM paper_positions').fetchall()
        mv = 0.0
        for r in rows:
            px = prices.get(str(r['symbol']))
            if px is None:
                px = r['last_price']
            if px is None:
                continue
            conn.execute('UPDATE paper_positions SET last_price=?, updated_at=? WHERE symbol=?',
                         (float(px), _now(), r['symbol']))
            mv += float(r['shares']) * float(px)
        cash = float(acc['cash'])
        nav = cash + mv
        conn.execute('INSERT OR REPLACE INTO paper_equity_daily '
                     '(date,cash,market_value,nav,note,created_at) VALUES (?,?,?,?,?,?)',
                     (date, cash, mv, nav, '', _now()))
        conn.commit()
        return dict(date=date, cash=round(cash, 2), market_value=round(mv, 2),
                    nav=round(nav, 2))
    finally:
        conn.close()


def status(db_path: str | None = None) -> dict:
    conn = db.connect(db_path)
    try:
        acc = conn.execute('SELECT * FROM paper_account WHERE id = 1').fetchone()
        rows = conn.execute('SELECT * FROM paper_positions ORDER BY symbol').fetchall()
        eq = conn.execute('SELECT * FROM paper_equity_daily ORDER BY date DESC LIMIT 1').fetchone()
        return dict(
            initialized=bool(acc),
            cash=round(float(acc['cash']), 2) if acc else None,
            initial_cash=round(float(acc['initial_cash']), 2) if acc else None,
            positions=[dict(symbol=r['symbol'], name=r['name'], shares=r['shares'],
                            available=r['available'], cost=r['cost'], last_price=r['last_price'])
                       for r in rows],
            latest_equity=dict(eq) if eq else None)
    finally:
        conn.close()
