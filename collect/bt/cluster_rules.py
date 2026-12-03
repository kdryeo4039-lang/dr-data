"""지표센세 강의 순서대로 층을 얹은 백테스트 (조건은 돌리기 전에 고정, 결과 보고 안 바꿈)
층: ① 피보 클러스터(2강) ② + 날봉 방향(CORE 1탄 7선) ③ + 날봉 매물대 근처(3화) — 진입·손절·익절은 4화
- 대파동: 4시간봉 지그재그(p_big) 확정 저점 → 그 뒤 최고가(갱신되면 따라감). 하락은 반대.
- 소파동·소소파동: 대파동 안의 1시간봉 지그재그(p_small) 저점 중, 앞 고점에서 가장 크게 빠진 저점 → 같은 끝점(대파동 끝).
  소소는 소파동 저점 뒤에서 같은 방식. (2강: "가장 유의미한 하락이 나온 저점")
- 레벨 0.236~0.886(1 제외). 끝점 이후 이미 닿은 레벨은 '쓴 레벨'로 제외. 서로 다른 파동 레벨 2개 이상이 0.3% 안에 모이면 클러스터.
- 진입: 아직 안 쓴 클러스터에 1시간봉이 닿고, 클러스터 하단 위(숏은 상단 아래)로 마감 → 그 종가 (4화 "지지받고 마감")
- 손절: 클러스터 밖으로 1시간봉 마감(판단) + 하드 스탑 = 클러스터 밖 가장 가까운 0.886, 없으면 클러스터 끝 0.4% 밖. 1R = 진입~하드 스탑.
- 익절: 파동 끝점(고점·저점) 전량. 손익비 1.5 미만 패스.
- 날봉 방향(CORE 1탄, 사이트 coreState와 같은 규칙): 추세 → 그 방향만 / 횡보 → 박스 상단 30% 숏, 하단 30% 롱 / 판정 중 → 쉼
사용: python cluster_rules.py 이름 bt_data/BTC_USDT.json bt_data/ETH_USDT.json"""
import json, sys, os, datetime as dt, collections, bisect
from fib_rules import zz, boxes_daily, stats, FM, FT
R_LV = [.236, .382, .5, .618, .705, .786, .886]

def core_states(D):
    """마감된 날봉마다 CORE 상태: 리스트 [(그 날봉 마감 시각, st, d, box)]"""
    C = [b[4] for b in D]; n = len(D); s7 = [None] * n
    for i in range(6, n): s7[i] = sum(C[i - 6:i + 1]) / 7
    side = lambda x: 1 if C[x] > s7[x] else -1
    sl = lambda x: 1 if s7[x] > s7[x - 1] else -1
    hi = lambda a, b: max(D[i][2] for i in range(a, b + 1)); lo = lambda a, b: min(D[i][3] for i in range(a, b + 1))
    st = None; d = n_ = t0 = x0 = 0; box = None; out = []
    for x in range(8, n):
        sd = side(x)
        if not st:
            if sd == sl(x) and sd == side(x - 1) and sd == sl(x - 1): st, d, t0 = 'T', sd, x
        elif st == 'T':
            if sd == -d: st, n_, x0 = 'X', 1, x
        elif st == 'X':
            if sd == -d:
                n_ += 1
                if n_ >= 3:
                    st = 'R'; a = max(t0, x0 - 15)
                    box = (hi(x0, x), lo(a, x)) if d < 0 else (hi(a, x), lo(x0, x))
            else: st = 'T'
        elif st == 'R':
            c = C[x]
            if c > box[0] or c < box[1]: st, d, n_, x0 = 'B', (1 if c > box[0] else -1), 1, x
        else:
            c = C[x]; out_ = c > box[0] if d > 0 else c < box[1]
            if out_:
                n_ += 1
                if n_ >= 3: st, t0 = 'T', x0
            elif (c < box[1]) if d > 0 else (c > box[0]): d, n_, x0 = -d, 1, x
            else: st = 'R'
        out.append((D[x][0] + 86400, st, d, box))
    return out

