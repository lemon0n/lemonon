# -*- coding: utf-8 -*-
"""统一刷新入口的薄封装：python scripts/refresh.py --mode openai。"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from etfquant import cli  # noqa: E402

if __name__ == '__main__':
    raise SystemExit(cli.main(['refresh'] + sys.argv[1:]))
