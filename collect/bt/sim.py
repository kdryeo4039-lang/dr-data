"""백테스트 시뮬레이션: run.py가 기록한 시점별 판정·자리로 주문을 흉내 낸다.
진입: limit = 자리 가운데 지정가를 미리 걸어 둠 / confirm = 자리에 닿은 1H가 자리 안(되돌림 쪽)에서 마감하면 그 종가에 진입, 밖에서 마감하면 취소
손절: k=None 이면 사이트 그대로(자리 끝 + max(0.15%, ½·1H ATR)), k=숫자면 자리 끝 + max(0.15%, k·ATR)
공통: 1차 절반 익절 후 본절 · 2차(완익) · 2차 없으면 1차 전량 · 같은 봉 안 순서는 불리하게 · 손익비 1.5 미만 패스
규칙(rules=True): 종목당 1포지션 · 하루(KST) 3회·−2R · 4H 역추세 ½R · 3연패 뒤 2연승까지 ½R"""
import json, sys, os, datetime as dt, collections
FM, FT = 0.0002, 0.0005
KST = dt.timezone(dt.timedelta(hours=9))
day = lambda T: dt.datetime.fromtimestamp(T, KST).strftime('%Y-%m-%d')

def load(files):
    S = collections.defaultdict(dict)
    for f in files:
        d = json.load(open(f))
        for s in d['steps']: S[d['c']][s['T']] = s
    H = {c: {b[0]: b for b in json.load(open(f'bt_data/{c}.json'))['iv']['1h']} for c in S}
    for c in H:   # 스윙(피벗) 고점·저점: 좌우 3봉보다 높은/낮은 꼬리
        L = [H[c][t] for t in sorted(H[c])]; piv = []
        for i in range(3, len(L) - 3):
            hi, lo = L[i][2], L[i][3]
            if hi >= max(x[2] for x in L[i-3:i+4]): piv.append((L[i][0], 1, hi))
            if lo <= min(x[3] for x in L[i-3:i+4]): piv.append((L[i][0], -1, lo))
        H[c]['_piv'] = piv
    return S, H

def box_sl(H, c, T, d, bot, top, look=240):
    # 자리를 품은 1H 매물대 박스: 자리 가격대를 지나간 봉들이 뭉친 가장 최근 구간(봉 사이 공백 3개 이하, 4봉 이상)을 꼬리까지 묶음
    # 숏이면 박스 상단(꼬리 끝) 위, 롱이면 하단 아래 + 0.1%
    ts = [t for t in range(T - look * 3600, T, 3600) if t in H[c]]
    lo_z, hi_z = bot * 0.998, top * 1.002
    hit = [t for t in ts if H[c][t][3] <= hi_z and H[c][t][2] >= lo_z]
    if not hit: return None
    run = [hit[-1]]
    for t in reversed(hit[:-1]):
        if run[-1] - t <= 4 * 3600: run.append(t)
        else: break
    if len(run) < 4: return None
    span = [H[c][t] for t in range(min(run), max(run) + 3600, 3600) if t in H[c]]
    bh, bl = max(x[2] for x in span), min(x[3] for x in span)
    if d < 0: return bh * 1.001 if bh > top else None
    return bl * 0.999 if bl < bot else None

def struct_sl(H, c, T, d, bot, top, look=120):
    # 숏: 자리 위에 있는 가장 가까운 스윙 고점 꼬리 + 0.1% / 롱: 자리 아래 가장 가까운 스윙 저점 - 0.1%
    # 피벗은 오른쪽 3봉이 확정돼야 보이므로 T-3h 이전 것만
    cand = [p for t, k, p in H[c]['_piv'] if T - look * 3600 <= t <= T - 4 * 3600 and k == -d and ((p > top) if d < 0 else (p < bot))]
    if not cand: return None
    x = min(cand) if d < 0 else max(cand)
    return x * (1.001 if d < 0 else 0.999)

