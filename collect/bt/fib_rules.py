"""지표센세 피보나치 영상 규칙을 그대로 옮긴 백테스트 (사이트 자동 작도와 별개)
출처: 피보 심화(2강) — 왼쪽→오른쪽, 지지는 저점→고점 / 저항은 고점→저점, 고점 갱신되면 다시 긋기,
      변곡점은 되돌림이 크게(예: 20%) 나온 것만, 한 번 쓴 자리는 재사용 안 함
      피보 '자로 쓰기'(4화) — 진입 0.5~0.618 구간 + 1H가 지지받고 마감하면 그 종가,
      손절 = 다음 레벨(0.786) 밖으로 1H 마감, 익절 = 그 파동의 고점(저점), 손익비 안 나오면 안 들어감,
      근거 3개 = 피보 구간 + 매물대 박스 근처 + 1H 마감
변곡점 = 지그재그: 직전 극점에서 p% 이상 되돌리면 그 극점을 확정. 파동 = 확정 저점 → 그 뒤 최고점(갱신되면 따라 올라감)
사용: python fib_rules.py 이름 bt_data/BTC_USDT.json bt_data/ETH_USDT.json"""
import json, sys, os, datetime as dt, collections, itertools
FM, FT = 0.0002, 0.0005
P = {'1h': 3600, '4h': 14400, '1d': 86400}

def zz(B, p):
    """지그재그. 반환: 확정 이벤트 (확정 봉 시각, 종류 +1고점/-1저점, 극점 가격, 극점 봉 시각)
    한 봉 안에서 새 극점과 p% 반전이 같이 나오면 순서를 모르므로, 반전은 '이 봉 전까지의 극점' 기준으로만 판단 (Gemini 지적 반영)"""
    ev = []; mode = 0; hi = lo = thi = tlo = None
    for b in B:
        t, h, l = b[0], b[2], b[3]
        if hi is None: hi, lo, thi, tlo = h, l, t, t; continue
        if mode >= 0 and l <= hi * (1 - p) and (mode == 1 or thi >= tlo):
            ev.append((t, 1, hi, thi)); mode = -1; lo, tlo = l, t; hi, thi = h, t; continue
        if mode <= 0 and h >= lo * (1 + p) and (mode == -1 or tlo >= thi):
            ev.append((t, -1, lo, tlo)); mode = 1; hi, thi = h, t; lo, tlo = l, t; continue
        if h > hi: hi, thi = h, t
        if l < lo: lo, tlo = l, t
    return ev

def boxes_daily(D, bxL=12, bxH=0.15):
    """사이트 detectBoxes와 같은 날봉 매물대: 몸통이 bxH 안에 bxL봉 이상 뭉치고 0.5선을 2번 이상 넘나든 구간 → (끝난 시각, 상단, 하단)"""
    out = []; n = len(D); i = 0
    while i <= n - bxL:
        bt, bb = -1e18, 1e18; j = i
        while j < n:
            hi, lo = max(D[j][1], D[j][4]), min(D[j][1], D[j][4]); nt, nb = max(bt, hi), min(bb, lo)
            if (nt - nb) / nb > bxH: break
            bt, bb = nt, nb; j += 1
        if j - i >= bxL:
            mid = (bt + bb) / 2; cr = sum(1 for k in range(i + 1, j) if (D[k][4] - mid) * (D[k - 1][4] - mid) < 0)
            if cr >= 2:
                # 박스가 끝났다는 건 j번째 날봉이 마감돼야 앎 → 그 마감 시각부터 사용 (미래 데이터 방지)
                out.append((D[j][0] + 86400 if j < n else D[-1][0] + 86400, max(x[2] for x in D[i:j]), min(x[3] for x in D[i:j]))); i = j; continue
        i += 1
    return out

