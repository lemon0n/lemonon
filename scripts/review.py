# -*- coding: utf-8 -*-
"""生成复盘快照。"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from etfquant import review  # noqa: E402

if __name__ == '__main__':
    data = review.build()
    print('复盘快照 → data/lake/review.json（计划 %d / 运行 %d）'
          % (len(data.get('plans') or []), len(data.get('runs') or [])))
