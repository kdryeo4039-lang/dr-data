"""백테스트 시뮬레이션: run.py가 기록한 시점별 판정·자리로 실제 주문을 흉내 낸다.
모드 A(limit): 알림 받고 지정가를 미리 걸어 둠 — 판정이 바뀌면 주문 교체·취소
모드 B(confirm): 1H 마감 확인(진입 검토)이 뜬 다음 봉 시가에 시장가 진입
공통: 손절 조건부 시장가 · 1차 절반 익절 후 본절 · 2차(완익) · 같은 봉 안 순서는 불리하게(손절 먼저)
규칙: 종목당 포지션 1개 · 하루(KST) 3회·−2R 한도 · 4H 역추세 ½R · 3연패 뒤 2연승까지 ½R
사용: python sim.py 출력이름 bt_out/파일들..."""
import json, sys, os, datetime as dt, collections
FM, FT = 0.0002, 0.0005
KST = dt.timezone(dt.timedelta(hours=9))
day = lambda T: dt.datetime.fromtimestamp(T, KST).strftime('%Y-%m-%d')

def load(files):
    S = collections.defaultdict(dict)
    for f in files:
        d = json.load(open(f))
        for s in d['steps']: S[d['c']][s['T']] = s
    H = {}
    for c in S:
        bars = json.load(open(f'bt_data/{c}.json'))['iv']['1h']
        H[c] = {b[0]: b for b in bars}
    return S, H

def run(S, H, mode, use_limits=True):
    Ts = sorted({T for c in S for T in S[c]})
    st = {c: {'ord': None, 'pos': None} for c in S}
    trades, closed = [], []
    def streak_half():
        half, lr, wr = False, 0, 0
        for t in sorted(closed, key=lambda x: x['xT']):
            if t['R'] < 0: lr += 1; wr = 0; half = half or lr >= 3
            elif t['R'] > 0:
                wr += 1; lr = 0
                if half and wr >= 2: half = False
        return half
    def today_stats(T):
        d = day(T); tt = [t for t in trades if day(t['eT']) == d]
        return len(tt), sum(t['Racc'] for t in tt if 'xT' in t)
    def close(c, p, T, X, fx, why, frac=1.0):
        dirn = p['dir']; ru = p['ru']
        r = ((X - p['E']) * dirn - p['fe'] * p['E'] - fx * X) / ru
        p['parts'].append((frac, r, why))
        p['left'] -= frac
        if p['left'] <= 1e-9:
            R = sum(f * r for f, r, _ in p['parts'])
            t = p['t']; t.update(xT=T, R=R, Racc=R * t['mult'], out=' + '.join(w for _, _, w in p['parts']))
            closed.append(t); st[c]['pos'] = None
    for T in Ts:
        for c in S:
            s = S[c].get(T); b = H[c].get(T)
            if s is None or b is None: continue
            o_, h_, l_, c_ = b[1], b[2], b[3], b[4]
            X = st[c]
            # 1) 이 시점 판정으로 주문 결정 (포지션 없을 때만)
            if X['pos'] is None:
                want = None
                for sd in s.get('a', []):
                    v = s.get(sd)
                    if not v or v[2] <= 0: continue
                    k, g, E, SL, tg, tg2, stt, m4 = v
                    if k not in ('wait', 'go'): continue
                    if mode == 'confirm' and not (k == 'go' and stt == 'ok'): continue
                    want = dict(sd=sd, dir=1 if sd == '롱' else -1, g=g, E=E, SL=SL, tg=tg, tg2=tg2, m4=m4)
                if want and use_limits:
                    n, dR = today_stats(T)
                    if n >= 3 or dR <= -2: want = None
                if mode == 'limit':
                    X['ord'] = want
                elif want:
                    want['E'] = o_; X['ord'] = want  # 다음 봉 시가 시장가
                else:
                    X['ord'] = None
            # 2) 이번 1시간 봉으로 체결·청산
            if X['ord'] and X['pos'] is None:
                w = X['ord']; d = w['dir']; E = w['E']; fill = None
                if mode == 'confirm': fill, fe = o_, FT
                elif d < 0 and h_ >= E: fill, fe = (o_, FT) if o_ > E else (E, FM)
                elif d > 0 and l_ <= E: fill, fe = (o_, FT) if o_ < E else (E, FM)
                if fill is not None and (w['SL'] - fill) * d < 0 and w['tg'] and (w['tg'] - fill) * d > 0:
                    mult = min(w['m4'], 0.5 if streak_half() else 1)
                    ru = abs(fill - w['SL']) + fe * fill + FT * w['SL']
                    t = dict(c=c, sd=w['sd'], g=w['g'], eT=T, E=fill, SL=w['SL'], tg=w['tg'], tg2=w['tg2'], mult=mult)
                    trades.append(t)
                    X['pos'] = dict(t=t, dir=d, E=fill, SL=w['SL'], tg=w['tg'], tg2=w['tg2'], fe=fe, ru=ru, left=1.0, parts=[], tp1=False, eT=T)
                X['ord'] = None
                p = X['pos']
                if p and p['eT'] == T:   # 체결된 그 봉: 손절만 확인 (불리하게)
                    if (h_ >= p['SL']) if d < 0 else (l_ <= p['SL']): close(c, p, T, p['SL'], FT, '손절')
                    continue
            p = X['pos']
            if p and p['eT'] < T:
                d = p['dir']
                hitSL = (h_ >= p['SL']) if d < 0 else (l_ <= p['SL'])
                if hitSL:
                    close(c, p, T, p['SL'], FT, '본절' if p['tp1'] else '손절', p['left']); continue
                if not p['tp1'] and ((l_ <= p['tg']) if d < 0 else (h_ >= p['tg'])):
                    if p['tg2']:
                        close(c, p, T, p['tg'], FM, '1차', 0.5); p['tp1'] = True; p['SL'] = p['E']
                    else:
                        close(c, p, T, p['tg'], FM, '1차 전량', 1.0); continue
                if p['tp1'] and st[c]['pos'] and ((l_ <= p['tg2']) if d < 0 else (h_ >= p['tg2'])):
                    close(c, p, T, p['tg2'], FM, '완익', p['left'])
    return [t for t in trades if 'xT' in t], [t for t in trades if 'xT' not in t]

