"""PREREG A2 0단계 (동령 12/16 04:36 승인): R-ONE 표 3개의 '지역 목록·기간'만 셈. 결과값(3년 뒤 변화)은 계산 안 함.
쓰는 법 (GitHub Actions estate-macro-test, 입력 a2=inventory): python research/a2_regions.py inventory
- 매매지수 A_2024_00045, 중위 전세가율 A_2024_00073: 분류 중 가장 작은 단위(자식 없는 것)만
- 서울, 사이트 44곳(estate.REGIONS와 match), 시도·권역 합계는 뺌
- 미분양 T237973129847263: 분류 이름 단계별 개수와 시군구 단위가 있는지
로그에 목록·기간만 출력. 데이터 파일은 안 남김."""
import sys, os, time, collections
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from concurrent.futures import ThreadPoolExecutor
import estate_macro as M
from estate import REGIONS


def leaves(fulls):
    s = set(fulls)
    return [f for f in fulls if not any(g.startswith(f + ">") for g in s)]


def series_span(sid, cyc, start, cls_id):
    rs = M.rone_all("SttsApiTblData.do", STATBL_ID=sid, DTACYCLE_CD=cyc, CLS_ID=cls_id, START_WRTTIME=start)
    t = sorted(str(r["WRTTIME_IDTFR_ID"]) for r in rs if r.get("DTA_VAL") is not None)
    return (t[0], t[-1], len(t)) if t else None


def inventory_table(key):
    sid, cyc, start = M.TB[key]
    items = M.rone_all("SttsApiTblItm.do", STATBL_ID=sid)
    cls = {it["ITM_FULLNM"]: it["ITM_ID"] for it in items if it.get("ITM_TAG") == "분류"}
    fulls = list(cls)
    seen44 = {M.match(g, n, fulls) for g, n, _ in REGIONS} - {None}
    lv = leaves(fulls)
    cand = [f for f in lv if not f.startswith("서울") and f not in seen44 and ">" in f]
    print(f"\n=== {key} ({sid}) 분류 {len(fulls)} · 가장 작은 단위 {len(lv)} · 서울 밖·44곳 밖 후보 {len(cand)} · 44곳 매칭 {len(seen44)}")
    spans = {}
    with ThreadPoolExecutor(4) as ex:
        for f, sp in zip(cand, ex.map(lambda f: series_span(sid, cyc, start, cls[f]), cand)):
            spans[f] = sp
    by_sido = collections.Counter(f.split(">")[0] for f in cand if spans.get(f))
    print("  시도별 지역 수:", dict(sorted(by_sido.items(), key=lambda x: -x[1])))
    starts = collections.Counter((spans[f][0][:4] if spans.get(f) else "없음") for f in cand)
    print("  시작 연도별:", dict(sorted(starts.items())))
    # 달마다 몇 곳이 자료가 있나 (시작~끝 사이 전부 있다고 보고, 개수만)
    months = collections.Counter()
    for f, sp in spans.items():
        if not sp: continue
        y, m = int(sp[0][:4]), int(sp[0][4:6]); ye, me = int(sp[1][:4]), int(sp[1][4:6])
        while (y, m) <= (ye, me):
            months[f"{y}{m:02d}"] += 1; m += 1
            if m == 13: y, m = y + 1, 1
    for ym in ("200611", "201012", "201412", "201512", "201912", "202311"):
        print(f"  {ym} 자료 있는 지역 수: {months.get(ym, 0)}")
    print("  지역 목록:")
    for f in cand:
        print("   ", f, spans.get(f))
    return cand, spans


def sido_of(f):
    seg = f.split(">")
    return seg[1] if seg[0] == "전남광주" else seg[0]


GU_CITY = ("수원시", "성남시", "용인시", "고양시", "안양시", "안산시", "부천시", "화성시", "청주시", "천안시", "전주시", "포항시", "창원시")


def unsold_key(f, ucls):
    """매매지수 지역 → 미분양 분류 (PREREG A2 확정본). (시도, 마지막 이름) 정확히 같을 때만.
    광주·전남은 '전남광주>이름'. 구가 있는 시의 구는 None(②에서 뺌, 동령 12/16 18:52)."""
    seg = f.split(">"); last = seg[-1]
    if len(seg) >= 3 and seg[-2] in GU_CITY: return None
    top = "전남광주" if seg[0] == "전남광주" else seg[0]
    k = f"{top}>{last}"
    return k if k in ucls else None


