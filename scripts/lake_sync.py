# -*- coding: utf-8 -*-
"""同步数据湖：data/live + data/runs + plan_history → data/lake。"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from etfquant import lake  # noqa: E402

if __name__ == '__main__':
    data = lake.sync_all()
    lake.write_status()
    print('数据湖 → %s（ETF %s / 日线 %s / 运行 %s / 报告 %s）'
          % (lake.DB, data.get('etfs'), data.get('bars'),
             data.get('runs'), data.get('reports')))
