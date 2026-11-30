# -*- coding: utf-8 -*-
"""市场洞察触发检查 + 外部信息备案（给 agent 的搜索前置步骤）。

用法：
  python scripts/market_intel.py --run-dir data/runs/2026-11-27/xxxx   # 打印触发项
  python scripts/market_intel.py --check                                # 校验 market_intel.json
  python scripts/market_intel.py --write-json intel.json                # 把符合格式的搜索结果落盘

约定：外部信息只作背景，不改变系统规则结论；每条必须有 title/source/date/url。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from etfquant import config, market_insight  # noqa: E402

INTEL = os.path.join(config.ROOT, 'data', 'live', 'market_intel.json')


def _load(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _market_from_run(run_dir):
    page = _load(os.path.join(run_dir, 'page_data.json'))
    if not page:
        return None
    m = page.get('market') or {}
    # page_data 里已有 pulse/fundflow/national_team/candidates；heat/flow 也在
    for kind in ('national_etf', 'national_flow'):
        doc = _load(os.path.join(config.ROOT, 'data', 'live', kind + '.json'))
        if doc:
            m[kind] = doc
    m['intel'] = _load(INTEL)
    return m


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--run-dir', help='run 目录（读 page_data.json）')
    ap.add_argument('--check', action='store_true', help='校验 market_intel.json')
    ap.add_argument('--write-json', help='把 JSON 文件复制为 data/live/market_intel.json')
    args = ap.parse_args(argv)

    if args.write_json:
        doc = _load(args.write_json)
        if not doc or not isinstance(doc.get('items'), list) or not doc['items']:
            print('格式错误：需要 {"checked_at": "...", "items": [{"title","source","date","url"}]}')
            return 2
        for i, item in enumerate(doc['items']):
            if not item.get('title') or not item.get('source'):
                print('第 %d 条缺 title/source' % (i + 1))
                return 2
        os.makedirs(os.path.dirname(INTEL), exist_ok=True)
        with open(INTEL, 'w', encoding='utf-8') as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        print('已写入', INTEL, '共', len(doc['items']), '条')
        return 0

    if args.check:
        doc = _load(INTEL)
        if not doc:
            print('未找到', INTEL, '（本轮未做外部搜索）')
            return 0
        print('外部信息：%d 条，check_at=%s' % (len(doc.get('items') or []),
                                            doc.get('checked_at')))
        for item in doc.get('items') or []:
            print(' -', item.get('title'), '|', item.get('source'), '|', item.get('date'))
        return 0

    if not args.run_dir:
        print('需要 --run-dir 或 --check/--write-json')
        return 2
    market = _market_from_run(args.run_dir)
    if not market:
        print('读不到 page_data.json：', args.run_dir)
        return 2
    syn = market_insight.synthesize(market)
    print('综合判断：%s（%s 分）' % (syn.get('stance'), syn.get('score')))
    trig = syn.get('triggers') or []
    if not trig:
        print('本轮未触发外部搜索。')
        return 0
    print('触发外部搜索（请 web_search 后写 market_intel.json）：')
    for t in trig:
        print(' - %s：%s（%s）' % (t['id'], t['label'], t.get('value')))
    print('写入示例：python scripts/market_intel.py --write-json intel.json')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
