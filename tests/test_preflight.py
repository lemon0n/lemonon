# -*- coding: utf-8 -*-
"""预检：市场数据日缺失/不匹配时阻断；无持仓只是 warning。"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from etfquant import preflight


def test_missing_market_blocks(tmp_path):
    out = preflight.run(root=str(tmp_path), as_of='2026-12-09 16:00:00')
    assert out['ok'] is False
    assert 'market_present' in out['blocking']


def test_matching_market_passes(tmp_path):
    live = tmp_path / 'data' / 'live'
    live.mkdir(parents=True)
    (live / 'market.json').write_text(json.dumps(
        dict(meta=dict(data_date='2026-12-09'))), encoding='utf-8')
    (live / 'feeds_health.json').write_text(json.dumps(
        dict(summary=dict(OK=1), bad=[])), encoding='utf-8')
    out = preflight.run(root=str(tmp_path), as_of='2026-12-09 16:00:00')
    assert out['ok'] is True
    assert out['expected_session'] == '2026-12-09'
