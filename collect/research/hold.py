"""1차 익절(2R 절반·본절) 뒤 나머지를 어떻게 들고 가나 — 고정 4R vs 흐름 확인 지표. 변형은 돌리기 전에 고정."""
import json, os, datetime as dt, statistics as st, sys
DD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data"); OD = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'out')

K = dt.timezone(dt.timedelta(hours=9)); FM, FT = 0.0002, 0.0005
H = json.load(open(os.path.join(DD, 'BTC_USDT.json')))['iv']['1h']; IX = {b[0]: i for i, b in enumerate(H)}
def safe_series(C, maxLen=40, accel=2.5):   # worker.js safeLine 그대로, 봉마다 값
    out, dyn = [], None
    dl = [abs(c - (C[i-1] if i else 0)) for i, c in enumerate(C)]
    for i, c in enumerate(C):
        if i < 199: out.append(float('nan')); dyn = c if dyn is None else dyn; continue
        mx = max(abs(x) for x in C[i-199:i+1]); ln = 5 + (c + mx) / (2 * mx) * (maxLen - 5)
        md = max(dl[i-199:i+1]) or 1; al = min(1, 2 / (ln + 1) * (1 + dl[i] / md * accel))
        dyn = al * c + (1 - al) * dyn; out.append(dyn)
    return out
S1 = safe_series([b[4] for b in H])
# 4H: 마감된 4H 봉의 종가와 선 → 그 4H 마감 시각 이후 1H 봉에서 사용
H4 = {}
for b in H:
    k = b[0] // 14400 * 14400; H4.setdefault(k, []).append(b)
K4 = sorted(H4); C4 = [H4[k][-1][4] for k in K4]; S4v = safe_series(C4)
S4at = {}   # 1H 봉 시각 → (직전 마감 4H 종가, 선)
for j, k in enumerate(K4):
    for h in range(4): S4at[k + 14400 + h * 3600] = (C4[j], S4v[j])
def cpr(i, sd, r=0.7):
    p, b = H[i-1], H[i]; bp, bb = abs(p[4]-p[1]), abs(b[4]-b[1])
    if not bp or not bb: return False
    t = (p[4] < p[1] and b[4] > b[1]) if sd == '롱' else (p[4] > p[1] and b[4] < b[1])
    return t and bb >= bp and b[5] <= r * p[5]
def run(E, SL, sd, i0, mode, aligned=True, maxh=24*90):
    d = 1 if sd == '롱' else -1; risk = abs(E - SL); ru = risk + FT * E + FT * SL
    t1, t2 = E + d * 2 * risk, E + d * 4 * risk; R, left, sl, k = 0, 1, SL, 0
    m = mode if (aligned or not mode.endswith('+방향')) else '4R'
    m = m.replace('+방향', '')
    for j in range(i0, min(len(H), i0 + maxh)):
        o, h, l, c = H[j][1:5]
        if (l <= sl) if d > 0 else (h >= sl): return R + left * ((sl - E) * d - FT * E - FT * sl) / ru
        if not k:
            if (h >= t1) if d > 0 else (l <= t1):
                R += .5 * ((t1 - E) * d - FT * E - FM * t1) / ru; left = .5; sl = E; k = 1
                if (l <= E) if d > 0 else (h >= E): return R + left * (-FT * E - FT * E) / ru   # 같은 봉 본절 (보수적)
            continue
        tgt = {'4R': 4, '6R': 6, '8R': 8}.get(m)
        if tgt:
            tp = E + d * tgt * risk
            if (h >= tp) if d > 0 else (l <= tp): return R + .5 * ((tp - E) * d - FT * E - FM * tp) / ru
            continue
        ex = False
        if m == '1H 녹색선': ex = (c < S1[j]) if d > 0 else (c > S1[j])
        elif m == '4H 녹색선' and (H[j][0] + 3600) % 14400 == 0:   # 4H 마감 시각에만 판정
            v = S4at.get(H[j][0] + 3600)
            ex = v is not None and ((v[0] < v[1]) if d > 0 else (v[0] > v[1]))
        elif m == '반대 CPR': ex = cpr(j, '숏' if d > 0 else '롱')
        if ex: return R + left * ((c - E) * d - FT * E - FT * c) / ru
    c = H[min(len(H), i0 + maxh) - 1][4]; return R + left * ((c - E) * d - FT * E - FT * c) / ru
MODES = ['4R', '6R', '8R', '1H 녹색선', '4H 녹색선', '반대 CPR', '1H 녹색선+방향', '4H 녹색선+방향']
sets = {}
for nm in ('pub', 'mem'):
    T = json.load(open(os.path.join(OD, f'tr_confirm_false_{nm}.json')))
    sets['봇 ' + {'pub': '공개 13개월', 'mem': '멤버방 2개월'}[nm]] = [(t['E'], t['E'] * (1 - (1 if t['sd'] == '롱' else -1) * t['sp'] / 100), t['sd'], t['eI'] + 1, t['mult'] == 1) for t in T]
rows = [r for r in json.load(open(os.path.join(DD, 'inst_rows.json'))) if r.get('swing') and r.get('eT')]
sets['강사 진입'] = [(r['E'], r['swing']['SL'], r['sd'], IX[r['eT'] + 3600], True) for r in rows if (r['eT'] + 3600) in IX]
print(f"{'':16s}" + ''.join(f"{m:>12s}" for m in MODES))
for nm, X in sets.items():
    print(f"{nm + f' ({len(X)}건)':16s}" + ''.join(f"{st.mean(run(E, SL, sd, i0, m, al) for E, SL, sd, i0, al in X):+12.2f}" for m in MODES))
# 강사 그대로(청산 재량) 비교
print('강사 그대로(재량 청산)', round(st.mean(r['swing']['R'] for r in rows), 2), len(rows))
