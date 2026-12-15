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


def unsold_key(f, ucls):
    """매매지수 지역 → 미분양 분류. (시도, 마지막 이름) 또는 (시도, '시 구')가 정확히 같을 때만. 아니면 None."""
    seg = f.split(">"); sd = sido_of(f); last = seg[-1]
    for cand in (f"{sd}>{last}", f"{sd}>{seg[-2]} {last}" if len(seg) >= 3 else None, f"{sd}>{seg[-2]}{last}" if len(seg) >= 3 else None):
        if cand and cand in ucls: return cand
    return None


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


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "inventory"
    if not M.RK: print("RONE_KEY 없음"); sys.exit(0)
    if mode == "inventory":
        cand, _ = inventory_table("mSale")
        inventory_table("jr")
        inventory_unsold(cand)
    else:
        print("본 계산은 0단계 확정 뒤에 넣어요.")
