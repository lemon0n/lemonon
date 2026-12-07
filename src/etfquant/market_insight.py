# -*- coding: utf-8 -*-
"""市场洞察综合层：把大盘/资金/贡献度/国家队/候选/情绪汇总成一个结论。

只做确定性汇总（不预测），输出：
  score/stance       0-100 综合分 + 偏多/中性/偏空
  bullets[]          分组结论（指数、广度、资金、国家队、板块、候选）
  conflicts[]        数据之间的矛盾点
  scenarios[]        情景与对应动作（触发条件，不写概率）
  recommendation     内部结论 + 候选（受额度约束）
  triggers[]         需要外部搜索核实的触发项（供 agent 决定是否 web_search）
  refs[]             结论引用的数据块（可追溯）

不联网、不臆造：缺什么字段就跳过并在 data_gaps 里注明。
"""
from __future__ import annotations


def _n(v, default=None):
    try:
        if v is None or v == '':
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _pct(v):
    return '%+.2f%%' % v


def _yi(v):
    return '%+.1f 亿' % v


def _breadth(m):
    b = (m or {}).get('breadth') or {}
    up = _n(b.get('up_ratio'))
    adv = _n(b.get('advance'))
    dec = _n(b.get('decline'))
    zt, dt = _n(b.get('limit_up')), _n(b.get('limit_down'))
    if zt is not None and zt > 800:      # 明显不是“涨停家数”口径，按缺失处理
        zt = None
    if dt is not None and dt > 800:
        dt = None
    return dict(up_ratio=up, advance=adv, decline=dec,
                limit_up=zt, limit_down=dt,
                amount=_n(b.get('amount_yi')))


def _pulse(m):
    p = (m or {}).get('pulse') or {}
    inds = p.get('indices') or []
    pcts = [_n(x.get('pct')) for x in inds if _n(x.get('pct')) is not None]
    avg = sum(pcts) / len(pcts) if pcts else None
    amt = p.get('amount') or {}
    today = _n(amt.get('today'))
    prev = _n(amt.get('prev_same'))
    chg = ((today - prev) / prev * 100) if today and prev else None
    lim = p.get('limit') or {}
    return dict(avg_pct=avg, amount=today, amount_chg_pct=chg,
                zt=_n(lim.get('zt')), zb=_n(lim.get('zb')), dt=_n(lim.get('dt')),
                seal=_n(lim.get('seal')), phase=p.get('phase'),
                fetched_at=p.get('fetched_at'))


def _flow(m):
    f = (m or {}).get('fundflow') or {}
    inds = f.get('indices') or {}
    latest = {}
    for name, v in inds.items():
        lm = (v or {}).get('latest') or {}
        latest[name] = dict(main=_n(lm.get('main')), super=_n(lm.get('super')),
                            large=_n(lm.get('large')))
    vals = [x['main'] for x in latest.values() if x['main'] is not None]
    avg_main = sum(vals) / len(vals) if vals else None
    sec = f.get('sectors') or {}
    return dict(latest=latest, avg_main=avg_main,
                inflow=sec.get('inflow') or [], outflow=sec.get('outflow') or [],
                fetched_at=f.get('fetched_at'))


def _national(m):
    ne = (m or {}).get('national_etf') or {}
    t = ne.get('totals') or {}
    nf = (m or {}).get('national_flow') or {}
    latest = nf.get('latest') or {}
    rot = ((m or {}).get('national_team') or {}).get('rotation') or []
    return dict(verdict=t.get('verdict'), ratio=_n(t.get('ratio')),
                amount=_n(t.get('amount_yi')), net=_n(t.get('net_yi')),
                surge=_n(t.get('surge')), phase=ne.get('phase'),
                quote_date=ne.get('quote_date'),
                wj_date=latest.get('date'), wj_net_sub=_n(latest.get('net_sub_yi')),
                wj_w=_n(latest.get('w'), None), wj_team=_n(latest.get('net_team_yi')),
                rotation=rot)


