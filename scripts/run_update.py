# -*- coding: utf-8 -*-
"""唯一更新入口：跑一次完整决策，刷新 web/index.html 与 analysis_packet.json。

用法:
  python3 scripts/run_update.py                # 实时取数（默认），失败自动降级
  python3 scripts/run_update.py --strict       # 非 OK 状态（降级/弃权/演示）退出码 1
  python3 scripts/run_update.py --json         # 机器可读输出（供 agent / workflow 解析）
  python3 scripts/run_update.py --push         # 生成后提交并推送（用本机 IP 取数）
  python3 scripts/run_update.py --verify       # 只做发布前校验（不重新取数）

退出码: 0 正常 · 1 strict 下状态非 OK · 2 运行异常 · 3 推送失败 · 4 校验失败
"""
import os
import sys
import json
import argparse
import subprocess

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))
from etfquant import config, packet, pipeline  # noqa: E402

# 只提交「本次运行生成的页面与状态」；实时数据留在本地，避免仓库里出现旧行情。
PRODUCTS = ['web/index.html', 'web/analysis_packet.json', 'data/last_run.json']
# 持仓分析产物：只有本地跑过 analyze_positions.py 才存在，存在才纳入同一次提交
OPTIONAL_PRODUCTS = ['docs/持仓分析报告.md', 'data/packets/positions_packet.json']


def git_push(r):
    """提交并推送产物。只 add 指定产物文件，绝不动其他改动。"""
    def run(*args):
        return subprocess.run(args, cwd=config.ROOT, capture_output=True, text=True)

    if not run('git', 'remote').stdout.strip():
        print('未配置 git remote，跳过推送。', file=sys.stderr)
        return 3
    extra = [p for p in OPTIONAL_PRODUCTS if os.path.exists(os.path.join(config.ROOT, p))]
    run('git', 'add', *PRODUCTS, *extra)
    if run('git', 'diff', '--cached', '--quiet').returncode == 0:
        print('产物与上次一致，跳过提交')
        return 0
    msg = 'chore: 更新 %s（%s · %s）' % (r['data_date'] or '—', r['status'],
                                        '实时' if not r['degraded'] else '降级')
    c = run('git', 'commit', '-m', msg)
    if c.returncode != 0 and 'identity' in (c.stderr or c.stdout).lower():
        # 本地没配 author 时临时注入身份，不改动任何 git 配置
        c = run('git', '-c', 'user.name=etfquant-bot',
                '-c', 'user.email=etfquant-bot@users.noreply.github.com',
                'commit', '-m', msg)
    if c.returncode != 0:
        print('提交失败：%s' % (c.stderr or c.stdout).strip(), file=sys.stderr)
        return 3
    p = run('git', 'push')
    if p.returncode != 0:
        # 生成期间远端被每日流水线推进过：拉一次再推。
        # -X ours 表示冲突时保留远端版本 —— 远端也是同一流程生成的产物，
        # 取哪份数据等价；这样产物冲突不会把仓库留在 rebase 中间态。
        print('推送被拒，拉取远端后重试')
        run('git', 'fetch', 'origin', 'main')
        rb = run('git', 'rebase', '-X', 'ours', 'origin/main')
        if rb.returncode != 0:
            run('git', 'rebase', '--abort')
            print('与远端产物冲突且无法自动合并：%s'
                  % (rb.stderr or rb.stdout).strip(), file=sys.stderr)
            return 3
        p = run('git', 'push')
    if p.returncode != 0:
        print('推送失败：%s' % (p.stderr or p.stdout).strip(), file=sys.stderr)
        return 3
    print('已推送：%s' % msg)
    return 0


def _feeds_summary():
    """读取数据链体检结果（不重新探测），放进 last_run 供 runner/页面排查。"""
    path = os.path.join(config.ROOT, 'data', 'live', 'feeds_health.json')
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return dict(checked_at=doc.get('checked_at'), summary=doc.get('summary'),
                ok=doc.get('ok'), healthy=doc.get('healthy'),
                bad=[dict(id=c['id'], name=c['name'], status=c['status'])
                     for c in doc.get('chains') or []
                     if c.get('status') in ('FAIL', 'FALLBACK')])


