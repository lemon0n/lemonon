# -*- coding: utf-8 -*-
"""V3 平台只读 API（可选）：把数据湖、因子、复盘、报告暴露给工作台/外部看板。

依赖 fastapi/uvicorn；未安装时 `python -m etfquant.cli api` 会提示安装。
只读，不触发交易；默认绑定 127.0.0.1。
"""
from __future__ import annotations

import json
import os

from . import config, factors, lake, review, upstream
from .providers import public, quantmind


def create_app():
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware

    app = FastAPI(title='ETF Research Platform V3', version='3.0')
    app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_methods=['*'],
                       allow_headers=['*'])

    @app.get('/api/health')
    def health():
        return dict(ok=True, service='etfquant-v3', root=config.ROOT)

    @app.get('/api/lake')
    def lake_summary():
        return lake.summary()

    @app.get('/api/factors')
    def factor_list():
        return factors.load()

    @app.get('/api/review')
    def review_list():
        return review.load()

    @app.get('/api/upstream')
    def upstream_list():
        return upstream.load()

    @app.get('/api/remote/status')
    def remote_status():
        return quantmind.status()

    @app.get('/api/public/status')
    def public_status():
        return public.status()

    @app.get('/api/quotes/status')
    def quotes_status():
        path = os.path.join(config.ROOT, 'data', 'live', 'feeds_health.json')
        try:
            with open(path, encoding='utf-8') as f:
                feeds = json.load(f)
        except (OSError, ValueError):
            feeds = None
        return dict(local=feeds, public=public.status(),
                    remote=quantmind.status(), lake=lake.summary())

    @app.get('/api/runs')
    def runs():
        conn = lake.connect()
        try:
            return [dict(zip(('run_id', 'data_date', 'trade_date', 'status'),
                             r)) for r in conn.execute(
                'SELECT run_id,data_date,trade_date,status FROM research_run '
                'ORDER BY data_date DESC LIMIT 50')]
        finally:
            conn.close()

    @app.get('/api/reports')
    def reports():
        conn = lake.connect()
        try:
            return [dict(zip(('report_id', 'trade_date', 'status', 'title', 'path'),
                             r)) for r in conn.execute(
                'SELECT report_id,trade_date,status,title,path FROM report '
                'ORDER BY trade_date DESC LIMIT 50')]
        finally:
            conn.close()

    @app.get('/api/schedule')
    def schedule():
        conn = lake.connect()
        try:
            return [dict(zip(('stage', 'started_at', 'ended_at', 'status', 'detail'),
                             r)) for r in conn.execute(
                'SELECT stage,started_at,ended_at,status,detail FROM schedule_run '
                'ORDER BY id DESC LIMIT 50')]
        finally:
            conn.close()

    @app.get('/api/market')
    def market():
        path = os.path.join(config.ROOT, 'data', 'live', 'market.json')
        try:
            with open(path, encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return dict(available=False, reason='market.json 未生成')
    return app


def serve(host='127.0.0.1', port=8010):
    try:
        import uvicorn
    except Exception:
        print('未安装 uvicorn：pip install fastapi uvicorn', flush=True)
        return 2
    uvicorn.run(create_app(), host=host, port=port, log_level='info')
    return 0
