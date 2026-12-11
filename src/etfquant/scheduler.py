# -*- coding: utf-8 -*-
"""V3 统一刷新调度：阶段化执行、文件锁、运行账本、统一状态。

用法（推荐）：
    python -m etfquant.cli refresh --mode openai
    python -m etfquant.cli refresh --mode prepare
    python -m etfquant.cli refresh --mode finish --run-dir <dir>
    python -m etfquant.cli post

兼容：scripts/daily.sh 仍是人用入口；CLI 是唯一编排实现。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime

from . import lake
from . import config

ROOT = config.ROOT
SCRIPTS = os.path.join(ROOT, 'scripts')
LOCK = os.path.join(lake.LAKE, '.refresh.lock')
PY = sys.executable


def _run(args, timeout=900):
    started = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    t0 = time.monotonic()
    try:
        p = subprocess.run([PY] + args, cwd=ROOT, capture_output=True, text=True,
                           timeout=timeout)
        code = p.returncode
        detail = (p.stderr or p.stdout or '')[-1200:]
    except Exception as exc:
        code = 2
        detail = '%s: %s' % (type(exc).__name__, exc)
    return dict(code=code, seconds=round(time.monotonic() - t0, 1),
                started=started, ended=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                detail=detail)


def _ledger(stage, result):
    try:
        conn = lake.connect()
        conn.execute(
            'INSERT INTO schedule_run(stage,started_at,ended_at,status,detail)'
            ' VALUES(?,?,?,?,?)',
            (stage, result['started'], result['ended'],
             'OK' if result['code'] == 0 else 'FAIL', result['detail']))
        conn.commit()
        conn.close()
    except Exception:
        pass


def _stage(name, args, timeout=900):
    print('\n[%s] %s' % (name, ' '.join(args)))
    result = _run(args, timeout)
    _ledger(name, result)
    if result['code'] != 0:
        print(result['detail'], file=sys.stderr)
    return result


def acquire_lock(stale_seconds=1800):
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    if os.path.exists(LOCK):
        try:
            if time.time() - os.path.getmtime(LOCK) > stale_seconds:
                os.remove(LOCK)
        except OSError:
            pass
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise RuntimeError('已有刷新进程在运行：%s' % LOCK)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(json.dumps(dict(pid=os.getpid(), at=datetime.now().isoformat())))
    return True


def release_lock():
    try:
        os.remove(LOCK)
    except OSError:
        pass


FETCH = [os.path.join(SCRIPTS, 'fetch.py'), '--market', '--national',
         '--national-etf', '--national-flow', '--market-pulse',
         '--fundflow', '--candidates', '--sector', '--news']
CHECK = [os.path.join(SCRIPTS, 'check_feeds.py')]
PREPARE = [os.path.join(SCRIPTS, 'run_research.py'), '--prepare']


def post() -> dict:
    """统一收尾：数据湖 → 因子 → 复盘。

    报告与复盘已内嵌单页（p9），不再生成 reports.html / workbench.html 等第二套页面。
    """
    out = {}
    out['lake'] = _stage('lake', [os.path.join(SCRIPTS, 'lake_sync.py')])
    out['factor'] = _stage('factor', [os.path.join(SCRIPTS, 'factor.py')])
    out['review'] = _stage('review', [os.path.join(SCRIPTS, 'review.py')])
    try:
        lake.write_status()
    except Exception:
        pass
    return out


def refresh(mode='prepare', *, push=False, run_dir=None, no_page=False,
            stages=None) -> dict:
    acquire_lock()
    results = {}
    try:
        if stages:
            for s in stages:
                results[s] = _stage(s, [os.path.join(SCRIPTS, s + '.py')])
            return results
        if mode in ('prepare', 'all'):
            results['fetch'] = _stage('fetch', FETCH)
            results['validate'] = _stage('validate', CHECK)
        if mode == 'prepare':
            results['prepare'] = _stage('prepare', PREPARE)
            return results
        if mode in ('openai', 'all'):
            args = [os.path.join(SCRIPTS, 'run_update.py'), '--json']
            if push:
                args.append('--push')
            results['publish'] = _stage('publish', args)
        if mode == 'finish':
            args = [os.path.join(SCRIPTS, 'run_research.py'), '--finish']
            if run_dir:
                args += ['--run-dir', run_dir]
            if no_page:
                args.append('--no-page')
            if push:
                args.append('--push')
            results['finish'] = _stage('finish', args)
        results.update(post())
        return results
    finally:
        release_lock()
