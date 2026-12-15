"""부동산 시장 환경: R-ONE(한국부동산원 공식 지수·전세가율·미분양) + ECOS(한국은행 금리·가계대출).

동령 12/7·12/15: 부동산은 같은 단지 지수·금리·공급·공식 지수 4가지를 다 붙인다. 이 파일이 2·3·4번.
- R-ONE: 월간 매매·전세 지수(아파트, 2003~), 주간 매매·전세 지수(최근 3년), 중위 매매가 대비 전세가(전세가율), 미분양
- ECOS: 기준금리, 예금은행 주택담보대출 금리(신규취급액), 예금취급기관 주택관련 가계대출 잔액
결과: data/estate_macro.json (지역 코드는 estate.py REGIONS와 같은 법정동 코드로 맞춤)
R-ONE 서버가 가끔 끊겨서(12/15 시험: ConnectionError·ReadTimeout) 재시도하고, 실패한 칸은 지난 수집값을 그대로 씀.
"""
import os, json, time, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from common import DATA, KST, load, save
from estate import REGIONS

RK = os.environ.get("RONE_KEY", "").strip()
EK = os.environ.get("ECOS_KEY", "").strip()
NOW = dt.datetime.now(KST)
T0 = time.time()
BUDGET = 25 * 60

S = requests.Session()
S.mount("https://", HTTPAdapter(max_retries=Retry(total=4, connect=4, read=3, backoff_factor=2, status_forcelist=(429, 500, 502, 503, 504))))

# ---------- R-ONE ----------
R = "https://www.reb.or.kr/r-one/openapi/"
TB = {
    "mSale": ("A_2024_00045", "MM", "200301"),          # (월) 매매가격지수_아파트
    "mJeon": ("A_2024_00050", "MM", "200301"),          # (월) 전세가격지수_아파트
    "jr":    ("A_2024_00073", "MM", "201201"),          # (월) 중위 매매가격 대비 전세가격_아파트 (%)
    "wSale": ("T244183132827305", "WK", f"{NOW.year - 3}01"),   # (주) 매매가격지수
    "wJeon": ("T247713133046872", "WK", f"{NOW.year - 3}01"),   # (주) 전세가격지수
}
UNSOLD = ("T237973129847263", "MM", "201001")   # 3·5년 시험용으로 길게         # 미분양주택현황
WIDE = ["전국", "수도권", "지방권", "서울", "강북지역", "강남지역", "경기", "인천", "부산", "대구", "대전", "광주", "울산", "세종", "제주"]


def rone(ep, **p):
    p.update({"KEY": RK, "Type": "json"})
    for i in range(3):
        try:
            j = S.get(R + ep, params=p, timeout=60).json()
            break
        except Exception as e:  # noqa: BLE001
            if i == 2:
                raise
            time.sleep(5 * (i + 1))
    head, rows = None, []
    for v in j.values():
        if isinstance(v, list):
            for part in v:
                if "head" in part: head = part["head"]
                if "row" in part: rows = part["row"]
    if head is None and "RESULT" in j and j["RESULT"].get("CODE") not in ("INFO-000", "INFO-200"):
        raise RuntimeError(f"R-ONE {ep} {j['RESULT']}")
    return rows


def rone_all(ep, **p):
    out = []
    for i in range(1, 80):
        rs = rone(ep, pIndex=i, pSize=1000, **p)
        out += rs
        if len(rs) < 1000:
            break
    return out


SIDO = {"서울": "서울", "경기": "경기", "인천": "인천", "세종": "세종", "제주": "제주"}


def match(grp, name, fulls):
    """REGIONS(예: '경기','성남 분당구') → 그 표의 분류 FULLNM (예: '경기>경부1권>성남시>분당구')."""
    toks = name.split()
    sido = SIDO.get(grp) or toks[0]
    last = toks[-1]
    pre = toks[:-1] if grp in SIDO else toks[1:-1]
    for f in fulls:
        seg = f.split(">")
        if sido not in seg and not (sido == "세종" and seg[0].startswith("세종")):
            continue
        if seg[-1] != last and not (last == "세종시" and seg[-1] in ("세종", "세종시")):
            continue
        if all(any(s.startswith(t) for s in seg) for t in pre):
            return f
    return None


