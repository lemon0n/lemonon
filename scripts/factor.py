# -*- coding: utf-8 -*-
"""计算数据湖因子快照。"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from etfquant import factors  # noqa: E402

if __name__ == '__main__':
    data = factors.compute()
    print('因子快照 → data/lake/factors.json（%d 只）' % len(data.get('factors') or []))
