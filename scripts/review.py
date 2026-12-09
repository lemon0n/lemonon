# -*- coding: utf-8 -*-
"""复盘入口：python scripts/review.py --run-dir data/runs/<date>/<run>"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from etfquant.review import outcomes


def main() -> int:
    ap = argparse.ArgumentParser(description='运行复盘')
    ap.add_argument('--run-dir', required=True)
    a = ap.parse_args()
    out = outcomes.review_run(a.run_dir)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