def run(c, data, tf, p, rr_min=1.5, need_box=False, box_tol=0.005, entry='close'):
    H1 = data['iv']['1h']; W = data['iv'][tf] if tf != '1h' else H1
    ev = zz(W, p); Bx = boxes_daily(data['iv']['1d']) if need_box else []
    # 이벤트를 1H 진행에 맞춰 적용 (상위봉 극점은 그 상위봉이 마감된 뒤에 확정된 것으로)
    lag = P[tf]
    evq = collections.deque(sorted((t + lag, k, px, tp) for t, k, px, tp in ev))
    lastL = lastH = None          # 마지막 확정 저점·고점 (가격, 시각)
    run_hi = run_lo = None        # 확정 저점 뒤 최고가 / 확정 고점 뒤 최저가 (1H로 계속 갱신)
    used = set(); trades = []; pos = None
    for b in H1:
        t, o, h, l, cl = b[0], b[1], b[2], b[3], b[4]
        # 1) 포지션 관리 (이 봉 안에서): 익절은 지정가, 손절은 0.786 밖 1H 마감
        exited = False
        if pos:
            d = pos['d']
            if (l <= pos['hard']) if d > 0 else (h >= pos['hard']):
                X = pos['hard']; fx = FT; why = '하드 스탑(0.886)'        # 같은 봉이면 불리한 쪽(손절) 먼저
            elif (h >= pos['tp']) if d > 0 else (l <= pos['tp']):
                X = pos['tp']; fx = FM; why = '익절'
            elif (cl < pos['sl']) if d > 0 else (cl > pos['sl']):
                X = cl; fx = FT; why = '손절(마감)'
            else: X = None
            if X is not None:
                R = ((X - pos['E']) * d - FT * pos['E'] - fx * X) / pos['ru']
                pos.update(xT=t + 3600, X=X, R=R, why=why); trades.append(pos); pos = None; exited = True
        # 2) 진입 판단 (이 봉이 마감된 시점 기준, 아직 반영 안 한 극점 정보로)
        if pos is None and not exited:          # 청산한 봉에서는 새로 진입하지 않음 (Gemini 지적 반영)
            for d, A, Bp, key in (((1, lastL[0], run_hi, ('L', lastL[1], run_hi)) if lastL and run_hi else (0, 0, 0, None)),
                                  ((-1, lastH[0], run_lo, ('H', lastH[1], run_lo)) if lastH and run_lo else (0, 0, 0, None))):
                if not d or key in used: continue
                size = (Bp - A) / A * d
                if size < p: continue                                   # 파동이 변곡점 기준보다 작으면 안 씀
                lv = lambda r: Bp - (Bp - A) * r
                z50, z618, z786 = lv(.5), lv(.618), lv(.786)
                if d > 0:
                    touched = l <= z50; held = cl >= z618 and cl > l; dead = cl < z786
                else:
                    touched = h >= z50; held = cl <= z618 and cl < h; dead = cl > z786
                if dead: used.add(key); continue
                if not (touched and held): continue
                E = cl; ru = abs(E - z786) + FT * E + FT * z786
                rr = (abs(Bp - E) - FT * E - FM * Bp) / ru
                used.add(key)                                           # 닿아서 판단한 자리는 재사용 안 함
                if rr < rr_min: continue
                if need_box:
                    lo_z, hi_z = min(z50, z618) * (1 - box_tol), max(z50, z618) * (1 + box_tol)
                    near = any(te <= t and (lo_z <= bt_ <= hi_z or lo_z <= bb_ <= hi_z or lo_z <= (bt_ + bb_) / 2 <= hi_z) for te, bt_, bb_ in Bx)
                    if not near: continue
                pos = dict(c=c, tf=tf, p=p, d=d, sd='롱' if d > 0 else '숏', eT=t + 3600, E=E, sl=z786, hard=lv(.886), tp=Bp, ru=ru, rr=rr, A=A, B=Bp)
                break
        # 3) 이 봉까지 반영: 파동 끝 갱신, 그다음 확정된 극점
        if run_hi is not None and h > run_hi: run_hi = h
        if run_lo is not None and l < run_lo: run_lo = l
        while evq and evq[0][0] <= t + 3600:
            _, k, px, tp = evq.popleft()
            if k < 0: lastL = (px, tp); run_hi = h      # 새 저점 확정 → 그 뒤 최고가부터 다시
            else: lastH = (px, tp); run_lo = l
    return trades

