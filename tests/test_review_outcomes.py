# -*- coding: utf-8 -*-
"""复盘：未来收益、方向命中与输出文件。"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

import pandas as pd

from etfquant.review import outcomes


def _bars(start=1.0, step=0.1, n=8):
    return pd.DataFrame(dict(
        date=['2026-12-%02d' % (8 + i) for i in range(n)],
        close=[start + step * i for i in range(n)]))


def test_review_computes_hit_rate_and_writes_files(tmp_path):
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'context.json').write_text(json.dumps(
        dict(meta=dict(data_date='2026-12-08'))), encoding='utf-8')
    (run / '06_final_plan.json').write_text(json.dumps(dict(
        trade_date='2026-12-08',
        model_proposal=dict(trades=[
            dict(symbol='512000', action='ADD', target_weight=0.2),
            dict(symbol='510300', action='SELL', target_weight=0.0),
        ]))), encoding='utf-8')
    bars = {
        '512000': _bars(step=0.1),
        '510300': _bars(step=-0.1),
        '000300': _bars(step=0.0),
    }
    out = outcomes.review_run(str(run), db_path=str(tmp_path / 'ledger.sqlite3'),
                              bars_loader=lambda code: bars.get(code))
    assert out['data_date'] == '2026-12-08'
    assert out['hits'] == 2
    assert out['hit_rate'] == 1.0
    assert (run / 'review.json').exists()
    assert (run / 'review.md').exists()
