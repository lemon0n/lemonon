# -*- coding: utf-8 -*-
"""V3 轻量数据湖：SQLite 元数据/运行/报告 + Parquet 日线快照。

设计目标（对齐 QuantMind 的“统一数据层”，但不引入 PG/Redis/DuckDB 服务）：
  · 所有刷新先落湖，再生成页面/报告；
  · 页面、报告、订单、调度账本使用同一组 run_id/data_date；
  · 数据量大的日线放 Parquet，查询与状态放 SQLite；
  · 任何模块都可以 import lake，而不是各自写 JSON 文件。

目录：
  data/lake/etfquant.db
  data/lake/parquet/bars/bar_daily.parquet
  data/lake/status.json
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LAKE = os.path.join(ROOT, 'data', 'lake')
DB = os.path.join(LAKE, 'etfquant.db')
PARQUET = os.path.join(LAKE, 'parquet')
STATUS = os.path.join(LAKE, 'status.json')

SCHEMA = """
CREATE TABLE IF NOT EXISTS dim_etf (
  code TEXT PRIMARY KEY, name TEXT, category TEXT, track TEXT,
  settle TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS fact_bar_daily (
  code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL,
  volume REAL, amount REAL, source TEXT, ingested_at TEXT,
  PRIMARY KEY (code, trade_date)
);
CREATE TABLE IF NOT EXISTS research_run (
  run_id TEXT PRIMARY KEY, data_date TEXT, trade_date TEXT, status TEXT,
  provider TEXT, snapshot_hash TEXT, created_at TEXT, path TEXT
);
CREATE TABLE IF NOT EXISTS report (
  report_id TEXT PRIMARY KEY, run_id TEXT, trade_date TEXT, status TEXT,
  title TEXT, path TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS fact_market_snapshot (
  as_of TEXT PRIMARY KEY, data_date TEXT, phase TEXT, available INTEGER,
  source_json TEXT, ingested_at TEXT
);
CREATE TABLE IF NOT EXISTS fact_feed_health (
  chain TEXT, checked_at TEXT, status TEXT, primary_ok INTEGER,
  secondary_ok INTEGER, channels_json TEXT,
  PRIMARY KEY (chain, checked_at)
);
CREATE TABLE IF NOT EXISTS plan_history (
  run_id TEXT PRIMARY KEY, data_date TEXT, run_date TEXT, status TEXT,
  cash_target_weight REAL, targets_json TEXT, orders_json TEXT, recorded_at TEXT
);
CREATE TABLE IF NOT EXISTS schedule_run (
  id INTEGER PRIMARY KEY AUTOINCREMENT, stage TEXT, started_at TEXT,
  ended_at TEXT, status TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS factor_snapshot (
  code TEXT, trade_date TEXT, score REAL, grade TEXT, factors_json TEXT,
  generated_at TEXT, PRIMARY KEY (code, trade_date)
);
"""


def _now() -> str:
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def connect() -> sqlite3.Connection:
    os.makedirs(LAKE, exist_ok=True)
    os.makedirs(os.path.join(PARQUET, 'bars'), exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.execute('PRAGMA journal_mode=WAL')
    conn.executescript(SCHEMA)
    return conn


def _read(path, default=None):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _runs(root: str | None = None):
    runs = os.path.join(root or ROOT, 'data', 'runs')
    if not os.path.isdir(runs):
        return
    for day in sorted(os.listdir(runs)):
        day_dir = os.path.join(runs, day)
        if not os.path.isdir(day_dir):
            continue
        for run_id in sorted(os.listdir(day_dir)):
            run_dir = os.path.join(day_dir, run_id)
            if os.path.isdir(run_dir):
                yield day, run_id, run_dir


def upsert_etf(conn, code, name='', category='', track='', settle='T+1'):
    conn.execute(
        'INSERT INTO dim_etf(code,name,category,track,settle,updated_at) '
        'VALUES(?,?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET '
        'name=excluded.name, category=excluded.category, track=excluded.track, '
        'settle=excluded.settle, updated_at=excluded.updated_at',
        (str(code), name or '', category or '', track or '', settle or 'T+1', _now()))


def upsert_bars(conn, code, rows, source='public', name='', category=''):
    """把外部行情（公开源/远程源）写入数据湖；rows 为 date/open/high/low/close/volume/amount。"""
    code = str(code)
    if name or category:
        upsert_etf(conn, code, name, category)
    else:
        # 公开源只给代码时，不覆盖已有名称/分类；缺主数据则先占位。
        conn.execute(
            'INSERT OR IGNORE INTO dim_etf(code,name,category,track,settle,updated_at)'
            ' VALUES(?,?,?,?,?,?)', (code, '', '', '', 'T+1', _now()))
    for bar in rows or []:
        conn.execute(
            'INSERT OR REPLACE INTO fact_bar_daily'
            '(code,trade_date,open,high,low,close,volume,amount,source,ingested_at)'
            ' VALUES(?,?,?,?,?,?,?,?,?,?)',
            (code, str(bar.get('date') or '')[:10], bar.get('open'),
             bar.get('high'), bar.get('low'), bar.get('close'),
             bar.get('volume'), bar.get('amount'), source, _now()))


def ingest_context(conn, run_dir):
    ctx = _read(os.path.join(run_dir, 'context.json')) or {}
    meta = ctx.get('meta') or {}
    portfolio = ctx.get('portfolio') or {}
    for pos in portfolio.get('positions') or []:
        upsert_etf(conn, pos.get('symbol'), pos.get('name'),
                   pos.get('category'), '', 'T+1')
    for asset in ctx.get('assets') or []:
        code = str(asset.get('symbol') or '')
        if not code:
            continue
        upsert_etf(conn, code, asset.get('name'), asset.get('asset_class'),
                   asset.get('track') or '', asset.get('settle') or 'T+1')
        source = asset.get('quote_source') or 'context'
        for bar in asset.get('recent_bars') or []:
            conn.execute(
                'INSERT OR REPLACE INTO fact_bar_daily'
                '(code,trade_date,open,high,low,close,volume,amount,source,ingested_at)'
                ' VALUES(?,?,?,?,?,?,?,?,?,?)',
                (code, str(bar.get('date') or '')[:10], bar.get('open'),
                 bar.get('high'), bar.get('low'), bar.get('close'),
                 bar.get('volume'), bar.get('amount'), source, _now()))
    # V3：context.meta.page_bars 是 prepare 时抓的完整持仓日线（最多 260 根），
    # 优先用它覆盖 recent_bars 的 30 根窗口，因子/回测才有足够样本。
    for code, bars in (meta.get('page_bars') or {}).items():
        for bar in bars or []:
            conn.execute(
                'INSERT OR REPLACE INTO fact_bar_daily'
                '(code,trade_date,open,high,low,close,volume,amount,source,ingested_at)'
                ' VALUES(?,?,?,?,?,?,?,?,?,?)',
                (str(code), str(bar.get('date') or '')[:10], bar.get('open'),
                 bar.get('high'), bar.get('low'), bar.get('close'),
                 bar.get('volume'), bar.get('amount'), 'context:page_bars', _now()))
    return meta


def ingest_run(conn, day, run_id, run_dir):
    manifest = _read(os.path.join(run_dir, 'manifest.json')) or {}
    final_doc = _read(os.path.join(run_dir, '06_final_plan.json')) or {}
    ctx_meta = ingest_context(conn, run_dir)
    status = final_doc.get('status') or manifest.get('status') or 'UNKNOWN'
    data_date = str(ctx_meta.get('data_date') or manifest.get('data_date') or day)
    trade_date = str(ctx_meta.get('run_date') or manifest.get('trade_date') or day)
    conn.execute(
        'INSERT OR REPLACE INTO research_run'
        '(run_id,data_date,trade_date,status,provider,snapshot_hash,created_at,path)'
        ' VALUES(?,?,?,?,?,?,?,?)',
        (run_id, data_date, trade_date, status, manifest.get('provider') or 'agent',
         (ctx_meta.get('snapshot_hash') or manifest.get('snapshot_hash') or ''),
         manifest.get('created_at') or day, os.path.relpath(run_dir, ROOT)))
    report_path = os.path.join(run_dir, 'report.md')
    if os.path.exists(report_path):
        conn.execute(
            'INSERT OR REPLACE INTO report'
            '(report_id,run_id,trade_date,status,title,path,created_at)'
            ' VALUES(?,?,?,?,?,?,?)',
            (run_id, run_id, data_date, status, '每日报告 %s %s' % (data_date, run_id),
             os.path.relpath(report_path, ROOT), _now()))


def ingest_market(conn):
    doc = _read(os.path.join(ROOT, 'data', 'live', 'market.json')) or {}
    if not doc:
        return
    as_of = str(doc.get('fetched_at') or doc.get('as_of') or '')
    if not as_of:
        return
    conn.execute(
        'INSERT OR REPLACE INTO fact_market_snapshot'
        '(as_of,data_date,phase,available,source_json,ingested_at)'
        ' VALUES(?,?,?,?,?,?)',
        (as_of, str(doc.get('data_date') or '')[:10], doc.get('phase') or '',
         1 if doc.get('available') else 0,
         json.dumps(doc.get('source') or doc.get('sources') or {}, ensure_ascii=False),
         _now()))


def ingest_feeds(conn):
    doc = _read(os.path.join(ROOT, 'data', 'live', 'feeds_health.json')) or {}
    checked = doc.get('checked_at') or ''
    if not checked:
        return
    for chain in doc.get('chains') or []:
        conn.execute(
            'INSERT OR REPLACE INTO fact_feed_health'
            '(chain,checked_at,status,primary_ok,secondary_ok,channels_json)'
            ' VALUES(?,?,?,?,?,?)',
            (chain.get('id') or chain.get('name') or '', checked,
             chain.get('status') or '', 1 if chain.get('primary_ok') else 0,
             1 if chain.get('secondary_ok') else 0,
             json.dumps(chain.get('channels') or [], ensure_ascii=False)))


def ingest_plan_history(conn):
    path = os.path.join(ROOT, 'data', 'plan_history.jsonl')
    try:
        lines = open(path, encoding='utf-8').read().splitlines()
    except OSError:
        lines = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        conn.execute(
            'INSERT OR REPLACE INTO plan_history'
            '(run_id,data_date,run_date,status,cash_target_weight,targets_json,orders_json,recorded_at)'
            ' VALUES(?,?,?,?,?,?,?,?)',
            (rec.get('run_id') or '', rec.get('data_date') or '', rec.get('run_date') or '',
             rec.get('status') or '', rec.get('cash_target_weight'),
             json.dumps(rec.get('targets') or [], ensure_ascii=False),
             json.dumps(rec.get('orders') or [], ensure_ascii=False),
             rec.get('recorded_at') or ''))


def export_parquet(conn):
    """把日线表导出为 Parquet；pandas/pyarrow 缺失时跳过，不阻断主流程。"""
    try:
        import pandas as pd
    except Exception:
        return None
    try:
        df = pd.read_sql_query('SELECT * FROM fact_bar_daily', conn)
        if df.empty:
            return None
        path = os.path.join(PARQUET, 'bars', 'bar_daily.parquet')
        df.to_parquet(path, index=False)
        return path
    except Exception:
        return None


def summary(conn=None) -> dict:
    own = conn is None
    conn = conn or connect()
    try:
        def one(sql, default=None):
            try:
                row = conn.execute(sql).fetchone()
                return row[0] if row and row[0] is not None else default
            except sqlite3.Error:
                return default
        data = dict(
            db=os.path.relpath(DB, ROOT),
            etfs=one('SELECT COUNT(*) FROM dim_etf', 0),
            bars=one('SELECT COUNT(*) FROM fact_bar_daily', 0),
            bar_latest=one('SELECT MAX(trade_date) FROM fact_bar_daily'),
            runs=one('SELECT COUNT(*) FROM research_run', 0),
            runs_latest=one('SELECT MAX(data_date) FROM research_run'),
            reports=one('SELECT COUNT(*) FROM report', 0),
            feeds=one('SELECT COUNT(*) FROM fact_feed_health', 0),
            plans=one('SELECT COUNT(*) FROM plan_history', 0),
            schedule_runs=one('SELECT COUNT(*) FROM schedule_run', 0),
            generated_at=_now(),
        )
        data['recent_runs'] = [
            dict(zip(('run_id', 'data_date', 'trade_date', 'status'),
                     row)) for row in conn.execute(
                'SELECT run_id,data_date,trade_date,status FROM research_run '
                'ORDER BY data_date DESC, run_id DESC LIMIT 8')]
        data['recent_reports'] = [
            dict(zip(('report_id', 'trade_date', 'status', 'title', 'path'),
                     row)) for row in conn.execute(
                'SELECT report_id,trade_date,status,title,path FROM report '
                'ORDER BY trade_date DESC LIMIT 8')]
        data['recent_schedule'] = [
            dict(zip(('stage', 'started_at', 'ended_at', 'status'),
                     row)) for row in conn.execute(
                'SELECT stage,started_at,ended_at,status FROM schedule_run '
                'ORDER BY id DESC LIMIT 12')]
        return data
    finally:
        if own:
            conn.close()


def write_status(conn=None) -> str:
    data = summary(conn)
    os.makedirs(LAKE, exist_ok=True)
    tmp = STATUS + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATUS)
    return STATUS


def sync_all(root: str | None = None) -> dict:
    global ROOT
    old_root = ROOT
    if root:
        ROOT = os.path.abspath(root)
    conn = connect()
    try:
        for day, run_id, run_dir in _runs(ROOT):
            try:
                ingest_run(conn, day, run_id, run_dir)
            except Exception:
                continue
        ingest_market(conn)
        ingest_feeds(conn)
        ingest_plan_history(conn)
        conn.commit()
        export_parquet(conn)
        data = summary(conn)
        data['schedule_runs'] = data.get('schedule_runs', 0)
        return data
    finally:
        conn.close()
        ROOT = old_root