def inventory_unsold(cand=None):
    sid, cyc, start = M.UNSOLD
    items = M.rone_all("SttsApiTblItm.do", STATBL_ID=sid)
    tags = collections.Counter(it.get("ITM_TAG") for it in items)
    cls = [it["ITM_FULLNM"] for it in items if it.get("ITM_TAG") == "분류"]
    depth = collections.Counter(f.count(">") for f in cls)
    print(f"\n=== 미분양 ({sid}) 항목 태그 {dict(tags)} · 분류 {len(cls)} · 단계별 {dict(sorted(depth.items()))}")
    print("  분류 예시(단계 2 이상):", [f for f in cls if f.count(">") >= 2][:40])
    print("  분류 전부:", cls)
    rs = M.rone_all("SttsApiTblData.do", STATBL_ID=sid, DTACYCLE_CD=cyc, START_WRTTIME="200001")
    t = sorted({str(r["WRTTIME_IDTFR_ID"]) for r in rs if r.get("DTA_VAL") is not None})
    print("  기간:", t[0] if t else None, "~", t[-1] if t else None, "달 수", len(t))
    if cand:
        ucls = set(cls); m = {f: unsold_key(f, ucls) for f in cand}
        ok = [f for f, k in m.items() if k]
        print(f"  매매지수 후보 {len(cand)} 중 미분양 이름 맞는 곳 {len(ok)}")
        print("  안 맞는 곳:", [f for f, k in m.items() if not k])
        print("  같은 미분양 칸을 여러 지역이 같이 쓰는 경우:", {k: v for k, v in collections.Counter(m.values()).items() if k and v > 1})


# ---------------- 본 계산 (PREREG 고정 dr-lab re/prereg/A2_2026-12-16.md, a2219f5) ----------------
import statistics as st


def ym_add(ym, k):
    y, m = int(ym[:4]), int(ym[4:6]) + k
    while m <= 0: y, m = y - 1, m + 12
    while m > 12: y, m = y + 1, m - 12
    return f"{y}{m:02d}"


def months(a, b):
    out, t = [], a
    while t <= b: out.append(t); t = ym_add(t, 1)
    return out


def get_series(key, fulls_want):
    sid, cyc, start = M.TB[key]
    items = M.rone_all("SttsApiTblItm.do", STATBL_ID=sid)
    cls = {it["ITM_FULLNM"]: it["ITM_ID"] for it in items if it.get("ITM_TAG") == "분류"}
    def job(f):
        if f not in cls: return f, {}
        for i in range(3):
            try:
                rs = M.rone_all("SttsApiTblData.do", STATBL_ID=sid, DTACYCLE_CD=cyc, CLS_ID=cls[f], START_WRTTIME=start)
                return f, {str(r["WRTTIME_IDTFR_ID"])[:6]: float(r["DTA_VAL"]) for r in rs if r.get("DTA_VAL") is not None}
            except Exception as e:  # noqa
                time.sleep(5)
        print("  받기 실패", key, f); return f, {}
    out = {}
    with ThreadPoolExecutor(4) as ex:
        for f, sr in ex.map(job, fulls_want): out[f] = sr
    return out, list(cls)


