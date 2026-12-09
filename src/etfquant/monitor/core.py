# -*- coding: utf-8 -*-
"""监控核心：指标与事件表。

  · RankIC：信号分数与未来收益的截面秩相关；
  · PSI：特征分布相对基线的漂移；
  · 事件：风险违规/数据链 FAIL 统一入 `monitor_events`，告警按 dedupe_key 去重。
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime

import numpy as np
import pandas as pd

from .. import config

DEFAULT_DB = os.path.join(config.ROOT, 'data', 'ledger', 'monitor.sqlite3')

SCHEMA = """
CREATE TABLE IF NOT EXISTS monitor_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    level TEXT NOT NULL,
    code TEXT NOT NULL,
    message TEXT NOT NULL,
    source TEXT,
    run_id TEXT,
    dedupe_key TEXT NOT NULL UNIQUE,
    ack INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alert_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL,
    channel TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    status TEXT NOT NULL,
    dedupe_key TEXT
);
CREATE TABLE IF NOT EXISTS signal_ic_daily (
    date TEXT NOT NULL,
    signal_name TEXT NOT NULL,
    rank_ic REAL,
    ic_5d REAL,
    ic_20d REAL,
    sample_n INTEGER,
    PRIMARY KEY (date, signal_name)
);
CREATE TABLE IF NOT EXISTS feature_psi_daily (
    date TEXT NOT NULL,
    feature TEXT NOT NULL,
    psi REAL,
    baseline_window INTEGER,
    status TEXT,
    PRIMARY KEY (date, feature)
);
"""


def _path(db_path: str | None = None) -> str:
    return db_path or os.environ.get('ETF_MONITOR_DB') or DEFAULT_DB


def connect(db_path: str | None = None) -> sqlite3.Connection:
    p = _path(db_path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    conn = sqlite3.connect(p)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def rank_ic(signal: list[float], forward_return: list[float]) -> float | None:
    """Pearson on ranks（RankIC）；样本 <3 或常数序列返回 None。"""
    if len(signal) != len(forward_return) or len(signal) < 3:
        return None
    a = pd.Series(signal, dtype=float)
    b = pd.Series(forward_return, dtype=float)
    if a.nunique() < 2 or b.nunique() < 2:
        return None
    return float(a.rank().corr(b.rank()))


def psi(expected: list[float], actual: list[float], bins: int = 10) -> float | None:
    """群体稳定性指数；样本 <10 或基线无波动返回 None。"""
    e = np.asarray([float(x) for x in expected if x is not None], dtype=float)
    a = np.asarray([float(x) for x in actual if x is not None], dtype=float)
    if len(e) < 10 or len(a) < 10:
        return None
    if np.std(e) <= 0:
        return None
    edges = np.unique(np.percentile(e, np.linspace(0, 100, bins + 1)))
    if len(edges) < 3:
        return None
    pe, _ = np.histogram(e, bins=edges)
    pa, _ = np.histogram(a, bins=edges)
    pe = np.maximum(pe / max(pe.sum(), 1), 1e-6)
    pa = np.maximum(pa / max(pa.sum(), 1), 1e-6)
    return float(np.sum((pa - pe) * np.log(pa / pe)))


def emit(*, date: str, level: str, code: str, message: str,
         source: str = '', run_id: str = '', dedupe_key: str | None = None,
         db_path: str | None = None) -> int:
    key = dedupe_key or '%s|%s|%s|%s' % (date, code, source, message[:80])
    conn = connect(db_path)
    try:
        cur = conn.execute(
            'INSERT OR IGNORE INTO monitor_events '
            '(date,level,code,message,source,run_id,dedupe_key,ack,created_at) '
            'VALUES (?,?,?,?,?,?,?,0,?)',
            (date, level, code, message, source, run_id, key,
             datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        conn.commit()
        return int(cur.lastrowid or 0)
    finally:
        conn.close()


def pending(db_path: str | None = None) -> list[dict]:
    conn = connect(db_path)
    try:
        rows = conn.execute(
            'SELECT * FROM monitor_events WHERE ack = 0 ORDER BY id').fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def mark_sent(event_ids: list[int], channel: str, status: str = 'SENT',
              db_path: str | None = None) -> int:
    if not event_ids:
        return 0
    conn = connect(db_path)
    try:
        n = 0
        for eid in event_ids:
            conn.execute('INSERT INTO alert_log (event_id,channel,sent_at,status,dedupe_key) '
                         'VALUES (?,?,?,?,?)',
                         (eid, channel, datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                          status, None))
            conn.execute('UPDATE monitor_events SET ack = 1 WHERE id = ?', (eid,))
            n += 1
        conn.commit()
        return n
    finally:
        conn.close()


def save_ic(date: str, signal_name: str, ic: float | None,
            db_path: str | None = None) -> None:
    conn = connect(db_path)
    try:
        conn.execute('INSERT OR REPLACE INTO signal_ic_daily '
                     '(date,signal_name,rank_ic,ic_5d,ic_20d,sample_n) VALUES (?,?,?,?,?,?)',
                     (date, signal_name, ic, None, None, None))
        conn.commit()
    finally:
        conn.close()


def save_psi(date: str, feature: str, value: float | None, baseline_window: int,
             status: str, db_path: str | None = None) -> None:
    conn = connect(db_path)
    try:
        conn.execute('INSERT OR REPLACE INTO feature_psi_daily '
                     '(date,feature,psi,baseline_window,status) VALUES (?,?,?,?,?)',
                     (date, feature, value, baseline_window, status))
        conn.commit()
    finally:
        conn.close()


def events_from_run(run_dir: str, db_path: str | None = None) -> list[int]:
    """从运行的 05_risk.json 与 data/live/feeds_health.json 生成事件。"""
    ids = []
    risk_path = os.path.join(run_dir, '05_risk.json')
    run_id = os.path.basename(str(run_dir).rstrip('/\\'))
    date = ''
    try:
        with open(risk_path, encoding='utf-8') as f:
            risk = json.load(f)
        date = risk.get('checked_at', '')[:10]
        for v in risk.get('violations') or []:
            ids.append(emit(date=date or run_id[:8], level=v.get('severity', 'REPAIRABLE'),
                            code=v.get('code', ''), message=v.get('message', ''),
                            source='risk', run_id=run_id, db_path=db_path))
    except Exception:
        pass
    health_path = os.path.join(config.ROOT, 'data', 'live', 'feeds_health.json')
    try:
        with open(health_path, encoding='utf-8') as f:
            health = json.load(f)
        date = date or str(health.get('checked_at', ''))[:10]
        for b in health.get('bad') or []:
            if b.get('status') == 'FAIL':
                ids.append(emit(date=date or run_id[:8], level='HIGH',
                                code='FEED_FAIL:%s' % b.get('id'),
                                message=b.get('name', b.get('id', '')),
                                source='feeds', run_id=run_id, db_path=db_path))
    except Exception:
        pass
    return [i for i in ids if i]
