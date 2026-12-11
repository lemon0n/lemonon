# -*- coding: utf-8 -*-
"""QuantMind 远程行情适配器（可选，HTTP 只读）。

前提：你有一个正在运行的 QuantMind API（本地 Docker 或公网），并拿到 token。
GitHub 仓库本身没有行情；行情由 QuantMind 的 QuantDB/数据网关提供。

环境变量：
    QUANTMIND_BASE_URL=http://127.0.0.1:8000
    QUANTMIND_TOKEN=<jwt/令牌，可选，按部署是否鉴权>
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime

import requests

from .. import lake

CACHE = os.path.join(lake.LAKE, 'remote', 'quantmind')


def _symbol(code: str, market: str = 'A') -> str:
    code = str(code).strip().upper()
    if '.' in code or market.upper() != 'A':
        return code
    # 上交所：5/6/9 开头；深交所：0/1/3 开头
    return code + ('.SH' if code[:1] in ('5', '6', '9') else '.SZ')


class QuantMindProvider:
    def __init__(self, base_url=None, token=None):
        self.base = (base_url or os.getenv('QUANTMIND_BASE_URL') or '').rstrip('/')
        self.token = token or os.getenv('QUANTMIND_TOKEN') or ''
        self.enabled = bool(self.base)

    def _headers(self):
        h = {'Accept': 'application/json', 'User-Agent': 'etfquant-v3'}
        if self.token:
            h['Authorization'] = 'Bearer %s' % self.token
        return h

    def _get(self, path, params=None, cache_name=None, timeout=20):
        if not self.enabled:
            return dict(ok=False, reason='未配置 QUANTMIND_BASE_URL', data=None)
        url = self.base + path
        try:
            r = requests.get(url, params=params or {}, headers=self._headers(), timeout=timeout)
            payload = r.json()
            ok = r.ok and (payload.get('success', True) is not False)
            doc = dict(ok=ok, url=url, params=params or {}, status=r.status_code,
                       fetched_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                       data=payload)
        except Exception as exc:
            doc = dict(ok=False, url=url, params=params or {},
                       fetched_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                       error='%s: %s' % (type(exc).__name__, exc), data=None)
        if cache_name:
            os.makedirs(CACHE, exist_ok=True)
            key = hashlib.sha1(json.dumps([cache_name, params or {}], sort_keys=True,
                                         ensure_ascii=False).encode()).hexdigest()[:12]
            path = os.path.join(CACHE, '%s-%s.json' % (cache_name, key))
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(doc, f, ensure_ascii=False, indent=2)
            doc['cache'] = path
        return doc

    def status(self):
        if not self.enabled:
            return dict(enabled=False, base=None,
                        reason='未配置 QUANTMIND_BASE_URL；V3 仍使用本地东财/腾讯行情')
        doc = self._get('/health', timeout=5)
        doc.update(enabled=True, base=self.base)
        return doc

    def overview(self, market='CN'):
        return self._get('/api/v1/market/overview', dict(market=market),
                         cache_name='overview')

    def kline(self, code, days=250, market='A', adjust='qfq'):
        return self._get('/api/v1/market/kline', dict(
            symbol=_symbol(code, market), market=market, period='daily',
            days=int(days), adjust=adjust), cache_name='kline')

    def sectors(self):
        return self._get('/api/v1/market/sectors', cache_name='sectors')

    def fund_flow(self):
        return self._get('/api/v1/market/fund-flow', cache_name='fund_flow')


def status():
    return QuantMindProvider().status()
