# -*- coding: utf-8 -*-
"""监控入口：事件生成/查看/告警。

  python scripts/monitor.py emit --run-dir data/runs/<date>/<run>
  python scripts/monitor.py pending
  python scripts/monitor.py notify [--url ...]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from etfquant import notify
from etfquant.monitor import core


def main() -> int:
    ap = argparse.ArgumentParser(description='监控与告警')
    sub = ap.add_subparsers(dest='cmd', required=True)
    em = sub.add_parser('emit', help='从运行/数据链生成事件')
    em.add_argument('--run-dir', required=True)
    sub.add_parser('pending', help='未发送事件')
    nt = sub.add_parser('notify', help='发送未发送事件')
    nt.add_argument('--url', default='')
    a = ap.parse_args()
    if a.cmd == 'emit':
        ids = core.events_from_run(a.run_dir)
        print(json.dumps(dict(created=ids), ensure_ascii=False))
        return 0
    events = core.pending()
    if a.cmd == 'pending':
        print(json.dumps(events, ensure_ascii=False, indent=2))
        return 0
    result = notify.send(events, webhook_url=a.url or None)
    if not result.get('error') and not result.get('dry_run'):
        core.mark_sent([e['id'] for e in events], 'webhook')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not result.get('error') else 3


if __name__ == '__main__':
    sys.exit(main())