def detect_ob(B, per, n=5, mn=.0025, mx=.005):
    """사이트 DR OB와 같은 규칙: 같은 색 캔들 n개 연속 → 그 직전 캔들. 몸통 끝에서 몸통 크기만큼(최소 0.25%~최대 0.5%).
    종가로 뚫리면 무효. 반환: [알게 된 시각(n번째 봉 마감), 방향, 상단, 하단, 무효 시각]"""
    out = []; bear = bull = 0
    for i, b in enumerate(B):
        for o in out:
            if o[4] is None and i > o[5] + n and ((o[1] < 0 and b[4] > o[2]) or (o[1] > 0 and b[4] < o[3])): o[4] = b[0] + per
        bear = bear + 1 if b[4] < b[1] else 0; bull = bull + 1 if b[4] > b[1] else 0
        if (bear == n or bull == n) and i - n >= 0:
            c = B[i - n]; bt, bb = max(c[1], c[4]), min(c[1], c[4]); th = min(mx, max(mn, (bt - bb) / c[4]))
            out.append([b[0] + per, -1, bt, bt * (1 - th), None, i - n] if bear == n else [b[0] + per, 1, bb * (1 + th), bb, None, i - n])
    return out

def allow_of(cs, price):
    if not cs: return set()
    _, st, d, box = cs
    if st == 'T': return {1 if d > 0 else -1}
    if st == 'R' and box:
        p = (price - box[1]) / (box[0] - box[1]) if box[0] > box[1] else .5
        return {-1} if p >= .7 else {1} if p <= .3 else set()
    return set()

