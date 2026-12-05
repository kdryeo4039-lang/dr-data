"""강사 실제 매매 vs 봇(같은 멤버방 자리) — 건당 R 차이가 어디서 나나. 주의(2026-12-05 검수): 강사 쪽 swing.SL은 1% 버퍼 없는 좁은 손절이라 봇(4H 스윙+1%)과 R 단위가 다름 → 이 스크립트의 강사 R은 3~5배 부풀려짐. 봇과 같은 손절로 다시 계산하면 강사 +0.73R(누락 손절 포함 +0.45R), 강사 진입+봇 익절 +0.92R."""
import json, os, datetime as dt, statistics as st
DD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data"); OD = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'out')
K = dt.timezone(dt.timedelta(hours=9)); FM, FT = 0.0002, 0.0005
f = lambda T: dt.datetime.fromtimestamp(T, K).strftime('%m-%d %H')
H = json.load(open(os.path.join(DD, 'BTC_USDT.json')))['iv']['1h']; IX = {b[0]: i for i, b in enumerate(H)}
rows = [r for r in json.load(open(os.path.join(DD, 'inst_rows.json'))) if r.get('E')]
bot = json.load(open(os.path.join(OD, 'tr_confirm_false_mem.json')))
for b in bot: b['eT'] = H[b['eI']][0]
posts = json.load(open(os.path.join(DD, 'mem_posts_stub.json')))
pT = sorted(p.get('T') or int(dt.datetime.fromisoformat(p['date']).replace(tzinfo=K).timestamp()) for p in posts if p.get('ana'))
W0, W1 = pT[0], max(b['xT'] for b in bot)
print('비교 기간', f(W0), '~', f(W1))
def plan(E, SL, d, i0, maxh=240):          # 봇 익절 규칙: 2R 절반 → 본절 → 4R, 하드 SL
    risk = abs(E - SL); ru = risk + FT * E + FT * SL; t1, t2 = E + d * 2 * risk, E + d * 4 * risk
    R, left, sl, k = 0, 1, SL, 0
    for j in range(i0, min(len(H), i0 + maxh)):
        o, h, l, c = H[j][1:5]
        if (l <= sl) if d > 0 else (h >= sl): return R + left * ((sl - E) * d - FT * E - FT * sl) / ru
        if not k and ((h >= t1) if d > 0 else (l <= t1)):
            R += .5 * ((t1 - E) * d - FT * E - FM * t1) / ru; left = .5; sl = E; k = 1
            if (l <= E) if d > 0 else (h >= E): return R + left * (-FT * E - FT * E) / ru   # 같은 봉 본절 (보수적)
            continue
        if k and ((h >= t2) if d > 0 else (l <= t2)): return R + .5 * ((t2 - E) * d - FT * E - FM * t2) / ru
    c = H[min(len(H), i0 + maxh) - 1][4]; return R + left * ((c - E) * d - FT * E - FT * c) / ru
S = []
for r in rows:
    if not r.get('swing') or not (W0 <= r['eT'] <= W1): continue
    d = 1 if r['sd'] == '롱' else -1; SL = r['swing']['SL']
    m = [b for b in bot if b['sd'] == r['sd'] and abs(b['eT'] - r['eT']) <= 24 * 3600]
    b = min(m, key=lambda b: abs(b['eT'] - r['eT'])) if m else None
    S.append(dict(id=r['id'], sd=r['sd'], T=r['eT'], E=r['E'], A=r['swing']['R'], B=plan(r['E'], SL, d, IX[r['eT'] + 3600]), stop=r['swing']['stop_pct'], bot=b))
print(f"\n강사 매매 {len(S)}건 (기간 안, 스윙 손절 계산 가능)")
print('id   방향 진입시각  강사진입   강사R(그대로) 강사진입+봇익절 | 봇 매칭: 진입시각 봇진입 (강사보다 유리+/불리-) 봇R')
for s in S:
    b = s['bot']; d = 1 if s['sd'] == '롱' else -1
    bs = f"{f(b['eT'])} {b['E']:.0f} ({(s['E'] - b['E']) * -d / s['E'] * 100 * -1:+.2f}%) {b['R']:+.2f}" if b else '— 봇 안 들어감'
    print(f"{s['id']:4s} {s['sd']} {f(s['T'])}  {s['E']:8.0f}  {s['A']:+6.2f}       {s['B']:+6.2f}        | {bs}")
A = [s['A'] for s in S]; B = [s['B'] for s in S]
print(f"\n강사 그대로 평균 {st.mean(A):+.2f}R · 강사 진입+봇 익절 {st.mean(B):+.2f}R  → 익절 방식 차이 {st.mean(A) - st.mean(B):+.2f}R")
mt = [s for s in S if s['bot']]; used = {id(s['bot']) for s in mt}
if mt:
    print(f"겹친 {len(mt)}건: 강사 {st.mean(s['A'] for s in mt):+.2f}R / 강사진입+봇익절 {st.mean(s['B'] for s in mt):+.2f}R / 봇 {st.mean(s['bot']['R'] for s in mt):+.2f}R")
nb = [s for s in S if not s['bot']]
print(f"강사만 들어간 {len(nb)}건: 강사 {st.mean(s['A'] for s in nb):+.2f}R / 같은 진입에 봇 익절 {st.mean(s['B'] for s in nb):+.2f}R")
bo = [b for b in bot if id(b) not in used]
print(f"봇만 들어간 {len(bo)}건 (강사는 안 들어감): 봇 {st.mean(b['R'] for b in bo):+.2f}R · " + ', '.join(f"{f(b['eT'])} {b['sd']} {b['R']:+.1f}" for b in bo))
print(f"봇 전체 {len(bot)}건 평균 {st.mean(b['R'] for b in bot):+.2f}R")

# 진입 시각 추정 치우침 점검: rows의 eT는 "첫 청산 전 진입가를 지난 마지막 봉"이라 그 뒤 손절이 안 맞게 돼 있음(낙관).
# 반대로 "첫 청산 48시간 전부터 진입가를 처음 지난 봉"으로 잡으면 비관 쪽 경계.
from ledger import L
ts = lambda s: int(dt.datetime.strptime('2026-' + s, '%Y-%m-%d %H:%M').replace(tzinfo=K).timestamp())
x0 = {t['id']: ts(t['x'][0][2]) for t in L}
Be = []
for s in S:
    d = 1 if s['sd'] == '롱' else -1; r = next(r for r in rows if r['id'] == s['id']); SL = r['swing']['SL']
    c = [T for T in range(x0[s['id']] - 48 * 3600, x0[s['id']], 3600) if T in IX and H[IX[T]][3] <= s['E'] <= H[IX[T]][2]]
    T0 = c[0] if c else s['T']
    if (SL - s['E']) * d >= 0: continue
    Be.append(plan(s['E'], SL, d, IX[T0] + 1))
print(f"\n강사 진입+봇 익절 — 진입 시각 낙관 {st.mean(B):+.2f}R / 비관(48h 안 처음 닿은 봉) {st.mean(Be):+.2f}R ({len(Be)}건)")
print(f"참고: 진입가가 없어 빠진 강사 손절 2건(11/20·11/21, 각 −13~14만 USDT)과 본절만 기록된 3건은 위 평균에 없음")
