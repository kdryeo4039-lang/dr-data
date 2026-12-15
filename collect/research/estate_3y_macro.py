"""부동산 3년 판단 재시험 02: 공식 지수(R-ONE 2003~) + 전세가율 + 미분양 + 금리·가계대출.

질문 1 (지역 고르기): 같은 달에 44곳을 줄 세웠을 때, 어떤 숫자가 '3년 뒤 상대적으로 더 오른 곳'을 골랐나?
  - 위 1/3 평균 − 아래 1/3 평균 (3년 뒤 공식 매매지수 변화, %p)
  - 앞 구간(시작 2006~2014)과 뒤 구간(2015~2023)에서 방향이 같아야 '쓸 수 있음'
질문 2 (전국 시점): 금리·대출·미분양이 전국 3년 뒤 방향을 알려줬나?
  - 월별 시작점 상관 + 겹치지 않는 3년 구간 수(독립 사례)를 같이 적음 — 사례가 적으면 '참고만'
그리고 손익비: 위·아래 1/3 각각 3년 뒤 오른 비율, 오를 때 평균, 내릴 때 평균.
입력: data/estate_macro_hist.json (estate_macro.py가 만든 것)
"""
import json, os, sys, math, statistics as st
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from estate import REGIONS
from common import DATA

H = json.load(open(os.path.join(DATA, "estate_macro_hist.json"), encoding="utf-8"))
RO, MP, EC, U = H["rone"], H["map"], H["ecos"], H.get("unsold", {})
HZ = 36


def ser(lst):
    return {t: v for t, v in lst}


def ym_add(ym, k):
    y, m = int(ym[:4]), int(ym[4:]) + k
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f"{y}{m:02d}"


idx = {c: ser(RO["mSale"][MP["mSale"][c]]) for _, _, c in REGIONS if MP["mSale"].get(c) in RO["mSale"]}
jr = {c: ser(RO["jr"][MP["jr"][c]]) for _, _, c in REGIONS if MP.get("jr", {}).get(c) in RO.get("jr", {})}
uk = {k.split("|")[0]: k for k in U}
uns = {}
for g, n, c in REGIONS:
    loc = ((H.get("summary") or {}).get(c) or {}).get("unsold", {}).get("loc")
    if loc and loc in uk:
        uns[c] = ser(U[uk[loc]])
names = {c: n for _, n, c in REGIONS}
months = sorted({t for s in idx.values() for t in s})
last = months[-1]
print("지수 지역", len(idx), "전세가율", len(jr), "미분양", len(uns), "기간", months[0], "~", last)


def fwd(c, t):
    a, b = idx[c].get(t), idx[c].get(ym_add(t, HZ))
    return (b / a - 1) * 100 if a and b else None


def feat(name, c, t):
    s = idx[c]
    if name == "past3y":
        a, b = s.get(ym_add(t, -36)), s.get(t)
        return (b / a - 1) * 100 if a and b else None
    if name == "past1y":
        a, b = s.get(ym_add(t, -12)), s.get(t)
        return (b / a - 1) * 100 if a and b else None
    if name == "drawdown":   # 지금까지 최고점 대비 (음수일수록 많이 빠짐)
        hist = [v for k, v in s.items() if k <= t]
        return (s[t] / max(hist) - 1) * 100 if t in s and len(hist) >= 24 else None
    if name == "jrLevel":
        return jr.get(c, {}).get(t)
    if name == "jrDev5y":    # 전세가율 − 자기 5년 평균 (높으면 매매가가 전세보다 덜 오른 상태)
        j = jr.get(c, {})
        w = [j.get(ym_add(t, -k)) for k in range(60)]
        w = [x for x in w if x is not None]
        return j[t] - st.mean(w) if t in j and len(w) >= 48 else None
    if name == "unsold1y":   # 미분양 1년 변화 (log, +10호 완충)
        u = uns.get(c, {})
        a, b = u.get(ym_add(t, -12)), u.get(t)
        return math.log((b + 10) / (a + 10)) if a is not None and b is not None else None
    if name == "unsoldVs3y":  # 미분양 지금 ÷ 지난 3년 평균
        u = uns.get(c, {})
        w = [u.get(ym_add(t, -k)) for k in range(1, 37)]
        w = [x for x in w if x is not None]
        return (u[t] + 10) / (st.mean(w) + 10) if t in u and len(w) >= 30 else None
    raise KeyError(name)


def spread(name, starts):
    res = []
    top_f, bot_f = [], []
    for t in starts:
        rows = [(feat(name, c, t), fwd(c, t)) for c in idx]
        rows = [r for r in rows if r[0] is not None and r[1] is not None]
        if len(rows) < 15:
            continue
        rows.sort(key=lambda r: r[0])
        k = len(rows) // 3
        bot, top = [r[1] for r in rows[:k]], [r[1] for r in rows[-k:]]
        res.append(st.mean(top) - st.mean(bot))
        top_f += top; bot_f += bot
    if not res:
        return None
    pay = lambda xs: {"n": len(xs), "up": round(sum(x > 0 for x in xs) / len(xs) * 100), "upAvg": round(st.mean([x for x in xs if x > 0] or [0]), 1),
                      "dnAvg": round(st.mean([x for x in xs if x <= 0] or [0]), 1), "avg": round(st.mean(xs), 1)}
    return {"spread": round(st.mean(res), 1), "months": len(res), "hitPos": round(sum(r > 0 for r in res) / len(res) * 100), "top": pay(top_f), "bot": pay(bot_f)}


print("\n===== 질문 1: 지역 고르기 (위 1/3 − 아래 1/3, 3년 뒤 공식 매매지수 %p) — 자료 있는 시작점을 앞·뒤 절반으로 나눔")
out = {"cross": {}}
for f in ("past3y", "past1y", "drawdown", "jrLevel", "jrDev5y", "unsold1y", "unsoldVs3y"):
    ok = [m for m in months if ym_add(m, HZ) <= last and sum(1 for c in idx if feat(f, c, m) is not None and fwd(c, m) is not None) >= 15]
    A, B = ok[:len(ok) // 2], ok[len(ok) // 2:]
    print(f"{f}: 시작점 {ok[0] if ok else '-'}~{ok[-1] if ok else '-'} ({len(ok)}달), 나눈 곳 {B[0] if B else '-'}")
    a, b = spread(f, A), spread(f, B)
    same = a and b and (a["spread"] > 0) == (b["spread"] > 0) and abs(a["spread"]) >= 2 and abs(b["spread"]) >= 2
    out["cross"][f] = {"A": a, "B": b, "use": bool(same)}
    fmt = lambda x: "없음" if not x else f"{x['spread']:+.1f}%p ({x['months']}달, 같은 방향 {x['hitPos']}%) 위1/3: 오름 {x['top']['up']}% 평균 {x['top']['avg']:+.1f}% / 아래1/3: 오름 {x['bot']['up']}% 평균 {x['bot']['avg']:+.1f}%"
    print(f"{'':11s} 앞: {fmt(a)}\n{'':11s} 뒤: {fmt(b)}\n{'':11s} → {'쓸 수 있음' if same else '안 씀'}")

# ---------- 질문 2: 전국 시점 ----------
print("\n===== 질문 2: 전국 3년 뒤 (공식 전국 매매지수)")
nat = ser(RO["mSale"].get("전국", []))
es = {k: ser(v["s"]) for k, v in EC.items()}
nU = {}
for full, k in uk.items():
    if full.endswith(">계") or full.split(">")[-1].startswith("(구)"):
        for t, v in U[k]: nU[t] = nU.get(t, 0) + v


def nfeat(name, t):
    if name == "mort12":   return (es["mort"].get(t), es["mort"].get(ym_add(t, -12)))
    if name == "base12":   return (es["base"].get(t), es["base"].get(ym_add(t, -12)))
    if name == "mortLvl":  return (es["mort"].get(t), 0)
    if name == "hhYoY":    a, b = es["hhHouse"].get(t), es["hhHouse"].get(ym_add(t, -12)); return ((a / b - 1) * 100 if a and b else None, 0)
    if name == "unsold1y": a, b = nU.get(t), nU.get(ym_add(t, -12)); return (math.log(a / b) if a and b else None, 0)
    if name == "natPast3y": a, b = nat.get(t), nat.get(ym_add(t, -36)); return ((a / b - 1) * 100 if a and b else None, 0)
    if name == "natDD":
        h = [v for k, v in nat.items() if k <= t]; return ((nat[t] / max(h) - 1) * 100 if t in nat else None, 0)


def corr(x, y):
    mx, my = st.mean(x), st.mean(y)
    sx = math.sqrt(sum((a - mx) ** 2 for a in x)); sy = math.sqrt(sum((b - my) ** 2 for b in y))
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / (sx * sy) if sx and sy else None


out["nat"] = {}
for f in ("mort12", "base12", "mortLvl", "hhYoY", "unsold1y", "natPast3y", "natDD"):
    xs, ys, ts = [], [], []
    for t in months:
        if ym_add(t, HZ) > last or t not in nat: continue
        a, b = nfeat(f, t)
        if a is None or b is None: continue
        y = (nat[ym_add(t, HZ)] / nat[t] - 1) * 100
        xs.append(a - b); ys.append(y); ts.append(t)
    if len(xs) < 24:
        print(f, "사례 부족", len(xs)); continue
    c = corr(xs, ys)
    med = st.median(xs)
    hi = [y for x, y in zip(xs, ys) if x > med]; lo = [y for x, y in zip(xs, ys) if x <= med]
    if not hi or not lo:
        hi = [y for x, y in zip(xs, ys) if x >= med]; lo = [y for x, y in zip(xs, ys) if x < med]
    if not hi or not lo:
        print(f, "나눌 수 없음"); continue
    indep = len(xs) // HZ
    cA = corr([x for x, t in zip(xs, ts) if t <= "201412"], [y for y, t in zip(ys, ts) if t <= "201412"]) if sum(t <= "201412" for t in ts) > 24 else None
    cB = corr([x for x, t in zip(xs, ts) if t > "201412"], [y for y, t in zip(ys, ts) if t > "201412"]) if sum(t > "201412" for t in ts) > 24 else None
    out["nat"][f] = {"corr": round(c, 2) if c is not None else None, "corrA": round(cA, 2) if cA is not None else None, "corrB": round(cB, 2) if cB is not None else None,
                     "hiAvg": round(st.mean(hi), 1), "loAvg": round(st.mean(lo), 1), "n": len(xs), "indep": indep, "from": ts[0], "to": ts[-1]}
    print(f"{f:10s} 상관 {c:+.2f} (앞 {cA if cA is None else round(cA,2)} / 뒤 {cB if cB is None else round(cB,2)}) · 중간값 위일 때 3년 뒤 평균 {st.mean(hi):+.1f}% / 아래일 때 {st.mean(lo):+.1f}% · 월 {len(xs)}개, 독립 3년 구간 약 {indep}개 ({ts[0]}~{ts[-1]})")

# 지금 값
print("\n===== 지금 (", last, ")")
now = {}
for f in ("mort12", "base12", "mortLvl", "hhYoY", "unsold1y", "natPast3y", "natDD"):
    for t in (last, ym_add(last, -1), ym_add(last, -2)):
        a, b = nfeat(f, t)
        if a is not None and b is not None:
            now[f] = (round(a - b, 2), t); break
print(now)
out["natNow"] = now
for f in ("past3y", "jrDev5y", "unsold1y", "unsoldVs3y", "drawdown"):
    vals = sorted([(feat(f, c, last), names[c]) for c in idx if feat(f, c, last) is not None])
    if vals:
        print(f, "아래:", [(n, round(v, 2)) for v, n in vals[:5]], "위:", [(n, round(v, 2)) for v, n in vals[-5:]])
json.dump(out, open(os.path.join(DATA, "estate_3y_test02.json"), "w", encoding="utf-8"), ensure_ascii=False)