def _sector_contrib(m):
    heat = (m or {}).get('heat') or []
    flow = {(x.get('sector') or ''): x for x in ((m or {}).get('flow') or [])}
    total = sum(max(0.0, _n(x.get('cap'), 0) or 0) for x in heat) or 1.0
    rows = []
    for x in heat:
        cap = max(0.0, _n(x.get('cap'), 0) or 0)
        chg = _n(x.get('chg'), 0) or 0
        rows.append(dict(name=x.get('name'), chg=chg, cap=cap,
                         contrib=cap / total * chg,
                         turnover=_n((flow.get(x.get('name')) or {}).get('turnover'))))
    rows.sort(key=lambda r: r['contrib'], reverse=True)
    return rows


def _candidates(m):
    pool = ((m or {}).get('candidates') or {}).get('funds') or []
    return pool


def _score(parts):
    """按可用权重归一化到 0-100。"""
    items = [(v, w) for v, w in parts if v is not None]
    if not items:
        return None
    total_w = sum(w for _, w in items)
    return round(sum(v * w for v, w in items) / total_w, 1)


def synthesize(market):
    m = market or {}
    b = _breadth(m)
    p = _pulse(m)
    f = _flow(m)
    nat = _national(m)
    sec = _sector_contrib(m)
    cands = _candidates(m)
    rg = (m.get('regime') or {})
    sent = (m.get('sentiment') or {})
    ns = (m.get('news_sentiment') or {})
    gaps = []

    # ---------- 分项打分（0-100，越高越偏多） ----------
    score_parts = []
    if b['up_ratio'] is not None:
        score_parts.append((b['up_ratio'], 0.20))
    else:
        gaps.append('涨跌家数')
    if p['avg_pct'] is not None:
        score_parts.append((max(0, min(100, 50 + p['avg_pct'] * 12)), 0.20))
    else:
        gaps.append('指数分时')
    if p['amount_chg_pct'] is not None:
        score_parts.append((max(0, min(100, 50 + p['amount_chg_pct'] * 1.2)), 0.10))
    if f['avg_main'] is not None:
        score_parts.append((max(0, min(100, 50 + f['avg_main'] / 6)), 0.20))
    else:
        gaps.append('主力资金')
    if p['zt'] is not None and p['dt'] is not None:
        score_parts.append((max(0, min(100, 50 + (p['zt'] - p['dt'] * 3) * 0.8)), 0.10))
    if nat['verdict'] and nat['ratio'] is not None:
        score_parts.append(({'强信号': 80, '有迹象': 65, '活跃但证据不足': 50,
                             '放量但方向不对': 35, '未放量': 45}.get(nat['verdict'], 50), 0.10))
    if sent.get('score') is not None:
        score_parts.append((max(0, min(100, _n(sent.get('score'), 50))), 0.10))
    elif ns.get('score') is not None:
        score_parts.append((max(0, min(100, 50 + (_n(ns.get('score'), 0) - 50) * 0.6)), 0.10))
    score = _score(score_parts)
    if score is None:
        return dict(available=False, gaps=gaps + ['核心数据'],
                    reason='市场概况核心数据不足，暂不生成综合判断')
    stance = '偏多' if score >= 60 else ('偏空' if score < 40 else '中性')
    confidence = round(min(1.0, len(score_parts) / 6.0), 2)

    # ---------- 分组结论 ----------
    bullets = []
    if p['avg_pct'] is not None or p['amount'] is not None:
        txt = []
        if p['avg_pct'] is not None:
            txt.append('主要指数平均 %s' % _pct(p['avg_pct']))
        if p['amount'] is not None:
            txt.append('两市成交 %.0f 亿' % p['amount'])
        if p['amount_chg_pct'] is not None:
            txt.append('较昨日同时点 %s' % _pct(p['amount_chg_pct']))
        bullets.append(dict(k='指数与量能', v='，'.join(txt) or '—'))
    if b['up_ratio'] is not None or b['limit_up'] is not None:
        txt = []
        if b['up_ratio'] is not None:
            txt.append('上涨占比 %.1f%%' % b['up_ratio'])
        if b['limit_up'] is not None:
            txt.append('涨停 %d / 跌停 %d' % (b['limit_up'], b['limit_down'] or 0))
        bullets.append(dict(k='广度与情绪', v='，'.join(txt) or '—'))
    if f['avg_main'] is not None:
        top_in = '、'.join('%s %+.0f 亿' % (x.get('name'), _n(x.get('main_yi'), 0))
                          for x in f['inflow'][:3]) or '—'
        top_out = '、'.join('%s %+.0f 亿' % (x.get('name'), _n(x.get('main_yi'), 0))
                           for x in f['outflow'][:3]) or '今日无净流出'
        bullets.append(dict(k='资金', v='指数主力均值 %s；流入 %s；流出 %s'
                            % (_yi(f['avg_main']), top_in, top_out)))
    if nat['verdict']:
        bits = ['实时结论「%s」' % nat['verdict']]
        if nat['ratio'] is not None:
            bits.append('放量 %.2f×' % nat['ratio'])
        if nat['net'] is not None:
            bits.append('主动净买入 %s' % _yi(nat['net']))
        if nat['wj_team'] is not None:
            bits.append('wj 最新国家队约 %.0f 亿（%s）' % (nat['wj_team'], nat['wj_date']))
        if nat['rotation']:
            flags = [x.get('flag') for x in nat['rotation'] if x.get('flag') not in (None, '—')]
            if flags:
                bits.append('份额：' + '、'.join(flags[:3]))
        bullets.append(dict(k='国家队', v='；'.join(bits)))
    if sec:
        top = sec[:3]
        bullets.append(dict(k='贡献度', v='；'.join('%s %+.2fpp' % (x['name'], x['contrib'])
                                                  for x in top) or '—'))
    if cands:
        ready = [x for x in cands if x.get('rs5') is not None and x.get('rs20') is not None]
        if ready:
            best = max(ready, key=lambda x: (_n(x.get('rs20'), -999)))
            bullets.append(dict(k='候选池', v='%d 只候选；20 日相对最强：%s（%s）'
                                % (len(cands), best.get('name'), best.get('sector'))))

    # ---------- 矛盾点 ----------
    conflicts = []
    if p['avg_pct'] is not None and p['avg_pct'] > 0.5 and f['avg_main'] is not None and f['avg_main'] < 0:
        conflicts.append('指数在涨但主力资金净流出：上涨可能由中小单/情绪推动，持续性存疑')
    if p['avg_pct'] is not None and p['avg_pct'] > 1 and b['up_ratio'] is not None and b['up_ratio'] < 40:
        conflicts.append('指数涨幅明显但上涨家数不足 40%%：指数强、个股弱，结构分化')
    if nat['verdict'] == '强信号' and nat['net'] is not None and nat['net'] <= 0:
        conflicts.append('国家队放量但主动净买入为负：放量方向与结论不一致')
    if p['amount_chg_pct'] is not None and p['amount_chg_pct'] < -10 and p['avg_pct'] is not None and p['avg_pct'] > 1:
        conflicts.append('缩量上涨：量能跟不上，反弹持续性需要次日验证')
    regime_txt = str(rg.get('regime') or '')
    if stance == '偏多' and '下行' in regime_txt:
        conflicts.append('综合分偏多（%s）但阶段仍是「%s」：短线情绪修复与中期趋势不一致，'
                         '推荐只作观察，不据此加总仓' % (score, regime_txt))
    if stance == '偏空' and '上行' in regime_txt:
        conflicts.append('综合分偏空（%s）但阶段仍是「%s」：先按趋势持有，避免情绪化减仓'
                         % (score, regime_txt))
    if nat.get('quote_date') and p.get('fetched_at') and nat['quote_date'][:10] != p['fetched_at'][:10]:
        conflicts.append('国家队行情日 %s 与大盘抓取日不同：国家队结论按行情日口径解读'
                         % nat['quote_date'])

    # ---------- 情景 ----------
    scenarios = []
    if stance == '偏多':
        scenarios = [
            dict(name='放量延续', trigger='成交额继续高于昨日且主线板块资金净流入扩大',
                 action='持有为主，候选人只在额度内分批，不追高'),
            dict(name='冲高回落', trigger='指数回吐当日一半涨幅且主力资金转负',
                 action='不新增；已到目标权重的仓位按规则减'),
            dict(name='跌破关键均线', trigger='基准收盘跌破 MA20',
                 action='回到防守，现金优先'),
        ]
    elif stance == '偏空':
        scenarios = [
            dict(name='弱势延续', trigger='指数再创阶段新低且成交额萎缩',
                 action='保持低仓/现金，不抄底'),
            dict(name='超跌反弹', trigger='指数收复 MA5 且主力资金转正',
                 action='只做已有持仓的减仓窗口，不新开方向'),
            dict(name='政策/外部冲击', trigger='出现重大消息面变化（需外部搜索核实）',
                 action='先核对来源与影响，再决定是否调整'),
        ]
    else:
        scenarios = [
            dict(name='区间震荡', trigger='指数在 MA20 附近反复，成交额无明显方向',
                 action='不追涨杀跌；候选只观察，不新增仓位'),
            dict(name='向上突破', trigger='放量站稳 MA20 且主线资金持续流入',
                 action='按额度分批，优先候选池中 20 日相对最强方向'),
            dict(name='向下破位', trigger='跌破区间下沿且主力资金净流出扩大',
                 action='降仓/现金，保留已确认的减仓动作'),
        ]

    # ---------- 推荐（内部结论，不生成订单） ----------
    ready = [x for x in cands
             if (_n(x.get('rs5')) or 0) > 0 and (_n(x.get('rs20')) or 0) > 0]
    ready.sort(key=lambda x: (_n(x.get('rs20'), -999)), reverse=True)
    if stance == '偏多' and ready:
        rec = '环境偏多、候选池有 %d 只 5/20 日双正；可在额度内优先关注 %s，但不追高，' \
              '具体仓位以目标仓位表为准。' % (len(ready), '、'.join(x.get('name') for x in ready[:3]))
    elif stance == '偏空':
        rec = '环境偏空：不建议新开方向，优先执行防守与现金管理；候选只观察。'
    else:
        rec = '环境中性：候选等确认（5/20 日双正且板块评级 B+ 再考虑），不提前下注。'
    if rg.get('regime'):
        rec += ' 当前阶段「%s」，仓位区间 %s~%s%%。' % (
            rg.get('regime'),
            rg.get('fit_lo') if rg.get('fit_lo') is not None else '—',
            rg.get('fit_hi') if rg.get('fit_hi') is not None else '—')

    # ---------- 外部搜索触发 ----------
    triggers = []
    if p['avg_pct'] is not None and abs(p['avg_pct']) >= 2:
        triggers.append(dict(id='index_move', label='指数平均涨跌≥2%',
                             value=round(p['avg_pct'], 2)))
    if b['up_ratio'] is not None and (b['up_ratio'] >= 70 or b['up_ratio'] <= 30):
        triggers.append(dict(id='breadth_extreme', label='涨跌家数极端（上涨占比≥70% 或 ≤30%）',
                             value=round(b['up_ratio'], 1)))
    if nat['verdict'] == '强信号':
        triggers.append(dict(id='national_surge', label='国家队强信号', value=nat['verdict']))
    if f['avg_main'] is not None and abs(f['avg_main']) >= 200:
        triggers.append(dict(id='flow_extreme', label='主力资金单日极端（|均值|≥200 亿）',
                             value=round(f['avg_main'], 1)))
    if sec and abs(sec[0]['contrib']) >= 1.5:
        triggers.append(dict(id='contrib_extreme', label='单板块贡献度≥1.5pp',
                             value=round(sec[0]['contrib'], 2)))
    intel = (m.get('intel') or {})
    intel_items = intel.get('items') or []

    return dict(
        available=True,
        score=score,
        stance=stance,
        confidence=confidence,
        bullets=bullets,
        conflicts=conflicts,
        scenarios=scenarios,
        recommendation=rec,
        triggers=triggers,
        intel_intent=dict(required=bool(triggers),
                          done=bool(intel_items),
                          checked_at=intel.get('checked_at'),
                          items=intel_items),
        refs=['market.pulse', 'market.fundflow', 'market.heat', 'market.national_etf',
              'market.national_flow', 'market.candidates', 'market.breadth'],
        gaps=gaps,
        generated_from=dict(pulse_at=(p.get('fetched_at') or ''),
                            fundflow_at=(f.get('fetched_at') or ''),
                            national_at=(nat.get('quote_date') or '')),
    )


def triggers_text(synth):
    """给 agent 的搜索提示（打印/写任务卡用）。"""
    trig = (synth or {}).get('triggers') or []
    if not trig:
        return ''
    return '；'.join('%s(%s)' % (t['label'], t.get('value')) for t in trig)