def run(S, H, entry='limit', k=None, rules=True, rr_min=1.5, cstop=False, ctr=None):
    Ts = sorted({T for c in S for T in S[c]})
    st = {c: {'ord': None, 'pos': None} for c in S}
    trades, closed = [], []; T_now = [0]
    def streak_half():
        half, lr, wr = False, 0, 0
        for t in sorted((x for x in closed if x['xT'] <= T_now[0]), key=lambda x: x['xT']):
            if t['R'] < 0: lr += 1; wr = 0; half = half or lr >= 3
            elif t['R'] > 0:
                wr += 1; lr = 0
                if half and wr >= 2: half = False
        return half
    def today_stats(T):
        d = day(T); tt = [t for t in trades if t['eT'] < T and day(t['eT']) == d]
        return len(tt), sum(t['Racc'] for t in tt if 'xT' in t and t['xT'] <= T)
    def close(c, p, T, X, fx, why, frac):
        r = ((X - p['E']) * p['dir'] - p['fe'] * p['E'] - fx * X) / p['ru']
        p['parts'].append((frac, r, why)); p['left'] -= frac
        if p['left'] <= 1e-9:
            R = sum(f * r for f, r, _ in p['parts']); t = p['t']
            t.update(xT=T + 3600, R=R, Racc=R * t['mult'], out=' + '.join(w for _, _, w in p['parts']))
            closed.append(t); st[c]['pos'] = None
    def mkSL(w, E):
        if k in ('swing', 'box') and w['top']:
            x = (box_sl if k == 'box' else struct_sl)(H, w['c'], w['T'], w['dir'], w['bot'], w['top'])
            if x: return x
            return w['top'] + max(E * 0.0015, w['atr']) if w['dir'] < 0 else w['bot'] - max(E * 0.0015, w['atr'])
        if k is None or not w['top']: return w['SL']
        buf = max(E * 0.0015, k * w['atr'])
        return w['top'] + buf if w['dir'] < 0 else w['bot'] - buf
    def open_pos(c, w, T, fill, fe, Tstart):
        SL = mkSL(w, w['E']) if entry == 'limit' else mkSL(w, fill)
        d = w['dir']
        if (SL - fill) * d >= 0 or not w['tg'] or (w['tg'] - fill) * d <= 0: return None
        ru = abs(fill - SL) + fe * fill + FT * SL
        net = (abs(w['tg'] - fill) - fe * fill - FM * w['tg']) / ru
        if net < rr_min: return None
        mult = min(w['m4'], 0.5 if streak_half() else 1) if rules else 1
        t = dict(c=c, sd=w['sd'], g=w['g'], eT=T, E=fill, SL=SL, tg=w['tg'], tg2=w['tg2'], mult=mult, net=net, ctr=w.get('ctr', False))
        trades.append(t)
        st[c]['pos'] = dict(t=t, dir=d, E=fill, SL=SL, tg=w['tg'], tg2=w['tg2'], fe=fe, ru=ru, left=1.0, parts=[], tp1=False, eT=Tstart, bot=w['bot'], top=w['top'])
        return st[c]['pos']
    for T in Ts:
        T_now[0] = T
        for c in S:
            s = S[c].get(T); b = H[c].get(T)
            if s is None or b is None: continue
            o_, h_, l_, c_ = b[1], b[2], b[3], b[4]
            X = st[c]
            if X['pos'] is None:
                want = None
                for sd in ('롱', '숏'):
                    v = s.get(sd)
                    if not v or v[2] <= 0 or v[0] not in ('wait', 'go'): continue
                    v = list(v) + [0] * (13 - len(v))
                    isctr = sd not in s.get('a', [])
                    if isctr and not (ctr and v[12]): continue      # 날봉 반대 단타는 ctr(½R·1R)일 때만
                    if want and not want['ctr'] and isctr: continue
                    want = dict(sd=sd, dir=1 if sd == '롱' else -1, g=v[1], E=v[2], SL=v[3], tg=v[4], tg2=v[5], m4=(ctr if isctr else v[7]), bot=v[8], top=v[9], atr=v[10], c=c, T=T, ctr=isctr)
                if want and rules:
                    n, dR = today_stats(T)
                    if n >= 3 or dR <= -2: want = None
                X['ord'] = want
            p = X['pos']
            if X['ord'] and p is None:
                w = X['ord']; d = w['dir']; E = w['E']
                if entry == 'limit':
                    fill = None
                    if d < 0 and h_ >= E: fill, fe = (o_, FT) if o_ > E else (E, FM)
                    elif d > 0 and l_ <= E: fill, fe = (o_, FT) if o_ < E else (E, FM)
                    if fill is not None:
                        p = open_pos(c, w, T, fill, fe, T)
                        if p and ((h_ >= p['SL']) if d < 0 else (l_ <= p['SL'])): close(c, p, T, p['SL'], FT, '손절', 1.0)
                        elif p and ((c_ <= p['tg']) if d < 0 else (c_ >= p['tg'])):
                            # 체결 뒤 종가가 1차 익절을 넘었으면 체결 뒤에 익절가를 지난 것 (Gemini 지적 반영). 나머지는 다음 봉부터
                            if p['tg2'] and (p['tg2'] - p['tg']) * d > 0: close(c, p, T, p['tg'], FM, '1차', 0.5); p['tp1'] = True; p['SL'] = p['E']
                            else: close(c, p, T, p['tg'], FM, '1차 전량', 1.0)
                        elif p and cstop and p['top'] and ((c_ > p['top']) if d < 0 else (c_ < p['bot'])): close(c, p, T, c_, FT, '마감 손절', 1.0)
                        X['ord'] = None; continue
                else:
                    bot, top = (w['bot'], w['top']) if w['top'] else (E, E)
                    touched = h_ >= bot if d < 0 else l_ <= top
                    if touched:
                        ok = c_ <= top if d < 0 else c_ >= bot
                        if ok: open_pos(c, w, T + 3600, c_, FT, T + 3600)
                        X['ord'] = None; continue
            p = X['pos']
            if p and p['eT'] <= T:
                d = p['dir']
                if (h_ >= p['SL']) if d < 0 else (l_ <= p['SL']):
                    close(c, p, T, p['SL'], FT, '본절' if p['tp1'] else '손절', p['left']); continue
                if not p['tp1'] and ((l_ <= p['tg']) if d < 0 else (h_ >= p['tg'])):
                    if p['tg2'] and (p['tg2'] - p['tg']) * d > 0:
                        close(c, p, T, p['tg'], FM, '1차', 0.5); p['tp1'] = True; p['SL'] = p['E']
                        if (h_ >= p['E']) if d < 0 else (l_ <= p['E']):
                            close(c, p, T, p['E'], FT, '본절(같은 봉)', p['left'])
                        continue
                    else:
                        close(c, p, T, p['tg'], FM, '1차 전량', 1.0); continue
                if cstop and not p['tp1'] and p['top'] and ((c_ > p['top']) if d < 0 else (c_ < p['bot'])):
                    close(c, p, T, c_, FT, '마감 손절', p['left']); continue
                if p['tp1'] and st[c]['pos'] and ((l_ <= p['tg2']) if d < 0 else (h_ >= p['tg2'])):
                    close(c, p, T, p['tg2'], FM, '완익', p['left'])
    return [t for t in trades if 'xT' in t]