def stats(tr):
    if not tr: return {'n': 0}
    R = [t['Racc'] for t in tr]; eq, pk, dd = 0, 0, 0
    for r in R: eq += r; pk = max(pk, eq); dd = min(dd, eq - pk)
    w = [r for r in R if r > 0]; l = [r for r in R if r < 0]
    ls, cur = 0, 0
    for r in R:
        cur = cur + 1 if r < 0 else 0; ls = max(ls, cur)
    return {'n': len(R), 'win': round(len(w) / len(R) * 100, 1), 'avgR': round(sum(R) / len(R), 3), 'totR': round(sum(R), 2),
            'pf': round(sum(w) / -sum(l), 2) if l else None, 'maxDD_R': round(dd, 2), 'maxLoseStreak': ls,
            'avgWin': round(sum(w) / len(w), 2) if w else 0, 'avgLoss': round(sum(l) / len(l), 2) if l else 0}

def equity(tr, seed=3685.0, risk=0.01, step=None):
    base = seed; bal = seed; curve = []
    for t in sorted(tr, key=lambda x: x['xT']):
        bal += t['Racc'] * base * risk
        if step:
            if bal >= base * (1 + step[0]): base = bal
            elif bal <= base * (1 - step[1]): base = bal
        curve.append((t['xT'], round(bal, 2)))
    return curve

if __name__ == '__main__':
    name, files = sys.argv[1], sys.argv[2:]
    S, H = load(files)
    F = int(os.environ.get('FROM', '0'))
    if F:
        for c in S: S[c] = {T: v for T, v in S[c].items() if T >= F}
    res = {'name': name, 'span': {c: [min(S[c]), max(S[c])] for c in S}, 'modes': {}}
    for mode in ('limit', 'confirm'):
        tr, opn = run(S, H, mode)
        by = {c: stats([t for t in tr if t['c'] == c]) for c in S}
        mon = collections.defaultdict(float)
        for t in tr: mon[day(t['xT'])[:7]] += t['Racc']
        res['modes'][mode] = {'all': stats(tr), 'by': by, 'month': {k: round(v, 2) for k, v in sorted(mon.items())},
                              'grade': {g: stats([t for t in tr if t['g'] == g]) for g in ('A', 'B')},
                              'side': {sd: stats([t for t in tr if t['sd'] == sd]) for sd in ('롱', '숏')},
                              'eq_fixed': equity(tr), 'eq_step': equity(tr, step=(0.2, 0.1)), 'trades': tr, 'open': len(opn)}
        print(name, mode, json.dumps(res['modes'][mode]['all'], ensure_ascii=False), {c: by[c].get('totR') for c in by})
    os.makedirs('bt_res', exist_ok=True)
    json.dump(res, open(f'bt_res/{name}.json', 'w'), ensure_ascii=False)