def run():
    items = M.rone_all("SttsApiTblItm.do", STATBL_ID=M.TB["mSale"][0])
    fulls = [it["ITM_FULLNM"] for it in items if it.get("ITM_TAG") == "분류"]
    seen44 = {M.match(g, n, fulls) for g, n, _ in REGIONS} - {None}
    lv = leaves(fulls)
    cand = [f for f in lv if not f.startswith("서울") and f not in seen44 and ">" in f]
    seen19 = [f for f in seen44 if not f.startswith("서울") and ">" in f]
    extra = ["경기", "부산", "대구", "인천", "충남", "경남"]
    IDX, _ = get_series("mSale", cand + seen19 + extra)
    JR, _ = get_series("jr", cand + seen19)
    rs = M.rone_all("SttsApiTblData.do", STATBL_ID=M.UNSOLD[0], DTACYCLE_CD=M.UNSOLD[1], START_WRTTIME="200001")
    U = {}
    for r in rs:
        if r.get("DTA_VAL") is None: continue
        U.setdefault(r.get("CLS_FULLNM") or r.get("CLS_NM"), {})[str(r["WRTTIME_IDTFR_ID"])[:6]] = float(r["DTA_VAL"])
    UN = {f: U[k] for f in cand + seen19 for k in [unsold_key(f, set(U))] if k}
    print(f"받음: 매매 {sum(1 for f in cand if IDX.get(f))}/{len(cand)} · 전세가율 {sum(1 for f in cand if JR.get(f))} · 미분양 {sum(1 for f in cand if f in UN)}")

    def fwd(f, t):
        s = IDX.get(f, {}); a, b = s.get(t), s.get(ym_add(t, 36))
        return (b / a - 1) * 100 if a and b else None

    def feat(name, f, t):
        if name == "jrDev5y":
            j = JR.get(f, {}); w = [j.get(ym_add(t, -k)) for k in range(60)]; w = [x for x in w if x is not None]
            return j[t] - st.mean(w) if t in j and len(w) >= 48 else None
        if name == "unsoldVs3y":
            u = UN.get(f)
            if not u: return None
            w = [u.get(ym_add(t, -k)) for k in range(1, 37)]; w = [x for x in w if x is not None]
            return (u[t] + 10) / (st.mean(w) + 10) if t in u and len(w) >= 30 else None
        if name == "past3y":
            s = IDX.get(f, {}); a, b = s.get(ym_add(t, -36)), s.get(t)
            return (b / a - 1) * 100 if a and b else None

    def tert(rows):
        rows = sorted(rows); k = len(rows) // 3
        return st.mean([r[1] for r in rows[-k:]]) - st.mean([r[1] for r in rows[:k]])

    def at(name, t, pool):
        rows = [(feat(name, f, t), fwd(f, t), sido_of(f)) for f in pool]
        rows = [r for r in rows if r[0] is not None and r[1] is not None]
        ga = tert([(a, b) for a, b, _ in rows]) if len(rows) >= 30 else None
        by = collections.defaultdict(list)
        for a, b, s in rows: by[s].append((a, b))
        per = {s: tert(v) for s, v in by.items() if len(v) >= 6}
        gn = st.mean(per.values()) if per else None
        return ga, gn, per, len(rows)

    WIN = {"jrDev5y": [("201512", "201911"), ("201912", "202311")], "unsoldVs3y": [("201512", "201911"), ("201912", "202311")],
           "past3y": [("200611", "201412"), ("201501", "202311")]}
    IND = {"jrDev5y": ["201512", "201812", "202112"], "unsoldVs3y": ["201512", "201812", "202112"],
           "past3y": ["200611", "200911", "201211", "201511", "201811", "202111"]}
    print("\n===== 판정 (안 본 139곳) =====")
    for name in ("jrDev5y", "unsoldVs3y", "past3y"):
        res = []; persido = collections.defaultdict(list); short = []
        for a, b in WIN[name]:
            vals = [at(name, t, cand) for t in months(a, b)]
            ga = [v[0] for v in vals if v[0] is not None]; gn = [v[1] for v in vals if v[1] is not None]
            nshort = sum(1 for v in vals if v[3] < 30); short.append(nshort / len(vals))
            for v in vals:
                for s, x in v[2].items(): persido[s].append(x)
            res.append((st.mean(ga) if ga else None, st.mean(gn) if gn else None, min(v[3] for v in vals), max(v[3] for v in vals)))
        ind = [at(name, t, cand)[1] for t in IND[name]]
        sign = 1 if (res[0][1] or 0) > 0 else -1
        c1 = all(x is not None and x * sign > 0 for r in res for x in r[:2])
        c2 = all(r[1] is not None and abs(r[1]) >= 2 for r in res)
        okind = [x for x in ind if x is not None]
        c3 = len(okind) > 0 and sum(1 for x in okind if x * sign > 0) >= (2 / 3) * len(okind)
        c4 = all(s <= 0.5 for s in short)
        print(f"\n[{name}]")
        for (a, b), r in zip(WIN[name], res):
            print(f"  {a}~{b}: (가) 서울 밖 전체 {r[0]:+.2f}%p | (나) 같은 시도 안 {r[1]:+.2f}%p | 지역 수 {r[2]}~{r[3]}")
        print(f"  겹치지 않는 시작점 (나): {[(t, None if x is None else round(x, 2)) for t, x in zip(IND[name], ind)]}")
        print(f"  시도별 (나) 평균: { {s: round(st.mean(v), 2) for s, v in sorted(persido.items())} }")
        print(f"  기준 1 방향 같음 {c1} · 2 (나) 2%p 이상 {c2} · 3 시작점 2/3 {c3} · 4 지역 수 {c4} → {'통과' if all((c1, c2, c3, c4)) else '확인 못 함'}")
        refv = []
        for a, b in WIN[name]:
            vv = []
            for t in months(a, b):
                rows = [(feat(name, f, t), fwd(f, t)) for f in seen19]
                rows = [r for r in rows if r[0] is not None and r[1] is not None]
                if len(rows) >= 9: vv.append(tert(rows))
            refv.append(round(st.mean(vv), 2) if vv else None)
        print(f"  참고(판정 아님): 본 것 서울 밖 19곳, 9곳 이상인 달만 위1/3−아래1/3: {refv}")

    print("\n===== 알려진 사실: 연간 변화 (전년 12월→12월, 매매지수) =====")
    for f in extra + cand[:6]:
        s = IDX.get(f, {})
        print("  ", f, {y: (round((s[f'{y}12'] / s[f'{y-1}12'] - 1) * 100, 2) if s.get(f'{y}12') and s.get(f'{y-1}12') else None) for y in (2008, 2012, 2021, 2022, 2023)})

    print("\n===== 눈으로: 숫자 극단 20개 =====")
    pts = []
    for name in ("jrDev5y", "unsoldVs3y", "past3y"):
        for a, b in WIN[name]:
            for t in months(a, b)[::6]:
                for f in cand:
                    x = feat(name, f, t); y = fwd(f, t)
                    if x is not None and y is not None: pts.append((name, t, f, x, y))
    for name in ("jrDev5y", "unsoldVs3y", "past3y"):
        p = sorted([q for q in pts if q[0] == name], key=lambda q: q[3])
        for q in p[:3] + p[-4:]:
            print(f"  {q[0]} {q[1]} {q[2]} 숫자 {q[3]:.2f} → 3년 뒤 {q[4]:+.1f}%")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "inventory"
    if not M.RK: print("RONE_KEY 없음"); sys.exit(0)
    if mode == "inventory":
        cand, _ = inventory_table("mSale")
        inventory_table("jr")
        inventory_unsold(cand)
    elif mode == "run":
        run()
