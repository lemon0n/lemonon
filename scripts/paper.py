# -*- coding: utf-8 -*-
"""纸面交易账本入口。

  python scripts/paper.py init
  python scripts/paper.py execute --run-dir data/runs/<date>/<run>
  python scripts/paper.py snapshot --date 2026-12-08 --prices '{"512000":0.464}'
  python scripts/paper.py review --run-dir data/runs/<date>/<run>
  python scripts/paper.py status
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from etfquant import config
from etfquant.paper import ledger, review as review_mod
from etfquant.portfolio import positions


def _orders_from_run(run_dir: str):
    path = os.path.join(run_dir, 'orders.json')
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            return json.load(f).get('orders') or []
    path = os.path.join(run_dir, '06_final_plan.json')
    with open(path, encoding='utf-8') as f:
        return json.load(f).get('orders') or []


def main() -> int:
    ap = argparse.ArgumentParser(description='纸面交易账本')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('init', help='用现有持仓/现金初始化')
    ex = sub.add_parser('execute', help='按订单草案执行纸面成交')
    ex.add_argument('--run-dir', required=True)
    ex.add_argument('--date', default='')
    sn = sub.add_parser('snapshot', help='按价格估值并写净值')
    sn.add_argument('--date', required=True)
    sn.add_argument('--prices', default='', help='JSON 字符串或 JSON 文件路径')
    rv = sub.add_parser('review', help='计划 vs 纸面成交')
    rv.add_argument('--run-dir', required=True)
    sub.add_parser('status', help='账户状态')
    a = ap.parse_args()

    cfg = config.cfg()
    if a.cmd == 'init':
        port = positions.load(cfg)
        if not port or not port.get('rows'):
            print('持仓不可用：需要 POSITIONS_PASSPHRASE 或 positions/positions.csv',
                  file=sys.stderr)
            return 2
        out = ledger.init_from_positions(port, cfg)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    if a.cmd == 'execute':
        orders = _orders_from_run(a.run_dir)
        plan = os.path.join(a.run_dir, '06_final_plan.json')
        date = a.date
        if not date and os.path.exists(plan):
            with open(plan, encoding='utf-8') as f:
                date = str(json.load(f).get('trade_date') or '')
        date = date or __import__('datetime').date.today().isoformat()
        out = ledger.execute(orders, trade_date=date,
                             run_id=os.path.basename(a.run_dir.rstrip('/\\')),
                             cfg=cfg)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    if a.cmd == 'snapshot':
        prices = {}
        if a.prices:
            if os.path.exists(a.prices):
                with open(a.prices, encoding='utf-8') as f:
                    prices = json.load(f)
            else:
                prices = json.loads(a.prices)
        out = ledger.snapshot(a.date, {str(k): float(v) for k, v in prices.items()})
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    if a.cmd == 'review':
        out = review_mod.review(a.run_dir)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    print(json.dumps(ledger.status(), ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
