# -*- coding: utf-8 -*-
"""V3 架构回归：数据湖同步 + 因子 + 复盘快照。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from etfquant import config, factors, lake, review


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False)


def test_lake_sync_and_review(tmp_path, monkeypatch):
    monkeypatch.setattr(lake, 'ROOT', str(tmp_path))
    monkeypatch.setattr(lake, 'LAKE', str(tmp_path / 'data' / 'lake'))
    monkeypatch.setattr(lake, 'DB', str(tmp_path / 'data' / 'lake' / 'etfquant.db'))
    monkeypatch.setattr(lake, 'PARQUET', str(tmp_path / 'data' / 'lake' / 'parquet'))
    monkeypatch.setattr(lake, 'STATUS', str(tmp_path / 'data' / 'lake' / 'status.json'))
    monkeypatch.setattr(config, 'ROOT', str(tmp_path))

    run = tmp_path / 'data' / 'runs' / '2026-12-09' / '140000_abcd1234'
    _write(str(run / 'context.json'), dict(
        meta=dict(data_date='2026-12-09', run_date='2026-12-10',
                  snapshot_hash='sha256:x'),
        portfolio=dict(positions=[dict(symbol='510300', name='沪深300ETF',
                                       category='宽基', weight=0.2)]),
        assets=[dict(symbol='510300', name='沪深300ETF', asset_class='宽基',
                     quote_source='tencent', recent_bars=[
                         dict(date='2026-12-0%d' % (i + 1), open=1 + i * 0.01,
                              high=1.02 + i * 0.01, low=0.99 + i * 0.01,
                              close=1 + i * 0.01, volume=100, amount=100)
                         for i in range(6)])]))
    _write(str(run / 'manifest.json'), dict(run_id='140000_abcd1234',
                                            status='APPROVED', provider='agent',
                                            created_at='2026-12-10 14:00:00'))
    (run / 'report.md').write_text('# ok\n', encoding='utf-8')
    _write(str(tmp_path / 'data' / 'live' / 'feeds_health.json'), dict(
        checked_at='2026-12-10 14:00:00',
        chains=[dict(id='etf_daily', status='OK', primary_ok=True,
                     secondary_ok=True, channels=['腾讯'])]))
    with open(tmp_path / 'data' / 'plan_history.jsonl', 'w', encoding='utf-8') as f:
        f.write(json.dumps(dict(run_id='140000_abcd1234', data_date='2026-12-09',
                                status='APPROVED', targets=[], orders=[]),
                           ensure_ascii=False) + '\n')

    data = lake.sync_all(root=str(tmp_path))
    assert data['etfs'] == 1
    assert data['bars'] == 6
    assert data['runs'] == 1
    assert data['reports'] == 1
    assert data['feeds'] == 1

    fac = factors.compute()
    assert len(fac['factors']) == 1
    rev = review.build()
    assert len(rev['runs']) == 1
    assert len(rev['reports']) == 1