def table(key, sid, cyc, start, want):
    """want: FULLNM 목록 → {FULLNM: [[시점, 값], ...]}. 분류(지역)마다 한 번씩 부름."""
    items = rone_all("SttsApiTblItm.do", STATBL_ID=sid)
    cls = {it["ITM_FULLNM"]: it["ITM_ID"] for it in items if it.get("ITM_TAG") == "분류"}
    out = {}

    def job(full):
        if time.time() - T0 > BUDGET:
            return full, None
        try:
            rs = rone_all("SttsApiTblData.do", STATBL_ID=sid, DTACYCLE_CD=cyc, CLS_ID=cls[full], START_WRTTIME=start)
            ser = sorted({str(r["WRTTIME_IDTFR_ID"]): round(float(r["DTA_VAL"]), 3) for r in rs if r.get("DTA_VAL") is not None}.items())
            return full, [list(x) for x in ser]
        except Exception as e:  # noqa: BLE001
            print("  fail", key, full, str(e)[:100])
            return full, None
    with ThreadPoolExecutor(4) as ex:
        for full, ser in ex.map(job, [f for f in want if f in cls]):
            if ser:
                out[full] = ser
    print(key, sid, "분류", len(cls), "받음", len(out), "/", len([f for f in want if f in cls]))
    return out, list(cls)


def unsold():
    rs = rone_all("SttsApiTblData.do", STATBL_ID=UNSOLD[0], DTACYCLE_CD=UNSOLD[1], START_WRTTIME=UNSOLD[2])
    out = {}
    for r in rs:
        if r.get("DTA_VAL") is None:
            continue
        k = f"{r.get('CLS_FULLNM') or r.get('CLS_NM')}|{r.get('ITM_FULLNM') or r.get('ITM_NM')}|{r.get('GRP_FULLNM') or r.get('GRP_NM') or ''}"
        out.setdefault(k, {})[str(r["WRTTIME_IDTFR_ID"])] = float(r["DTA_VAL"])
    # 너무 잘게 쪼개진 건 빼고, 시·도 이상(분류 단계 2 이하)만
    keep = {k: sorted(v.items()) for k, v in out.items() if k.split("|")[0].count(">") <= 1}
    print("미분양 행", len(rs), "계열", len(out), "남김", len(keep))
    return {k: [list(x) for x in v] for k, v in keep.items()}


# ---------- ECOS ----------
EC = {
    "base":  ("722Y001", "0101000", "한국은행 기준금리 (%)"),
    "mort":  ("121Y006", "BECBLA0302", "예금은행 주택담보대출 금리, 신규취급액 (%)"),
    "jeonL": ("121Y006", "BECBLA03041", "예금은행 전세자금대출 금리, 신규취급액 (%)"),
    "hhHouse": ("151Y005", "11100A0", "예금취급기관 주택관련 가계대출 잔액 (십억원)"),
}


def ecos(code, item, start="200501"):
    end = NOW.strftime("%Y%m")
    u = f"https://ecos.bok.or.kr/api/StatisticSearch/{EK}/json/kr/1/1000/{code}/M/{start}/{end}/{item}"
    j = S.get(u, timeout=60).json()
    rows = (j.get("StatisticSearch") or {}).get("row", [])
    if not rows:
        raise RuntimeError(f"ECOS {code}/{item}: {json.dumps(j, ensure_ascii=False)[:200]}")
    return [[r["TIME"], float(r["DATA_VALUE"])] for r in rows if r.get("DATA_VALUE") not in (None, "")]


# PREREG A (2026-12-15 동령 확인) 결과: 세 숫자 모두 '서울 25구 안에서도 같은 방향' 기준에서 실패 → 사이트에 안 내보냄(pickCheck 빼서 카드 줄이 안 뜸). 기록용으로만 남김.
# 재시험 02 (2026-12-15, collect/research/estate_3y_macro.py): 같은 달 44곳 위 1/3 − 아래 1/3, 3년 뒤 공식 매매지수 %p (앞 절반 / 뒤 절반)
PICK_CHECK = {
    "jrDev": {"spread": [7.2, 7.8], "from": "2015-12", "to": "2023-11", "topUp": [98, 56], "botUp": [85, 29], "topAvg": [19.0, 4.5], "botAvg": [11.8, -3.3]},
    "unsVs3y": {"spread": [-2.2, -4.3], "from": "2012-07", "to": "2023-11"},
    "past3y": {"spread": [-4.6, -8.3], "from": "2006-11", "to": "2023-11"},
    "natTiming": "주담대 금리 1년 변화 상관 앞 +0.01 / 뒤 −0.71, 전국 지난 3년 상승 앞 +0.43 / 뒤 −0.86 — 구간마다 방향이 달라서 전국 시점 판단엔 안 씀 (독립 3년 구간 5~6개뿐)",
}