def write_manifest(r):
    """data/last_run.json：给 agent / 监控判断「今天有没有跑成功、数据是哪天、什么状态」。"""
    path = os.path.join(config.ROOT, 'data', 'last_run.json')
    config.ensure_dirs(os.path.dirname(path))
    payload = {
        'ok': r.get('ok', r['status'] in ('OK', 'DEGRADED')),
        'status': r['status'],
        'ran_at': pipeline.now_tz().strftime('%Y-%m-%d %H:%M:%S'),
        'mode': r.get('mode', 'live'),
        'data_date': r['data_date'],
        'run_date': r.get('run_date'),
        'expected_data_date': r.get('expected_data_date'),
        'data_stale': r.get('data_stale', False),
        'quote_dates': r.get('quote_dates', {}),
        'stale_assets': r.get('stale_assets', []),
        'degraded': r['degraded'], 'synthetic': r.get('synthetic', False),
        'levels': r['levels'], 'level_count': r['level_count'],
        'action_count': r['action_count'],
        'orders': r['orders'],
        'skipped': r['skipped'],
        'fallback': r['source'].get('fallback', []),
        'source': r['source'],
        'validation': r.get('validation'),
        'feeds': _feeds_summary(),
        'research': r.get('research'),
        'run_id': r.get('run_id'),
        # V2：区分“确定性 packet/页面 run”与“研究 run”，两者不再是同一个 id。
        'research_run_id': r.get('research_run_id') or r.get('run_id'),
        'packet_run_id': r.get('packet_run_id') or r.get('run_id'),
        'packet_input_hash': r.get('packet_input_hash') or r.get('input_hash'),
        'input_hash': r.get('input_hash'),
        'config_hash': r.get('config_hash'),
        'html': r['html'],
    }
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return path


def verify_products():
    """校验页面、数据包与运行清单来自同一次运行，并复跑数据包不变量。"""
    root = config.ROOT
    paths = dict(packet=os.path.join(root, 'web', 'analysis_packet.json'),
                 manifest=os.path.join(root, 'data', 'last_run.json'),
                 html=os.path.join(root, 'web', 'index.html'))
    errors, warnings = [], []
    for name, path in paths.items():
        if not os.path.exists(path):
            errors.append('缺少发布产物：%s' % name)
    if errors:
        return dict(ok=False, errors=errors, warnings=warnings)

    pkt = json.load(open(paths['packet'], encoding='utf-8'))
    man = json.load(open(paths['manifest'], encoding='utf-8'))
    with open(paths['html'], encoding='utf-8') as f:
        html = f.read()

    import re
    # V2：直接解析内嵌 DASHBOARD，不再用脆弱的正则。
    m = re.search(r'window\.DASHBOARD\s*=\s*(\{.*?\});\s*</script>', html, re.S)
    dash = json.loads(m.group(1)) if m else {}
    html_packet = ((dash.get('packet') or {}).get('run_id'))
    html_research = (((dash.get('research') or {}).get('meta') or {}).get('run_id'))
    html_research_hash = (((dash.get('research') or {}).get('meta') or {}).get('snapshot_hash'))
    packet_id = pkt.get('run_id')
    manifest_packet = man.get('packet_run_id') or man.get('run_id')
    manifest_research = man.get('research_run_id') or man.get('run_id')
    ids = dict(packet=packet_id, manifest_packet=manifest_packet, html_packet=html_packet,
               manifest_research=manifest_research, html_research=html_research)
    if packet_id and manifest_packet and packet_id != manifest_packet:
        errors.append('产物不同源：packet 与 last_run.packet_run_id 不一致 %s' % ids)
    if packet_id and html_packet and packet_id != html_packet:
        errors.append('产物不同源：packet 与 html.packet 不一致 %s' % ids)
    if manifest_research and html_research and manifest_research != html_research:
        errors.append('产物不同源：last_run.research_run_id 与 html.research 不一致 %s' % ids)
    if not html_packet:
        errors.append('页面内没有可解析的 packet.run_id')
    if man.get('packet_input_hash') and pkt.get('input_hash') \
            and man['packet_input_hash'] != pkt['input_hash']:
        errors.append('运行清单 packet_input_hash 与数据包 input_hash 不一致')
    elif not man.get('packet_input_hash') and man.get('input_hash') and pkt.get('input_hash') \
            and man['input_hash'] != pkt['input_hash']:
        errors.append('运行清单与数据包 input_hash 不一致')
    if man.get('research_run_id') and html_research_hash \
            and man.get('input_hash') and man['input_hash'] != html_research_hash:
        errors.append('页面 research 快照哈希与 last_run.input_hash 不一致')
    chk = packet.validate_packet(pkt, cfg=config.cfg())
    errors.extend(chk['errors'])
    warnings.extend(chk['warnings'])
    if not man.get('ok'):
        warnings.append('最近一次运行状态为 %s' % man.get('status'))
    return dict(ok=not errors, errors=errors, warnings=warnings,
                run_id=packet_id, ids=ids)


