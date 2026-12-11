# -*- coding: utf-8 -*-
"""V3 上游资产同步（QuantMind GitHub 只读）。

只同步“可参考的静态资产”（技能说明、策略模板 JSON、字段路由、文档），
不同步、不执行任何后端代码；用于平台工作台的“上游资源”目录。
代码/数据仍以本地 V3 为准；QuantMind 为 AGPL-3.0，复制/分发请遵守其许可。

    python -m etfquant.cli upstream sync
    python -m etfquant.cli upstream list
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime

import requests

from . import config

REPO = 'qusong0627/QuantMind'
API = 'https://api.github.com/repos/%s' % REPO
RAW = 'https://raw.githubusercontent.com/%s/%%s/%%s' % REPO
ROOT = os.path.join(config.ROOT, 'data', 'upstream', 'quantmind')
MANIFEST = os.path.join(ROOT, 'manifest.json')
ALLOW_PREFIX = ('skills/', 'strategy_templates/', 'config/data_sources/')
ALLOW_SUFFIX = ('.md', '.json', '.yaml', '.yml')
MAX_FILES = 160


def _headers():
    h = {'Accept': 'application/vnd.github+json', 'User-Agent': 'etfquant-v3'}
    token = os.environ.get('GITHUB_TOKEN')
    if token:
        h['Authorization'] = 'Bearer %s' % token
    return h


def _get(url, **kw):
    r = requests.get(url, headers=_headers(), timeout=20, **kw)
    r.raise_for_status()
    return r


def _wanted(path):
    return (path.startswith(ALLOW_PREFIX) and path.endswith(ALLOW_SUFFIX)
            and not path.endswith('.py'))


# GitHub API 被限流时的轻量回退：只抓与 ETF 研究台最相关的静态资产。
# 不抓 .py、不执行任何上游代码。
KNOWN_SKILLS = (
    'daily-review', 'market-analysis', 'stock-research', 'backtest-center',
    'batch-inference-analysis', 'model-train-infer-backtest-report',
    'simulation-trading', 'news-sentiment-research', 'stock-deep-research',
    'stock-market-analysis', 'stock-picks', 'smart-strategy-stock-picking',
)
KNOWN_TEMPLATES = (
    'alpha_cross_section.json', 'standard_topk.json', 'value_growth.json',
    'momentum.json', 'dynamic_risk_topk.json', 'dynamic_position_topk.json',
    'dynamic_universe_topk.json', 'deep_time_series.json', 'adaptive_drift.json',
)
KNOWN_CONFIG = ('config/data_sources/field_routing.yaml',)


def _write_manifest(doc):
    os.makedirs(ROOT, exist_ok=True)
    with open(MANIFEST, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)


def _sync_known(reason: str) -> dict:
    paths = (['skills/%s/SKILL.md' % x for x in KNOWN_SKILLS] +
             ['strategy_templates/%s' % x for x in KNOWN_TEMPLATES] +
             list(KNOWN_CONFIG))
    base = os.path.join(ROOT, 'master')
    records = []
    for path in paths:
        try:
            content = _get(RAW % ('master', path)).content
        except Exception as exc:
            records.append(dict(path=path, ok=False, error=str(exc)))
            continue
        out = os.path.join(base, path)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, 'wb') as f:
            f.write(content)
        records.append(dict(path=path, ok=True, bytes=len(content),
                            sha256=hashlib.sha256(content).hexdigest()))
    doc = dict(repo=REPO, commit='master', synced_at=datetime.now().strftime(
        '%Y-%m-%d %H:%M:%S'), license='AGPL-3.0',
        note='GitHub API 限流，使用 master 静态资产回退；仅参考，不执行上游代码。',
        api_error=reason, files=records,
        ok=sum(1 for x in records if x.get('ok')),
        failed=sum(1 for x in records if not x.get('ok')))
    _write_manifest(doc)
    return doc


def sync() -> dict:
    try:
        ref = _get(API + '/git/ref/heads/master').json()
        sha = ref['object']['sha']
        tree = _get(API + '/git/trees/%s?recursive=1' % sha).json()
        files = [x for x in tree.get('tree') or []
                 if x.get('type') == 'blob' and _wanted(x.get('path', ''))][:MAX_FILES]
        base = os.path.join(ROOT, sha)
        records = []
        for item in files:
            path = item['path']
            try:
                content = _get(RAW % (sha, path)).content
            except Exception as exc:
                records.append(dict(path=path, ok=False, error=str(exc)))
                continue
            out = os.path.join(base, path)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, 'wb') as f:
                f.write(content)
            records.append(dict(path=path, ok=True, bytes=len(content),
                                sha256=hashlib.sha256(content).hexdigest()))
        doc = dict(repo=REPO, commit=sha, synced_at=datetime.now().strftime(
            '%Y-%m-%d %H:%M:%S'), license='AGPL-3.0',
            note='仅静态参考资产，不同步/不执行后端代码；分发请遵守上游许可。',
            files=records, ok=sum(1 for x in records if x.get('ok')),
            failed=sum(1 for x in records if not x.get('ok')))
        _write_manifest(doc)
        return doc
    except Exception as exc:
        return _sync_known(str(exc))


def load() -> dict:
    try:
        with open(MANIFEST, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return dict(repo=REPO, commit=None, synced_at=None,
                    license='AGPL-3.0', files=[], ok=0, failed=0,
                    note='尚未同步上游资产')