def stats(tr, key='Racc'):
    if not tr: return {'n': 0}
    R = [t[key] for t in sorted(tr, key=lambda x: x['xT'])]; eq = pk = dd = 0
    for r in R: eq += r; pk = max(pk, eq); dd = min(dd, eq - pk)
    w = [r for r in R if r > 0]; l = [r for r in R if r < 0]; ls = cur = 0
    for r in R: cur = cur + 1 if r < 0 else 0; ls = max(ls, cur)
    return {'n': len(R), 'win': round(len(w) / len(R) * 100, 1), 'avgR': round(sum(R) / len(R), 3), 'totR': round(sum(R), 2),
            'pf': round(sum(w) / -sum(l), 2) if l else None, 'maxDD_R': round(dd, 2), 'maxLoseStreak': ls,
            'avgWin': round(sum(w) / len(w), 2) if w else 0, 'avgLoss': round(sum(l) / len(l), 2) if l else 0}

def equity(tr, seed=3685.0, risk=0.01, step=None):
    base = bal = seed; curve = []
    for t in sorted(tr, key=lambda x: x['xT']):
        bal += t['Racc'] * base * risk
        if step and (bal >= base * (1 + step[0]) or bal <= base * (1 - step[1])): base = bal
        curve.append((t['xT'], round(bal, 2)))
    return curve

CONFIGS = []
for en, enl in (('limit', '지정가 미리'), ('confirm', '1H 마감 확인')):
    for k, cs, kl in ((None, False, '자리끝+½ATR'), ('swing', False, '직전 스윙 꼬리'), ('box', False, '1H 박스 바깥'), ('box', True, '1H 박스 바깥 + 자리 밖 마감 정리')):
        for ct, cl in ((None, '날봉 방향만'), (0.5, '반대 단타 ½R')):
            CONFIGS.append((f'{enl} · {kl} · {cl}', en, k, cs, ct))

if __name__ == '__main__':
    name, files = sys.argv[1], sys.argv[2:]
    S, H = load(files)
    F = int(os.environ.get('FROM', '0'))
    if F:
        for c in S: S[c] = {T: v for T, v in S[c].items() if T >= F}
    res = {'name': name, 'span': {c: [min(S[c]), max(S[c])] for c in S}, 'cfg': []}
    for lab, entry, k, cs, ct in CONFIGS:
        tr = run(S, H, entry, k, rules=True, cstop=cs, ctr=ct); raw = run(S, H, entry, k, rules=False, cstop=cs, ctr=ct)
        mon = collections.defaultdict(float)
        for t in tr: mon[day(t['xT'])[:7]] += t['Racc']
        r = {'label': lab, 'entry': entry, 'k': k, 'rules': stats(tr), 'raw': stats(raw, 'R'),
             'by': {c: stats([t for t in raw if t['c'] == c], 'R') for c in S},
             'side': {sd: stats([t for t in raw if t['sd'] == sd], 'R') for sd in ('롱', '숏')},
             'ctr': stats([t for t in raw if t.get('ctr')], 'R'),
             'grade': {g: stats([t for t in raw if t['g'] == g], 'R') for g in ('A', 'B')},
             'month': {m: round(v, 2) for m, v in sorted(mon.items())},
             'eq_fixed': equity(tr), 'eq_step': equity(tr, step=(0.2, 0.1)), 'trades': tr, 'trades_raw': raw}
        res['cfg'].append(r)
        print(name, lab, '| 규칙', json.dumps(r['rules'], ensure_ascii=False), '| 원R', json.dumps(r['raw'], ensure_ascii=False), {c: r['by'][c].get('totR') for c in S})
    os.makedirs('bt_res', exist_ok=True)
    json.dump(res, open(f'bt_res/{name}.json', 'w'), ensure_ascii=False)