def run(c, data, p_big, p_small, use_dir=False, use_box=False, tol=.003, rr_min=1.5, box_tol=.005, use_ob=False, split=False):
    H = data['iv']['1h']; H4 = data['iv']['4h']; D1 = data['iv']['1d']
    big = sorted((t + 14400, k, px, tp) for t, k, px, tp in zz(H4, p_big))     # 4H봉 마감 뒤에 확정으로 봄
    small = sorted((t + 3600, k, px, tp) for t, k, px, tp in zz(H, p_small))
    CS = core_states(D1); cs_t = [x[0] for x in CS]
    BX = boxes_daily(D1)
    OB4 = detect_ob(H4, 14400)
    alive = lambda o, t: o[0] <= t + 3600 and (o[4] is None or o[4] > t + 3600)
    tix = {b[0]: i for i, b in enumerate(H)}
    bi = si = 0; lastBig = {1: None, -1: None}; smallP = []      # 확정된 극점
    ext = {1: None, -1: None}      # 대파동 끝: 롱파동이면 (최고가, 시각), 숏파동이면 (최저가, 시각)
    since = {1: None, -1: None}    # 끝점 이후 최저가(롱) / 최고가(숏) — 쓴 레벨 판정용
    trades = []; pos = None; cache = {}
    def make_waves(d, A, tA, tB):
        # 소파동·소소파동: 대파동 안(tA < 극점 < tB)의 작은 반대 극점 중 앞 고점(저점)에서 가장 크게 되돌린 것
        cand = [(tp, px) for (tp, k, px) in smallP if k == -d and tA < tp < tB]
        def pick(cs, start_t):
            best = None
            for tp, px in cs:
                if any(abs(px - a) / a < .002 for a in used_a): continue     # 대파동 시작점과 같은 가격(쌍바닥 등)이면 같은 파동
                seg = H[tix.get(start_t, 0):tix.get(tp, 0) + 1]
                if not seg: continue
                pk = max(x[2] for x in seg) if d > 0 else min(x[3] for x in seg)
                v = (pk - px) * d
                if v > 0 and (best is None or v > best[0]): best = (v, tp, px)
            return best
        waves = [('대', A)]; used_a = [A]
        s1 = pick(cand, tA)
        if s1:
            waves.append(('소', s1[2])); used_a.append(s1[2])
            s2 = pick([x for x in cand if x[0] > s1[1]], s1[1])
            if s2: waves.append(('소소', s2[2]))
        return waves
    for i, b in enumerate(H):
        t, o, h, l, cl = b[0], b[1], b[2], b[3], b[4]
        exited = False
        if pos:   # 포지션 관리 (같은 봉 안 순서는 불리하게)
            d = pos['d']; rr_ = lambda X, fx: ((X - pos['E']) * d - FT * pos['E'] - fx * X) / pos['ru']
            if pos['tp1hit']:   # 1차 익절 뒤: 본절 또는 완익
                if (l <= pos['E']) if d > 0 else (h >= pos['E']): X, fx, why = pos['E'], FT, '1차 + 본절'
                elif (h >= pos['tp']) if d > 0 else (l <= pos['tp']): X, fx, why = pos['tp'], FM, '1차 + 완익'
                else: X = None
                if X is not None:
                    pos.update(xT=t + 3600, X=X, why=why, R=.5 * pos['r1'] + .5 * rr_(X, fx)); trades.append(pos); pos = None; exited = True
            else:
                if (l <= pos['hard']) if d > 0 else (h >= pos['hard']): X, fx, why = pos['hard'], FT, '하드 스탑'
                elif pos['tp1'] and ((h >= pos['tp1']) if d > 0 else (l <= pos['tp1'])):
                    pos['tp1hit'] = True; pos['r1'] = rr_(pos['tp1'], FM); X = None
                    if (l <= pos['E']) if d > 0 else (h >= pos['E']):      # 같은 봉에 본절가도 닿았으면 나머지는 본절
                        pos.update(xT=t + 3600, X=pos['E'], why='1차 + 본절(같은 봉)', R=.5 * pos['r1'] + .5 * rr_(pos['E'], FT)); trades.append(pos); pos = None; exited = True
                elif (h >= pos['tp']) if d > 0 else (l <= pos['tp']): X, fx, why = pos['tp'], FM, '익절'
                elif (cl < pos['bot']) if d > 0 else (cl > pos['top']): X, fx, why = cl, FT, '마감 손절'
                else: X = None
                if X is not None and pos:
                    pos.update(xT=t + 3600, X=X, why=why, R=rr_(X, fx)); trades.append(pos); pos = None; exited = True
        if pos is None and not exited:
            ci = bisect.bisect_right(cs_t, t + 3600) - 1
            alw = allow_of(CS[ci] if ci >= 0 else None, cl) if use_dir else {1, -1}
            for d in (1, -1):
                if d not in alw or not lastBig[-d] or not ext[d]: continue
                A, tA = lastBig[-d]; Bp, tB = ext[d]
                if (Bp - A) / A * d < p_big: continue
                ck = (d, tA, tB, len(smallP))
                if ck in cache: waves = cache[ck]
                else:
                    waves = cache[ck] = make_waves(d, A, tA, tB)
                if len(waves) < 2: continue
                reached = since[d]
                lv = [(Bp - (Bp - a) * r, nm, r) for nm, a in waves for r in R_LV]
                free = sorted((x for x in lv if (x[0] < reached if d > 0 else x[0] > reached)), key=lambda x: -x[0] * d)   # 가까운 것부터
                clusters = []; g = []
                for x in free:
                    if g and abs(x[0] - g[0][0]) / g[0][0] > tol:
                        if len({y[1] for y in g}) >= 2: clusters.append(g)
                        g = []
                    g.append(x)
                if g and len({y[1] for y in g}) >= 2: clusters.append(g)
                if not clusters: continue
                g = clusters[0]; top = max(x[0] for x in g); bot = min(x[0] for x in g)
                touched = (l <= top) if d > 0 else (h >= bot)
                held = (cl >= bot and cl > l) if d > 0 else (cl <= top and cl < h)
                if not (touched and held): continue
                E = cl
                beyond = [x[0] for x in lv if x[2] == .886 and ((x[0] < bot) if d > 0 else (x[0] > top))]
                hard = (max(beyond) if d > 0 else min(beyond)) if beyond else (bot * (1 - .004) if d > 0 else top * (1 + .004))
                ru = abs(E - hard) + FT * E + FT * hard
                rr = (abs(Bp - E) - FT * E - FM * Bp) / ru
                if rr < rr_min or (Bp - E) * d <= 0: continue
                if use_box:
                    lo_z, hi_z = bot * (1 - box_tol), top * (1 + box_tol)
                    if not any(te <= t + 3600 and any(lo_z <= v <= hi_z for v in (bt_, bb_, (bt_ + bb_) / 2)) for te, bt_, bb_ in BX): continue
                if use_ob:   # 같은 방향 4H OB가 클러스터와 겹침 (롱은 +OB, 숏은 -OB)
                    if not any(o[1] == d and alive(o, t) and o[3] <= top * (1 + tol) and o[2] >= bot * (1 - tol) for o in OB4): continue
                tp1 = None
                if split:    # 1차 익절 = 반대쪽 첫 근거 (반대 방향 4H OB, 날봉 매물대 0.5·끝) 중 1R 이상 떨어진 가장 가까운 것
                    risk = abs(E - hard); cands = [o[3] if d > 0 else o[2] for o in OB4 if o[1] == -d and alive(o, t)]
                    for te, bt_, bb_ in BX:
                        if te <= t + 3600: cands += [(bt_ + bb_) / 2, bt_ if d > 0 else bb_]
                    cands = [x for x in cands if (x - E) * d >= risk and (Bp - x) * d > 0]
                    if cands: tp1 = min(cands) if d > 0 else max(cands)
                pos = dict(c=c, d=d, sd='롱' if d > 0 else '숏', eT=t + 3600, E=E, top=top, bot=bot, hard=hard, tp=Bp, ru=ru, rr=rr, tp1=tp1, tp1hit=False, r1=0,
                           parts=' + '.join(f'{x[1]} {x[2]}' for x in g))
                break
        # 이 봉 반영: 끝점·쓴 레벨 갱신 → 확정된 극점 반영
        for d in (1, -1):
            if ext[d] is None: continue
            if (h > ext[d][0]) if d > 0 else (l < ext[d][0]): ext[d] = (h if d > 0 else l, t); since[d] = (l if d > 0 else h)   # 끝점 갱신 = 다시 긋기
            else: since[d] = min(since[d], l) if d > 0 else max(since[d], h)
        while bi < len(big) and big[bi][0] <= t + 3600:
            _, k, px, tp = big[bi]; bi += 1
            lastBig[k] = (px, tp); dd = -k      # 저점 확정(k=-1) → 상승 파동 시작
            ext[dd] = (h, t) if dd > 0 else (l, t); since[dd] = l if dd > 0 else h
        while si < len(small) and small[si][0] <= t + 3600:
            _, k, px, tp = small[si]; si += 1; smallP.append((tp, k, px))
    return trades