def stats(tr):
    if not tr: return {'n': 0}
    R = [t['R'] for t in sorted(tr, key=lambda x: x['xT'])]; eq = pk = dd = 0
    for r in R: eq += r; pk = max(pk, eq); dd = min(dd, eq - pk)
    w = [r for r in R if r > 0]; ls = [r for r in R if r <= 0]
    return {'n': len(R), 'win': round(len(w) / len(R) * 100), 'totR': round(sum(R), 1), 'avgR': round(sum(R) / len(R), 2),
            'pf': round(sum(w) / -sum(ls), 2) if ls and sum(ls) < 0 else None, 'dd': round(dd, 1),
            'top3off': round(sum(sorted(R, reverse=True)[3:]), 1), 'avgLoss': round(sum(ls) / len(ls), 2) if ls else 0}

if __name__ == '__main__':
    name, files = sys.argv[1], sys.argv[2:]
    D = {json.load(open(f))['info'].get('name') or os.path.basename(f)[:-5]: json.load(open(f)) for f in files}
    GRID = [('1h', .03), ('1h', .05), ('1h', .08), ('4h', .05), ('4h', .10), ('4h', .15), ('1d', .15), ('1d', .20), ('1d', .30)]
    res = []; lines = ['# 영상 규칙 피보 백테스트 (원R · 1R = 진입~0.786)', '',
                       '기간: ' + ', '.join(f"{c} {dt.datetime.utcfromtimestamp(d['iv']['1h'][0][0]):%Y-%m-%d}~{dt.datetime.utcfromtimestamp(d['iv']['1h'][-1][0]):%Y-%m-%d} ({d.get('src', 'Gate')})" for c, d in D.items()), '']
    for box in (False, True):
        lines += [f"## {'피보 구간 + 날봉 매물대 근처 + 1H 마감 (근거 3개)' if box else '피보 구간 + 1H 마감'}", '',
                  '| 파동 봉 | 변곡점 % | 건수 | 승률 | 합계R | 평균R | PF | 최대낙폭 | 큰 3건 빼면 | 평균 손실 | 연도별 | 종목별 | 롱 / 숏 |', '|---|---|---|---|---|---|---|---|---|---|---|---|---|']
        for tf, p in GRID:
            tr = [t for c, d in D.items() for t in run(c, d, tf, p, need_box=box)]
            s = stats(tr); yr = collections.defaultdict(float)
            for t in tr: yr[dt.datetime.utcfromtimestamp(t['xT']).strftime('%y')] += t['R']
            by = {c[:3]: round(sum(t['R'] for t in tr if t['c'] == c), 1) for c in D}
            sd = {k: round(sum(t['R'] for t in tr if t['sd'] == k), 1) for k in ('롱', '숏')}
            res.append(dict(tf=tf, p=p, box=box, stats=s, year=dict(yr), by=by, side=sd, trades=tr))
            if not s['n']: lines.append(f'| {tf} | {p*100:.0f} | 0 |||||||||||'); continue
            lines.append(f"| {tf} | {p*100:.0f} | {s['n']} | {s['win']}% | {s['totR']:+.1f} | {s['avgR']:+.2f} | {s['pf']} | {s['dd']} | {s['top3off']:+.1f} | {s['avgLoss']} | "
                         + ' '.join(f"{y}:{v:+.0f}" for y, v in sorted(yr.items())) + ' | ' + ' '.join(f"{k}:{v:+.0f}" for k, v in by.items()) + f" | {sd['롱']:+.0f} / {sd['숏']:+.0f} |")
        lines.append('')
    os.makedirs('bt_res', exist_ok=True)
    open(f'bt_res/{name}.md', 'w').write('\n'.join(lines) + '\n'); json.dump(res, open(f'bt_res/{name}.json', 'w'), ensure_ascii=False)
    print('\n'.join(lines))