# ---------- 요약 ----------
def at(ser, k):   # 끝에서 k번째 값
    return ser[-1 - k][1] if ser and len(ser) > k else None


def pct(a, b):
    return round((a / b - 1) * 100, 2) if a is not None and b else None


def summ_idx(m, w):
    s = {}
    if m:
        s.update({"m": m[-1][0], "m3": pct(at(m, 0), at(m, 3)), "m12": pct(at(m, 0), at(m, 12)), "m36": pct(at(m, 0), at(m, 36)),
                  "peak": pct(at(m, 0), max(v for _, v in m)), "peakAt": max(m, key=lambda x: x[1])[0]})
    if w:
        s.update({"w": w[-1][0], "w1": pct(at(w, 0), at(w, 1)), "w4": pct(at(w, 0), at(w, 4)), "w13": pct(at(w, 0), at(w, 13)),
                  "streak": streak(w)})
    return s


def streak(w):
    """몇 주째 같은 방향인지 (+면 연속 상승, -면 연속 하락)."""
    n, sgn = 0, 0
    for i in range(len(w) - 1, 0, -1):
        d = w[i][1] - w[i - 1][1]
        s = 1 if d > 0.005 else -1 if d < -0.005 else 0
        if s == 0 or (sgn and s != sgn):
            break
        sgn, n = s, n + 1
    return n * sgn


