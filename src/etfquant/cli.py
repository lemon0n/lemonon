# -*- coding: utf-8 -*-
"""V3 统一命令行入口。

    python -m etfquant.cli refresh --mode prepare
    python -m etfquant.cli refresh --mode finish --run-dir <dir> [--push]
    python -m etfquant.cli refresh --mode openai [--push]
    python -m etfquant.cli post
    python -m etfquant.cli lake
    python -m etfquant.cli status
    python -m etfquant.cli verify
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import config, factors, lake, review, scheduler, upstream
from .providers import public, quantmind


def _print(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_refresh(a):
    try:
        results = scheduler.refresh(a.mode, push=a.push, run_dir=a.run_dir,
                                    no_page=a.no_page)
    except Exception as exc:
        print('刷新失败：%s: %s' % (type(exc).__name__, exc), file=sys.stderr)
        return 2
    _print({k: dict(code=v.get('code'), seconds=v.get('seconds'),
                    detail=(v.get('detail') or '')[-300:])
            for k, v in results.items()})
    bad = [k for k, v in results.items() if v.get('code')]
    if bad:
        print('失败阶段：%s' % '、'.join(bad), file=sys.stderr)
        return 4 if 'finish' in bad else 2
    return 0


def cmd_post(a):
    results = scheduler.post()
    _print({k: dict(code=v.get('code'), seconds=v.get('seconds')) for k, v in results.items()})
    return 0 if all(v.get('code') == 0 for v in results.values()) else 2


def cmd_lake(a):
    data = lake.sync_all()
    lake.write_status()
    _print(data)
    return 0


def cmd_factor(a):
    data = factors.compute()
    print('因子快照 → %s（%d 只）' % (os.path.join(lake.LAKE, 'factors.json'),
                                      len(data.get('factors') or [])))
    _print(data)
    return 0


def cmd_review(a):
    data = review.build()
    print('复盘快照 → %s（计划 %d 条 / 运行 %d 条）'
          % (os.path.join(lake.LAKE, 'review.json'),
             len(data.get('plans') or []), len(data.get('runs') or [])))
    _print(data)
    return 0


def cmd_api(a):
    from . import api
    return api.serve(a.host, a.port)


def cmd_remote(a):
    p = quantmind.QuantMindProvider()
    if a.action == 'status':
        _print(p.status())
        return 0
    if a.action == 'overview':
        _print(p.overview(a.market))
        return 0
    if a.action == 'kline':
        if not a.symbol:
            print('需要 --symbol', file=sys.stderr)
            return 2
        _print(p.kline(a.symbol, a.days, a.market))
        return 0
    _print(dict(enabled=p.enabled, base=p.base))
    return 0


def cmd_public(a):
    if a.action == 'status':
        _print(public.status())
        return 0
    if a.action == 'etf-hist':
        if not a.symbol:
            print('需要 --symbol', file=sys.stderr)
            return 2
        doc = public.etf_hist(a.symbol, a.days, ingest=a.ingest)
        _print(dict(ok=doc.get('ok'), provider=doc.get('provider'),
                    code=doc.get('code'), rows=len(doc.get('rows') or []),
                    ingested=doc.get('ingested'), cache=doc.get('cache'),
                    reason=doc.get('reason')))
        return 0 if doc.get('ok') else 4
    if a.action == 'index-spot':
        doc = public.index_spot()
        _print(dict(ok=doc.get('ok'), provider=doc.get('provider'),
                    count=doc.get('count'), cache=doc.get('cache'),
                    reason=doc.get('reason')))
        return 0 if doc.get('ok') else 4
    return 2


def cmd_upstream(a):
    if a.action == 'sync':
        data = upstream.sync()
        print('上游资产 → %s（%d 个文件，commit %s）'
              % (os.path.join(config.ROOT, 'data', 'upstream', 'quantmind'),
                 data.get('ok', 0), (data.get('commit') or '')[:10]))
        _print({k: data.get(k) for k in ('repo', 'commit', 'license', 'ok',
                                         'failed', 'synced_at')})
        return 0
    _print(upstream.load())
    return 0


def cmd_status(a):
    data = lake.summary()
    last = {}
    try:
        with open(os.path.join(config.ROOT, 'data', 'last_run.json'), encoding='utf-8') as f:
            last = json.load(f)
    except (OSError, ValueError):
        pass
    _print(dict(lake=data, last_run={k: last.get(k) for k in
                                     ('ok', 'status', 'data_date', 'run_date',
                                      'run_id', 'packet_run_id', 'research_run_id')}))
    return 0


def cmd_verify(a):
    sys.path.insert(0, os.path.join(config.ROOT, 'scripts'))
    import run_update
    res = run_update.verify_products()
    _print(res)
    return 0 if res.get('ok') else 4


def main(argv=None):
    ap = argparse.ArgumentParser(prog='etfquant', description='ETF 研究台 V3 统一入口')
    sub = ap.add_subparsers(dest='cmd')

    r = sub.add_parser('refresh', help='统一刷新/研究/发布')
    r.add_argument('--mode', choices=('prepare', 'finish', 'openai', 'all'),
                   default='prepare')
    r.add_argument('--push', action='store_true')
    r.add_argument('--run-dir')
    r.add_argument('--no-page', action='store_true')

    sub.add_parser('post', help='数据湖 + 因子 + 复盘')
    sub.add_parser('lake', help='同步数据湖')
    sub.add_parser('factor', help='计算 ETF 因子快照')
    sub.add_parser('review', help='生成复盘快照')
    sub.add_parser('status', help='数据湖 + 最近运行状态')
    sub.add_parser('verify', help='校验发布产物同源')
    api = sub.add_parser('api', help='启动只读平台 API（需 fastapi/uvicorn）')
    api.add_argument('--host', default='127.0.0.1')
    api.add_argument('--port', type=int, default=8010)

    up = sub.add_parser('upstream', help='QuantMind 静态资产同步（只读参考）')
    up.add_argument('action', choices=('sync', 'list'), default='list', nargs='?')

    rm = sub.add_parser('remote', help='QuantMind 远程行情（需已部署 API）')
    rm.add_argument('action', choices=('status', 'overview', 'kline'),
                    default='status', nargs='?')
    rm.add_argument('--market', default='A')
    rm.add_argument('--symbol')
    rm.add_argument('--days', type=int, default=250)

    pub = sub.add_parser('public', help='公开数据源（AKShare/新浪，可选）')
    pub.add_argument('action', choices=('status', 'etf-hist', 'index-spot'),
                     default='status', nargs='?')
    pub.add_argument('--symbol')
    pub.add_argument('--days', type=int, default=260)
    pub.add_argument('--ingest', action='store_true',
                     help='把结果写入数据湖 fact_bar_daily')

    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 0
    return {'refresh': cmd_refresh, 'post': cmd_post, 'lake': cmd_lake,
            'factor': cmd_factor, 'review': cmd_review, 'status': cmd_status,
            'verify': cmd_verify, 'api': cmd_api, 'upstream': cmd_upstream,
            'remote': cmd_remote, 'public': cmd_public}[a.cmd](a)


if __name__ == '__main__':
    raise SystemExit(main())
