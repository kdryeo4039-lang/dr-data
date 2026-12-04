"""겹침(±0.3%)은 후보가 촘촘해서 거의 다 겹침 → 해상도가 없음. 대신 '자리 가운데에서 가장 가까운 그 종류 후보까지 거리'를
강사 자리 vs 가짜 자리 40개로 비교: 강사 자리가 가짜보다 더 가까운 비율(AUC, 0.5 = 정보 없음)."""
import json, random, statistics as st, math
from cand import candidates
def load(posts, zones):
    P = json.load(open(posts)); Z = json.load(open(zones))
    return [dict(T=P[int(k)]['T'], sd=z['sd'], lo=z['lo'], hi=z['hi']) for k, zs in Z.items() for z in zs]
sets = {'공개 13개월': load('/tmp/pk_pub_posts.json', '/tmp/labels_inv.json'), '멤버방 2개월': load('/tmp/pk_mem_posts.json', '/tmp/pk_mem_zones.json')}
random.seed(11); cache = {}
def near(m, vs): vs = [v for v in vs if v]; return min(abs(v / m - 1) for v in vs) if vs else 1
ALL = {}
for nm, Zs in sets.items():
    for z in Zs:
        if z['T'] not in cache: cache[z['T']] = candidates(z['T'])
        z['px'] = cache[z['T']][0]; z['dist'] = ((z['lo'] + z['hi']) / 2) / z['px'] - 1
    dists = {sd: [z['dist'] for z in Zs if z['sd'] == sd] for sd in ('롱', '숏')}
    per = {}
    for z in Zs:
        px, C = cache[z['T']]; m = (z['lo'] + z['hi']) / 2
        F = [px * (1 + random.choice(dists[z['sd']]) * random.uniform(0.6, 1.4)) for _ in range(40)]
        for k, vs in C.items():
            r = near(m, vs); f = [near(x, vs) for x in F]
            per.setdefault(k, []).append((sum(r < y for y in f) + 0.5 * sum(r == y for y in f)) / 40)
            ALL.setdefault(k, []).append(per[k][-1])
    print(f"\n== {nm} ({len(Zs)}개)  — 강사 자리가 가짜보다 그 후보에 더 가까운 비율 (0.5 = 우연)")
    for k, v in sorted(per.items(), key=lambda kv: -st.mean(kv[1])):
        a = st.mean(v); se = st.pstdev(v) / math.sqrt(len(v))
        print(f"  {k:14s} {a:.2f}  (z={(a-.5)/se:+.1f})")
print("\n== 둘 합침")
for k, v in sorted(ALL.items(), key=lambda kv: -st.mean(kv[1])):
    a = st.mean(v); se = st.pstdev(v) / math.sqrt(len(v)); print(f"  {k:14s} {a:.2f}  (z={(a-.5)/se:+.1f})")
