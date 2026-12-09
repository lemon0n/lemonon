# -*- coding: utf-8 -*-
"""运行前预检：数据日、数据链、持仓分类、配置一致性。

阻断项（blocking）：
  · 市场数据日 ≠ 预期交易日，或 market.json 缺失；
  · 分析链（ETF 日线/指数日线/实时价）FAIL；
  · 持仓解密成功但分类缺失，或份额/成本非法。
提示项（warning）：
  · 背景链 FAIL（广度/折溢价等）；
  · 未设置口令（只做市场层，属正常）；
  · risk.yaml 与 risk_policy 的提示性差异。
"""
from __future__ import annotations

import datetime
import json
import os
from typing import Any

from . import config, quality
from .llm import policy
from .portfolio import positions


def _load(path: str) -> dict:
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def _add(checks: list, name: str, ok: bool, detail: str = '',
         blocking: bool = True) -> None:
    checks.append(dict(name=name, ok=bool(ok), blocking=bool(blocking), detail=detail))


def run(root: str | None = None, as_of: str | None = None, *,
        strict: bool = False) -> dict:
    root = root or config.ROOT
    now = as_of or datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    expected = quality.expected_session(now)
    checks: list[dict[str, Any]] = []

    # 1) 配置一致性
    try:
        issues = policy.consistency_issues(policy.risk_policy(), config.cfg())
        _add(checks, 'config_consistency', not issues, '；'.join(issues) or '一致')
    except Exception as exc:
        _add(checks, 'config_consistency', False, str(exc))

    # 2) 市场数据日
    market = _load(os.path.join(root, 'data', 'live', 'market.json'))
    data_date = str((market.get('meta') or {}).get('data_date') or
                    market.get('data_date') or '')[:10]
    _add(checks, 'market_present', bool(market), 'data/live/market.json')
    if market:
        _add(checks, 'market_date', data_date == expected,
             '行情日 %s / 预期 %s' % (data_date or '—', expected or '—'))

    # 3) 数据链
    health = _load(os.path.join(root, 'data', 'live', 'feeds_health.json'))
    summary = health.get('summary') or {}
    bad = health.get('bad') or []
    critical = {'etf_daily', 'index_daily', 'spot'}
    bad_ids = {str(x.get('id')) for x in bad if str(x.get('status')) == 'FAIL'}
    _add(checks, 'critical_feeds', not (bad_ids & critical),
         'FAIL: %s' % ('、'.join(sorted(bad_ids & critical)) or '无'))
    if bad_ids - critical:
        _add(checks, 'background_feeds', False,
             '背景链 FAIL: %s' % '、'.join(sorted(bad_ids - critical)), blocking=False)
    _add(checks, 'feeds_present', bool(health), 'data/live/feeds_health.json')

    # 4) 持仓（有口令时）
    try:
        port = positions.load(config.cfg())
    except Exception as exc:
        port = None
        _add(checks, 'positions', False, str(exc))
    if port and port.get('rows'):
        errors = positions.validate(port)
        rows = []
        for row in port['rows']:
            shares = float(row.get('shares') or 0)
            if shares <= 0:
                continue
            cat, _conf, _basis = positions.classify(
                row.get('code'), row.get('name'), row.get('category'))
            rows.append(cat)
        unclassified = [c for c in rows if c == positions.UNCLASSIFIED]
        _add(checks, 'positions_valid', not errors, '；'.join(errors) or '合法')
        _add(checks, 'positions_classified', not unclassified,
             '未分类: %s' % ('、'.join(unclassified) or '无'))
    else:
        _add(checks, 'positions', True, '未加载持仓：仅市场层（正常）', blocking=False)

    blocking = [c for c in checks if c['blocking'] and not c['ok']]
    if strict:
        blocking = [c for c in checks if not c['ok']]
    out = dict(ok=not blocking, checked_at=now, expected_session=expected,
               checks=checks, blocking=[c['name'] for c in blocking])
    path = os.path.join(root, 'data', 'live', 'preflight.json')
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
    except OSError:
        pass
    return out
