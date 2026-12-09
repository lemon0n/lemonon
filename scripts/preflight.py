# -*- coding: utf-8 -*-
"""运行前预检入口：python scripts/preflight.py [--strict] [--json]"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from etfquant import preflight


def main() -> int:
    ap = argparse.ArgumentParser(description='运行前预检')
    ap.add_argument('--strict', action='store_true', help='任何 warning 也判失败')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()
    out = preflight.run(strict=a.strict)
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print('预检：%s（预期交易日 %s）' % ('通过' if out['ok'] else '未通过',
                                          out['expected_session']))
        for c in out['checks']:
            print('  %-22s %s  %s' % (c['name'], 'OK' if c['ok'] else 'FAIL',
                                      c['detail']))
    return 0 if out['ok'] else 2


if __name__ == '__main__':
    sys.exit(main())
