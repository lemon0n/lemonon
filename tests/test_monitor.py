# -*- coding: utf-8 -*-
"""监控：RankIC/PSI 与事件去重、告警 dry-run。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from etfquant import notify
from etfquant.monitor import core


def test_rank_ic_direction():
    assert core.rank_ic([1, 2, 3, 4], [0.01, 0.02, 0.03, 0.04]) > 0.9
    assert core.rank_ic([1, 2, 3, 4], [0.04, 0.03, 0.02, 0.01]) < -0.9
    assert core.rank_ic([1, 1, 1], [0.1, 0.2, 0.3]) is None


def test_psi_identical_zero_and_shift_positive():
    base = list(range(20))
    assert core.psi(base, base) == 0.0
    assert core.psi(base, [x + 10 for x in base]) > 0


def test_emit_dedupes_and_notify_dry_run(tmp_path):
    db = str(tmp_path / 'monitor.sqlite3')
    core.emit(date='2026-12-08', level='HIGH', code='X', message='m',
              db_path=db)
    core.emit(date='2026-12-08', level='HIGH', code='X', message='m',
              db_path=db)
    assert len(core.pending(db_path=db)) == 1
    out = notify.send([], webhook_url='')
    assert out['dry_run'] is True