def research_enabled():
    """自动内嵌研究层的条件：只对「有本地模型端点」的模式生效。

    provider=agent（默认）时研究由操作者代理完成，用 run_research --prepare/--finish，
    不在这里偷偷跑；provider=mock 只在测试里用。
    """
    try:
        from etfquant.llm import policy as llm_policy
        s = llm_policy.settings()
        return bool(s.get('enabled')) and s.get('provider') == 'openai_compatible'
    except Exception:
        return False


def run_research(r, collected):
    """在确定性页面之后跑一次 LLM 研究，并把结果并回页面与数据包。

    失败只降级：页面照常发布（数据更新不受影响），研究状态标 LLM_FAILED，
    绝不把规则模板包装成新的模型建议（执行书 0.4）。
    """
    from etfquant import config, packet, webgen
    from etfquant.llm import integration

    state = dict(status='SKIPPED', run_id=None, violations=0, error=None,
                 run_dir=None, provider=None)
    try:
        res = integration.run(collected)
        payload = res['payload']
        state.update(status=payload['meta']['status'], run_id=res['run_id'],
                     run_dir=res['run_dir'], provider=res['provider'],
                     violations=len((payload.get('final') or {}).get('violations') or []))
        integration.attach_to_data(collected['data'], payload)
        dq = (payload.get('meta') or {}).get('data_quality') or {}
        if dq.get('degraded'):
            r['degraded'] = True
            if r.get('status') == 'OK':
                r['status'] = 'DEGRADED'
            r['source'].update(live=False, degraded=True,
                               synthetic=bool(dq.get('synthetic')),
                               fallback=list(dq.get('fallback') or r['source'].get('fallback') or []))
        r.update(data_stale=bool(dq.get('data_stale')),
                 expected_data_date=(payload.get('meta') or {}).get('expected_data_date'),
                 quote_dates=dict(dq.get('quote_dates') or {}),
                 stale_assets=list(dq.get('stale_assets') or []),
                 synthetic=bool(dq.get('synthetic')))
        pkt = collected.get('packet') or {}
        if dq.get('degraded'):
            pkt['status'] = 'DEGRADED'
            pkt.setdefault('data_quality', {}).update(
                status='DEGRADED', research_quality=dq,
                stale_fields=sorted(set(list((pkt.get('data_quality') or {}).get('stale_fields') or []) +
                                           [x.get('symbol') for x in dq.get('stale_assets') or []])),
                expected_data_date=(payload.get('meta') or {}).get('expected_data_date'),
                quote_dates=dict(dq.get('quote_dates') or {}))
        pkt.setdefault('extras', {})['research'] = dict(
            status=state['status'], run_id=state['run_id'],
            trade_date=payload['meta']['trade_date'],
            executable=payload['meta']['executable'],
            risk_status=(payload.get('final') or {}).get('risk_status'))
        # 页面与数据包必须来自同一次运行：研究结果内嵌后再渲染一次，不重新取数
        out = webgen.render(collected['data'], collected.get('cfg'))
        r['html'], r['html_bytes'] = out['path'], out['bytes']
        packet.write(pkt, archive_dir=os.path.join(config.ROOT, 'data', 'runs'),
                     path=os.path.join(config.WEB, 'analysis_packet.json'))
        r['research'] = state
        return state
    except Exception as exc:                     # 研究失败不得阻断发布
        state.update(status='LLM_FAILED', error='%s: %s' % (type(exc).__name__, exc))
        r['research'] = state
        print('研究层未完成（%s），页面按确定性结果发布' % state['error'],
              file=sys.stderr)
        return state


