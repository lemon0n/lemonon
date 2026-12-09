# -*- coding: utf-8 -*-
"""纸面账本 SQLite 表结构。"""
from __future__ import annotations

import os
import sqlite3

from .. import config

DEFAULT_DB = os.path.join(config.ROOT, 'data', 'ledger', 'paper.sqlite3')

SCHEMA = """
CREATE TABLE IF NOT EXISTS paper_account (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    cash REAL NOT NULL,
    initial_cash REAL NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_positions (
    symbol TEXT PRIMARY KEY,
    name TEXT,
    shares REAL NOT NULL DEFAULT 0,
    available REAL NOT NULL DEFAULT 0,
    cost REAL NOT NULL DEFAULT 0,
    last_price REAL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    trade_date TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    quantity REAL NOT NULL,
    price REAL NOT NULL,
    fee REAL NOT NULL,
    status TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_cash_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    event TEXT NOT NULL,
    amount REAL NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_equity_daily (
    date TEXT PRIMARY KEY,
    cash REAL NOT NULL,
    market_value REAL NOT NULL,
    nav REAL NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);
"""


def path(db_path: str | None = None) -> str:
    return db_path or os.environ.get('ETF_PAPER_DB') or DEFAULT_DB


def connect(db_path: str | None = None) -> sqlite3.Connection:
    p = path(db_path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    conn = sqlite3.connect(p)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn
