"""PREREG E Q2 (동령 승인 12/15 23:59): 사이트 카드 실거래 같은 단지 표본(1·3·5년)을 시작 달 장세로 나눔.
장세 = 그 지역 자기 R-ONE 월간 매매지수 12개월 변화 <0 → 하락기 (참고: 서울 지수). 숫자는 카드와 같은 summarize.
쓰는 법: python e_card_regime.py <re_cache.json.gz> <estate_macro_hist.json>"""
import sys, os, gzip, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import estate as E
cache = json.load(gzip.open(sys.argv[1], "rt", encoding="utf-8"))["c"]
H = json.load(open(sys.argv[2]))
ms = E.months(184)
tools = {code: E.CX(code, ms, cache) for _, _, code in E.REGIONS}
obs = E.base_rates(tools, ms, cache)
idx = {k: dict((a, b) for a, b in v) for k, v in H["rone"]["mSale"].items()}
fmap = H["map"]["mSale"]
def ym_add(ym, k):
    y, m = int(ym[:4]), int(ym[4:]) + k
    while m <= 0: y, m = y - 1, m + 12
    while m > 12: y, m = y + 1, m - 12
    return f"{y}{m:02d}"
def regime(series, ym):
    a, b = series.get(ym), series.get(ym_add(ym, -12))
    return None if a is None or b is None else ("하락기" if a < b else "상승기")
name = {c: f"{g} {n}" for g, n, c in E.REGIONS}
GANG = {"11680", "11650", "11710"}   # 강남3구 (참고 줄)
out = {}
for h in (12, 36, 60):
    k = f"f{h}"
    rows = []
    for o in obs:
        if k not in o: continue
        st = o["ym"]   # ms는 최신→과거 순: f{h}=chg(e−h, e)는 ms[e]에서 h개월 앞으로 → ym이 시작 달
        own = idx.get(fmap.get(o["code"]) or "", {})
        rows.append(dict(code=o["code"], st=st, f=o[k], own=regime(own, st), seo=regime(idx["서울"], st)))
    res = {"n": len(rows), "from": min(r["st"] for r in rows), "to": max(r["st"] for r in rows),
           "noIdx": sum(r["own"] is None for r in rows)}
    for key in ("own", "seo"):
        for rg in ("상승기", "하락기"):
            sel = [r for r in rows if r[key] == rg]
            res[f"{key}_{rg}"] = E.summarize(sel)
            res[f"{key}_{rg}_starts"] = sorted({r["st"][:4] for r in sel})
            res[f"{key}_{rg}_gang"] = E.summarize([r for r in sel if r["code"] in GANG])
    res["share_down_own"] = round(sum(r["own"] == "하락기" for r in rows) / max(1, sum(r["own"] is not None for r in rows)) * 100, 1)
    out[str(h)] = res
    print(f"\n=== {h}개월 칸: 표본 {res['n']} (시작 {res['from']}~{res['to']}), 지역지수 없음 {res['noIdx']}, 하락기 시작 비율 {res['share_down_own']}% ===")
    for key in ("own", "seo"):
        for rg in ("상승기", "하락기"):
            s = res[f"{key}_{rg}"]; g = res[f"{key}_{rg}_gang"]
            f = lambda s: "없음" if not s else f"n{s['n']} 오름{s['up']}% p10 {s['p10']} 중간 {s['med']} p90 {s['p90']} 기대 {s['ev']}"
            print(f" [{'자기지역' if key=='own' else '서울'}·{rg}] {f(s)} | 시작연도 {res[f'{key}_{rg}_starts']}")
            print(f"     강남3구만: {f(g)}")
# 지금 장세 (지역 자기 지수)
now = {}
for g, n, c in E.REGIONS:
    s = idx.get(fmap.get(c) or "", {})
    if s:
        last = max(s); now[c] = dict(name=f"{g} {n}", ym=last, r12=round((s[last] / s[ym_add(last, -12)] - 1) * 100, 1), reg=regime(s, last))
print("\n지금 하락기인 지역:", [(v["name"], v["r12"]) for v in now.values() if v["reg"] == "하락기"])
json.dump({"hz": out, "now": now}, open("/tmp/e_card_regime.json", "w"), ensure_ascii=False, indent=1)
