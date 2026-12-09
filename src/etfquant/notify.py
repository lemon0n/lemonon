# -*- coding: utf-8 -*-
"""告警出口：Feishu/WeCom Webhook（只发摘要，不发持仓明文）。"""
from __future__ import annotations

import json
import os
import urllib.request


def send(events: list[dict], webhook_url: str | None = None,
         timeout: int = 5) -> dict:
    url = webhook_url or os.environ.get('ALERT_WEBHOOK_URL') or ''
    if not url:
        return dict(dry_run=True, count=len(events), note='未配置 ALERT_WEBHOOK_URL')
    lines = ['[ETF 研究台告警]']
    for e in events[:10]:
        lines.append('- [%s] %s %s: %s' % (e.get('level'), e.get('date'),
                                          e.get('code'), e.get('message')))
    if len(events) > 10:
        lines.append('- 其余 %d 条见 monitor_events' % (len(events) - 10))
    body = json.dumps({'msg_type': 'text', 'content': {'text': '\n'.join(lines)}},
                      ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(url, data=body,
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return dict(dry_run=False, count=len(events), status=resp.status)
    except Exception as exc:
        return dict(dry_run=False, count=len(events), error=str(exc))