def main():
    prev = load("estate_macro_hist.json", {}) or {}
    out = {"updated": NOW.strftime("%Y-%m-%d %H:%M"), "rone": prev.get("rone", {}), "ecos": prev.get("ecos", {}), "unsold": prev.get("unsold", {}),
           "map": prev.get("map", {}), "src": {"rone": {k: v[0] for k, v in TB.items()} | {"unsold": UNSOLD[0]}, "ecos": {k: f"{c}/{i} {d}" for k, (c, i, d) in EC.items()}}}
    if EK:
        for k, (c, i, d) in EC.items():
            try:
                out["ecos"][k] = {"name": d, "s": ecos(c, i)}
                print("ECOS", k, out["ecos"][k]["s"][-1])
            except Exception as e:  # noqa: BLE001
                print("ECOS fail", k, str(e)[:160])
    else:
        print("ECOS_KEY 없음")
    if RK:
        for key, (sid, cyc, start) in TB.items():
            try:
                items = rone_all("SttsApiTblItm.do", STATBL_ID=sid)
                fulls = [it["ITM_FULLNM"] for it in items if it.get("ITM_TAG") == "분류"]
                mp = {code: match(g, n, fulls) for g, n, code in REGIONS}
                wide = [f for f in fulls if f.split(">")[-1] in WIDE and f.count(">") <= 1]
                out["map"][key] = {c: f for c, f in mp.items()}
                miss = [n for g, n, c in REGIONS if not mp[c]]
                if miss: print("  매칭 못 함", key, miss)
                got, _ = table(key, sid, cyc, start, sorted(set([f for f in mp.values() if f] + wide)))
                old = out["rone"].get(key, {})
                old.update(got)
                out["rone"][key] = old
            except Exception as e:  # noqa: BLE001
                print("R-ONE fail", key, str(e)[:160])
        try:
            u = unsold()
            if u: out["unsold"] = u
        except Exception as e:  # noqa: BLE001
            print("미분양 fail", str(e)[:160])
    else:
        print("RONE_KEY 없음")

    # 지역별 요약 (사이트 카드용)
    R_ = out["rone"]
    summ = {}
    for g, n, code in REGIONS:
        f = lambda k: (out["map"].get(k) or {}).get(code)
        x = {"name": n, "sale": summ_idx(R_.get("mSale", {}).get(f("mSale")), R_.get("wSale", {}).get(f("wSale"))),
             "jeon": summ_idx(R_.get("mJeon", {}).get(f("mJeon")), R_.get("wJeon", {}).get(f("wJeon")))}
        jr = R_.get("jr", {}).get(f("jr"))
        if jr: x["jr"] = {"now": jr[-1][1], "at": jr[-1][0], "y1": at(jr, 12), "y3": at(jr, 36), "avg5": round(sum(v for _, v in jr[-60:]) / len(jr[-60:]), 1)}
        summ[code] = x
    # 미분양: 지역 → 그 시·군·구(없으면 시)와 시·도 합계
    U = out.get("unsold") or {}
    uk = {k.split("|")[0]: k for k in U}
    def useries(full): return U.get(uk.get(full)) if full in uk else None
    def usum(ser, k):
        return {"now": at(ser, 0), "at": ser[-1][0], "y1": at(ser, 12), "y3": at(ser, 36), "hi": max(ser, key=lambda x: x[1])} if ser else None
    for g, n, code in REGIONS:
        toks = n.split(); sido = SIDO.get(g) or toks[0]
        if sido == "광주": sido = "전남광주"   # 2026-07부터 광주·전남이 '전남광주'로 묶여 나옴
        cand = [f"{sido}>{toks[-1]}"] + ([f"{sido}>{toks[-2]}시"] if len(toks) > 1 else []) + ([f"{sido}>{toks[0]}시"] if len(toks) > 1 and g in SIDO else [])
        if sido == "세종": cand = ["세종>세종시"]
        loc = next((c for c in cand if c in uk), None)
        summ[code]["unsold"] = {"loc": loc, "l": usum(useries(loc), 0) if loc else None, "sidoNm": sido, "sido": usum(useries(f"{sido}>계"), 0)}
    tot = {}
    for full, k in uk.items():
        if full.endswith(">계") or full.split(">")[-1].startswith("(구)"):   # (구)광주·(구)전남은 2026-06까지
            for t, v in U[k]: tot[t] = tot.get(t, 0) + v
    nat = sorted(tot.items())
    out["unsoldNat"] = usum([list(x) for x in nat], 0) if nat else None
    # 3년 보고 고르기 보강 — 재시험 02(12/15)에서 앞·뒤 두 구간 모두 같은 방향이었던 것만
    pick = {}
    for g, n, code in REGIONS:
        j = summ[code].get("jr")
        dev = round(j["now"] - j["avg5"], 1) if j and j.get("avg5") is not None else None
        loc = summ[code]["unsold"]["loc"]; us = useries(loc) if loc else None
        uv = None
        if us and len(us) >= 37:
            w = [v for _, v in us[-37:-1]]
            uv = round((us[-1][1] + 10) / (sum(w) / len(w) + 10), 2)
        pick[code] = {"jrDev": dev, "unsVs3y": uv}
    for k in ("jrDev", "unsVs3y"):
        vals = sorted(v[k] for v in pick.values() if v[k] is not None)
        for v in pick.values():
            if v[k] is not None and len(vals) > 1:
                v[k + "R"] = round(sum(x < v[k] for x in vals) / (len(vals) - 1), 2)   # 0 = 가장 낮음, 1 = 가장 높음
    for code, v in pick.items():
        summ[code]["pick"] = v
    out["pickCheck"] = PICK_CHECK
    out["summary"] = summ
    nat = {}
    for k in ("mSale", "mJeon", "wSale", "wJeon", "jr"):
        for full, ser in R_.get(k, {}).items():
            if full in ("전국", "수도권", "지방권", "서울"):
                nat.setdefault(full, {})[k] = ser[-1]
    out["wide"] = {full: {"sale": summ_idx(R_.get("mSale", {}).get(full), R_.get("wSale", {}).get(full)),
                          "jeon": summ_idx(R_.get("mJeon", {}).get(full), R_.get("wJeon", {}).get(full))}
                   for full in set(R_.get("wSale", {})) | set(R_.get("mSale", {})) if full.split(">")[-1] in WIDE}
    E = out["ecos"]

    def es(k):
        s = (E.get(k) or {}).get("s") or []
        return {"now": at(s, 0), "at": s[-1][0] if s else None, "m3": at(s, 3), "y1": at(s, 12), "y3": at(s, 36),
                "hi": max(s[-60:], key=lambda x: x[1]) if s else None, "lo": min(s[-60:], key=lambda x: x[1]) if s else None}
    out["rates"] = {k: es(k) for k in EC}
    hh = (E.get("hhHouse") or {}).get("s") or []
    if len(hh) > 12:
        out["rates"]["hhHouse"]["yoy"] = pct(hh[-1][1], hh[-13][1])
        out["rates"]["hhHouse"]["m3ann"] = round(((hh[-1][1] / hh[-4][1]) ** 4 - 1) * 100, 2)
    save("estate_macro_hist.json", out)   # 긴 시계열 전부 (3·5년 시험용)
    save("estate_macro.json", {k: out[k] for k in ("updated", "src", "summary", "wide", "rates", "unsoldNat") if k in out})   # 사이트 화면용 (가볍게)
    print("끝", round(time.time() - T0), "초")


if __name__ == "__main__":
    main()