def _attach_holdings_bars(collected):
    """V3：把持仓日线并入页面载荷，页面不再完全依赖第三方 JSONP。"""
    if not os.environ.get('POSITIONS_PASSPHRASE'):
        return False
    try:
        from etfquant import webgen
        from etfquant.portfolio import holdings
        from etfquant.llm import context as context_mod
        held = holdings.load(config.cfg())
        if not held:
            return False
        as_of = ((held.get('snapshot') or {}).get('as_of') or
                 ((collected.get('meta') or {}).get('data_date') or ''))
        bars = {}
        for code, frame in (held.get('bars_by_code') or {}).items():
            rows = context_mod._bars(frame, 260, as_of)
            if rows:
                bars[str(code)] = rows
        if not bars or collected.get('data') is None:
            return False
        collected['data']['holdings_bars'] = bars
        out = webgen.render(collected['data'], collected.get('cfg'))
        return out
    except Exception as exc:
        print('持仓日线并入页面失败（不阻断）：%s' % exc, file=sys.stderr)
        return False


def main():
    ap = argparse.ArgumentParser(description='ETF 决策平台 · 单次更新')
    ap.add_argument('--strict', action='store_true',
                    help='状态非 OK 时退出码 1（供 CI 使用）')
    ap.add_argument('--json', action='store_true', help='输出机器可读 JSON')
    ap.add_argument('--push', action='store_true', help='生成后 commit + push 产物')
    ap.add_argument('--verify', action='store_true', help='只校验已生成的 analysis_packet')
    ap.add_argument('--research', dest='research', action='store_true', default=None,
                    help='运行 LLM 研究决策层（默认按 config/llm.yaml 自动判断）')
    ap.add_argument('--no-research', dest='research', action='store_false',
                    help='本次跳过研究层，只更新确定性页面')
    a = ap.parse_args()

    if a.verify:
        chk = verify_products()
        print(json.dumps(chk, ensure_ascii=False, indent=2))
        return 0 if chk['ok'] else 4

    want_research = research_enabled() if a.research is None else a.research
    collected = {}

    try:
        r = pipeline.run(collect=collected.update)
    except Exception as e:
        if a.json:
            print(json.dumps({'ok': False, 'status': 'ERROR', 'error': str(e)},
                             ensure_ascii=False))
        else:
            print('运行失败：%s' % e)
        return 2

    out = _attach_holdings_bars(collected)
    if out:
        r['html'], r['html_bytes'] = out['path'], out['bytes']

    if want_research:
        run_research(r, collected)

    manifest = write_manifest(r)

    if a.json:
        slim = {k: v for k, v in r.items() if k not in ('source',)}
        slim['source'] = {k: r['source'][k] for k in
                          ('live', 'degraded', 'synthetic', 'premium_ok', 'fallback', 'freshness')}
        print(json.dumps(slim, ensure_ascii=False))
    else:
        print('已生成 %s（%.1f KB）' % (r['html'], r['html_bytes'] / 1024))
        print('状态 %s · 运行日 %s · 行情日 %s · 来源 %s · 标的 %s 只 · 动作 %s'
              % (r['status'], r.get('run_date') or r['date'], r['data_date'] or '—',
                 '实时' if not r['degraded'] else '降级',
                 r['levels'], r['action_count']))
        if r.get('data_stale'):
            print('行情日期过期或缺失：预期 %s；不得标为实时'
                  % (r.get('expected_data_date') or '未知'))
        if r['skipped']:
            print('已跳过（缺行情）：%s' % '、'.join(r['skipped']))
        if r['source']['fallback']:
            print('降级明细：')
            for x in r['source']['fallback']:
                print('  - %s' % x)
        print('清单：%s' % manifest)

    if not r['validation']['ok']:
        print('发布前校验未通过：%s' % '；'.join(r['validation']['errors']),
              file=sys.stderr)
        return 4

    if a.push:
        code = git_push(r)
        if code:
            return code

    if a.strict and r['status'] != 'OK':
        print('strict：状态 %s（非 OK），按失败处理' % r['status'], file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
