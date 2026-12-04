"""기계 자리 v0 (돌리기 전에 고정): 글 시각마다, 아직 종가로 안 뚫린 4H OB(반대색 봉 뒤 같은 색 5연속) 중
현재가 아래 가장 가까운 2개 = 롱, 위 가장 가까운 2개 = 숏, 현재가 ±8% 안. 자리 = 그 봉 고가~저가. 강사 글이 올라온 시각에만 뽑음(같은 빈도)."""
import json, sys
from cand import closed
def ob_zones(bars, n=5):
    out = []
    for i in range(len(bars) - n):
        b = bars[i]; nxt = bars[i+1:i+1+n]
        s = '+' if b['c'] < b['o'] and all(x['c'] > x['o'] for x in nxt) else '-' if b['c'] > b['o'] and all(x['c'] < x['o'] for x in nxt) else None
        if not s: continue
        later = bars[i+1+n:]
        if s == '+' and any(x['c'] < b['l'] for x in later): continue
        if s == '-' and any(x['c'] > b['h'] for x in later): continue
        out.append((b['l'], b['h']))
    return out
def pick(T, k=2, rng=0.08):
    h4 = closed('4h', T, 6 * 120); px = closed('1h', T, 2)[-1]['c']; Z = ob_zones(h4)
    lo = sorted([z for z in Z if z[1] < px and z[0] > px * (1 - rng)], key=lambda z: -z[1])[:k]
    hi = sorted([z for z in Z if z[0] > px and z[1] < px * (1 + rng)], key=lambda z: z[0])[:k]
    return [dict(sd='롱', lo=round(a, 1), hi=round(b, 1)) for a, b in lo] + [dict(sd='숏', lo=round(a, 1), hi=round(b, 1)) for a, b in hi]
for posts, zones, out in (('/tmp/pk_pub_posts.json', '/tmp/labels_inv.json', 'ob_pub.json'), ('/tmp/pk_mem_posts.json', '/tmp/pk_mem_zones.json', 'ob_mem.json')):
    P = json.load(open(posts)); Zi = json.load(open(zones))
    L = {k: pick(P[int(k)]['T']) for k, v in Zi.items() if v}
    json.dump(L, open(out, 'w'), ensure_ascii=False)
    print(out, len(L), '글', sum(len(v) for v in L.values()), '자리')