if __name__ == '__main__':
    name, files = sys.argv[1], sys.argv[2:]
    D = {}
    for f in files:
        x = json.load(open(f)); D[x['info'].get('name') or os.path.basename(f)[:-5]] = x
    GRID = [(.10, .03), (.15, .05), (.20, .07)]
    LAYERS = [('① 피보 클러스터 + 1H 마감', False, False, False), ('② + 날봉 방향 (CORE)', True, False, False), ('③ + 날봉 방향 + 날봉 매물대 근처', True, True, False),
              ('④ 피보 클러스터 + 4H OB 겹침', False, False, True), ('⑤ 전부: 클러스터 + 4H OB + 날봉 방향 + 매물대', True, True, True)]
    EXITS = [(False, '익절 = 파동 끝 전량'), (True, '분할: 반대쪽 첫 근거에서 절반 → 본절, 나머지 파동 끝')]
    lines = ['# 강의 순서 층 쌓기 백테스트 (원R · 1R = 진입~하드 스탑)', '',
             '기간: ' + ', '.join(f"{c} {dt.datetime.utcfromtimestamp(d['iv']['1h'][0][0]):%Y-%m-%d}~{dt.datetime.utcfromtimestamp(d['iv']['1h'][-1][0]):%Y-%m-%d} ({d.get('src', 'Gate')})" for c, d in D.items()), '']
    res = []
    for (lab0, ud, ub, uo), (sp, el) in [(L, E) for E in EXITS for L in LAYERS]:
        lab = f'{lab0} · {el}'
        lines += [f'## {lab}', '', '| 대파동 % (4H) | 소파동 % (1H) | 건수 | 승률 | 합계R | 평균R | PF | 최대낙폭 | 큰 3건 빼면 | 평균 손실 | 연도별 | 종목별 | 롱 / 숏 |',
                  '|---|---|---|---|---|---|---|---|---|---|---|---|---|']
        for pb, ps in GRID:
            tr = [t for c, d in D.items() for t in run(c, d, pb, ps, ud, ub, use_ob=uo, split=sp)]
            s = stats(tr); yr = collections.defaultdict(float)
            for t in tr: yr[dt.datetime.utcfromtimestamp(t['xT']).strftime('%y')] += t['R']
            by = {c[:3]: round(sum(t['R'] for t in tr if t['c'] == c), 1) for c in D}
            sd = {k: round(sum(t['R'] for t in tr if t['sd'] == k), 1) for k in ('롱', '숏')}
            why = collections.Counter(t['why'] for t in tr)
            res.append(dict(layer=lab, p_big=pb, p_small=ps, stats=s, year=dict(yr), by=by, side=sd, why=dict(why), trades=tr))
            if not s['n']: lines.append(f'| {pb*100:.0f} | {ps*100:.0f} | 0 |||||||||||'); continue
            lines.append(f"| {pb*100:.0f} | {ps*100:.0f} | {s['n']} | {s['win']}% | {s['totR']:+.1f} | {s['avgR']:+.2f} | {s['pf']} | {s['dd']} | {s['top3off']:+.1f} | {s['avgLoss']} | "
                         + ' '.join(f"{y}:{v:+.0f}" for y, v in sorted(yr.items())) + ' | ' + ' '.join(f"{k}:{v:+.0f}" for k, v in by.items()) + f" | {sd['롱']:+.0f} / {sd['숏']:+.0f} |")
        lines.append('')
    os.makedirs('bt_res', exist_ok=True)
    open(f'bt_res/{name}.md', 'w').write('\n'.join(lines) + '\n'); json.dump(res, open(f'bt_res/{name}.json', 'w'), ensure_ascii=False)
    print('\n'.join(lines))
