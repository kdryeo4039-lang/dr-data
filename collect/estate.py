"""부동산: 아파트 매매·전월세 실거래가(국토부) 지역별 집계 + 청약홈 분양 공고.

출력
  data/estate.json          지역 목록·월별 집계(매매 중위가, 전세 중위가, 전세가율, 월세비중, 갱신요구권, 갭)
  data/re/{code}.json       지역별 최근 3개월 매매 거래 목록
  data/subscribe.json       청약 공고 (일반·무순위), 주택형별 분양 최고가
  data/state/re_cache.json  지역·월별 집계 캐시 (지난 달은 다시 안 받음)
"""
import os, re, json, time, statistics as st, traceback, datetime as dt
import requests
from common import save, load, DATA, KST

K = os.environ.get("DATA_GO_KR_KEY", "").strip()
NOW = dt.datetime.now(KST)

REGIONS = [
    ("서울", "종로구", "11110"), ("서울", "중구", "11140"), ("서울", "용산구", "11170"), ("서울", "성동구", "11200"), ("서울", "광진구", "11215"),
    ("서울", "동대문구", "11230"), ("서울", "중랑구", "11260"), ("서울", "성북구", "11290"), ("서울", "강북구", "11305"), ("서울", "도봉구", "11320"),
    ("서울", "노원구", "11350"), ("서울", "은평구", "11380"), ("서울", "서대문구", "11410"), ("서울", "마포구", "11440"), ("서울", "양천구", "11470"),
    ("서울", "강서구", "11500"), ("서울", "구로구", "11530"), ("서울", "금천구", "11545"), ("서울", "영등포구", "11560"), ("서울", "동작구", "11590"),
    ("서울", "관악구", "11620"), ("서울", "서초구", "11650"), ("서울", "강남구", "11680"), ("서울", "송파구", "11710"), ("서울", "강동구", "11740"),
    ("경기", "성남 분당구", "41135"), ("경기", "과천시", "41290"), ("경기", "하남시", "41450"), ("경기", "광명시", "41210"), ("경기", "용인 수지구", "41465"),
    ("경기", "수원 영통구", "41117"), ("경기", "고양 일산동구", "41285"), ("경기", "화성시", "41590"),
    ("인천", "연수구", "28185"), ("인천", "부평구", "28237"),
    ("광역시", "부산 해운대구", "26350"), ("광역시", "부산 수영구", "26500"), ("광역시", "대구 수성구", "27260"), ("광역시", "대전 유성구", "30200"),
    ("광역시", "광주 남구", "29155"), ("광역시", "울산 남구", "31140"), ("세종", "세종시", "36110"),
    ("제주", "제주시", "50110"), ("제주", "서귀포시", "50130"),
]


def months(n):
    out, y, m = [], NOW.year, NOW.month
    for _ in range(n):
        out.append(f"{y}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


def tag(it, n):
    m = re.search(rf"<{n}>([^<]*)</{n}>", it)
    return m.group(1).strip() if m else ""


def fetch(svc, code, ym):
    rows, page, total = [], 1, 1
    while len(rows) < total and page <= 15:
        for i in range(3):
            try:
                r = requests.get(f"https://apis.data.go.kr/1613000/{svc}/get{svc}", params={"serviceKey": K, "LAWD_CD": code, "DEAL_YMD": ym, "numOfRows": 1000, "pageNo": page}, timeout=40)
                t = r.text
                if "<resultCode>000</resultCode>" not in t:
                    raise RuntimeError(t[:200])
                break
            except Exception as e:  # noqa: BLE001
                if i == 2:
                    raise
                time.sleep(2 + i * 3)
        total = int(tag(t, "totalCount") or 0)
        items = re.findall(r"<item>(.*?)</item>", t, re.S)
        if not items:
            break
        rows += items
        page += 1
    return rows


def n(s):
    s = str(s or "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def med(a):
    a = [x for x in a if x is not None]
    return round(st.median(a)) if a else None


def agg_month(code, ym):
    sale_raw = fetch("RTMSDataSvcAptTrade", code, ym)
    rent_raw = fetch("RTMSDataSvcAptRent", code, ym)
    sales, deals, cxs = [], [], {}
    for it in sale_raw:
        if tag(it, "cdealType") in ("O", "Y"):
            continue
        a, ar = n(tag(it, "dealAmount")), n(tag(it, "excluUseAr"))
        if not a or not ar:
            continue
        sales.append((a, ar))
        cxs.setdefault(f"{tag(it, 'aptNm')}|{tag(it, 'umdNm')}|{round(ar)}", []).append(a / ar)
        deals.append({"apt": tag(it, "aptNm"), "dong": tag(it, "umdNm"), "amt": a, "ar": ar, "fl": tag(it, "floor"), "by": tag(it, "buildYear"),
                      "d": f"{tag(it, 'dealYear')}-{int(tag(it, 'dealMonth') or 0):02d}-{int(tag(it, 'dealDay') or 0):02d}"})
    jeon, wol, rr, rr_n = [], 0, 0, 0
    for it in rent_raw:
        dep, mr, ar = n(tag(it, "deposit")), n(tag(it, "monthlyRent")), n(tag(it, "excluUseAr"))
        if not dep or not ar:
            continue
        if (mr or 0) > 0:
            wol += 1
        else:
            jeon.append((dep, ar))
        u = tag(it, "useRRRight")
        if u:
            rr_n += 1
            rr += 1 if "사용" in u else 0
    band = lambda xs: [a for a, ar in xs if 60 < ar <= 85]  # noqa: E731
    s85, j85 = med(band(sales)), med(band(jeon))
    rentN = len(jeon) + wol
    return {"n": len(sales), "med": med([a for a, _ in sales]), "pp": med([a / ar * 3.3058 for a, ar in sales]), "m85": s85,
            "jn": len(jeon), "jmed": med([d for d, _ in jeon]), "j85": j85,
            "jr": round(j85 / s85 * 100, 1) if s85 and j85 else None,
            "gap": round(s85 - j85) if s85 and j85 else None,
            "wolShare": round(wol / rentN * 100, 1) if rentN else None,
            "rrShare": round(rr / rentN * 100, 1) if rentN and rr_n else None,
            "cx": {k: [round(st.median(v), 1), len(v)] for k, v in cxs.items()}}, deals



def same_complex(code, ms, cache, min_pairs=5):
    """같은 단지·같은 면적(1㎡ 단위) 끼리만 비교한 가격 변화율.
    q: 달마다 '최근 3개월 vs 그 앞 3개월' 변화율 / y: '최근 3개월 vs 1년 전 같은 3개월'.
    이번 달은 신고가 덜 들어와서 빼고, 지난달까지로 계산."""
    def win(idx):   # ms는 최신순. idx 묶음의 단지별 ㎡당 가격(거래 수 가중 중앙에 가깝게: 달별 중앙값들의 중앙값)
        acc = {}
        for i in idx:
            if i >= len(ms):
                return None
            c = cache.get(f"{code}-{ms[i]}")
            if not c or "cx" not in c:
                return None
            for k, (v, nn) in c["cx"].items():
                acc.setdefault(k, []).extend([v] * min(nn, 3))
        return {k: st.median(v) for k, v in acc.items()}

    def chg(a, b):
        if a is None or b is None:
            return None
        r = [a[k] / b[k] for k in a.keys() & b.keys() if b[k]]
        return {"chg": round((st.median(r) - 1) * 100, 1), "n": len(r)} if len(r) >= min_pairs else None
    q = []
    for e in range(6, 0, -1):            # 끝 달: ms[e] (e=1이 지난달). 앞 6개 달 흐름
        x = chg(win([e, e + 1, e + 2]), win([e + 3, e + 4, e + 5]))
        if x:
            q.append({"ym": ms[e], **x})
    y = chg(win([1, 2, 3]), win([13, 14, 15]))
    return {"q": q, "y": y}

def regions():
    from concurrent.futures import ThreadPoolExecutor
    cache = (load("state/re_cache.json", {}) or {}).get("c", {})
    ms = months(16)
    fresh = set(ms[:2])  # 이번 달·지난 달은 신고가 계속 들어와서 매번 새로
    t0 = time.time()
    todo = [(code, ym) for _, _, code in REGIONS for ym in ms if f"{code}-{ym}" not in cache or ym in fresh or "cx" not in cache[f"{code}-{ym}"]]
    print("받을 지역·월", len(todo))
    deals_by = {}

    def job(cy):
        code, ym = cy
        if time.time() - t0 > 22 * 60:  # 시간 예산 — 남은 건 다음 실행에서
            return cy, None, None
        try:
            a, deals = agg_month(code, ym)
            return cy, a, deals
        except Exception as e:  # noqa: BLE001
            print("fail", code, ym, str(e)[:120])
            return cy, None, None
    with ThreadPoolExecutor(6) as ex:
        for (code, ym), a, deals in ex.map(job, todo):
            if a is not None:
                cache[f"{code}-{ym}"] = a
                if ym in ms[:3]:
                    deals_by.setdefault(code, []).extend(deals)
    print("받은 시간", round(time.time() - t0), "초")
    out = []
    os.makedirs(os.path.join(DATA, "re"), exist_ok=True)
    for grp, name, code in REGIONS:
        series, recent = [], []
        for ym in reversed(ms[:13]):
            key = f"{code}-{ym}"
            if key in cache:
                series.append({"ym": ym, **{k: v for k, v in cache[key].items() if k != "cx"}})
        sx = same_complex(code, ms, cache)
        recent = deals_by.get(code, [])
        if recent:
            recent.sort(key=lambda d: d["d"], reverse=True)
            with open(os.path.join(DATA, "re", code + ".json"), "w", encoding="utf-8") as f:
                json.dump({"code": code, "deals": recent[:600]}, f, ensure_ascii=False, separators=(",", ":"))

        def m3(k, i0, i1):
            v = [x.get(k) for x in series[i0:i1] if x.get(k)]
            return st.median(v) if v else None
        last3s, prev3s = m3("m85", -3, None), m3("m85", -6, -3)
        last3j, prev3j = m3("j85", -3, None), m3("j85", -6, -3)
        y1s = m3("m85", 0, 3)
        peak = max([m3("m85", i, i + 3) or 0 for i in range(0, max(1, len(series) - 2))] or [0])
        jr_now = round(last3j / last3s * 100, 1) if last3s and last3j else None
        jr_y = (lambda a, b: round(b / a * 100, 1) if a and b else None)(m3("m85", 0, 3), m3("j85", 0, 3))
        out.append({"grp": grp, "name": name, "code": code, "series": series,
                    "now": {"s85": last3s, "j85": last3j, "jr": jr_now, "jrChg": round(jr_now - jr_y, 1) if jr_now and jr_y else None,
                            "s6": round((last3s / prev3s - 1) * 100, 1) if last3s and prev3s else None,
                            "j6": round((last3j / prev3j - 1) * 100, 1) if last3j and prev3j else None,
                            "s1y": round((last3s / y1s - 1) * 100, 1) if last3s and y1s else None,
                            "peak": round((last3s / peak - 1) * 100, 1) if last3s and peak else None,
                            "gap": round(last3s - last3j) if last3s and last3j else None,
                            "n3": sum(x.get("n") or 0 for x in series[-4:-1]),
                            "wol": series[-2].get("wolShare") if len(series) > 1 else None, "rr": series[-2].get("rrShare") if len(series) > 1 else None,
                            "cxQ": sx["q"][-1]["chg"] if sx["q"] else None, "cxQn": sx["q"][-1]["n"] if sx["q"] else None,
                            "cxY": sx["y"]["chg"] if sx["y"] else None, "cxYn": sx["y"]["n"] if sx["y"] else None},
                    "cxSeries": sx["q"]})
        print("ok", name, len(series))
    save("state/re_cache.json", {"c": cache})
    save("estate.json", {"regions": out, "note": "전용 60~85㎡ 기준 3개월 중위가. 지수가 아니라 실거래 중위가로 계산. cxQ/cxY = 같은 단지·같은 면적끼리 비교한 3개월/1년 변화율(중앙값, ㎡당 가격)"})


def subscribe():
    B = "https://api.odcloud.kr/api/ApplyhomeInfoDetailSvc/v1/"
    since = (NOW - dt.timedelta(days=20)).strftime("%Y-%m-%d")

    def get(ep, **cond):
        p = {"page": 1, "perPage": 300, "serviceKey": K, "returnType": "JSON"}
        p.update(cond)
        r = requests.get(B + ep, params=p, timeout=40)
        r.raise_for_status()
        return r.json().get("data", [])
    rows = []
    for kind, dep, mep in (("일반", "getAPTLttotPblancDetail", "getAPTLttotPblancMdl"), ("무순위", "getRemndrLttotPblancDetail", "getRemndrLttotPblancMdl")):
        det = get(dep, **{"cond[RCRIT_PBLANC_DE::GTE]": since})
        for d in det:
            hm = d.get("HOUSE_MANAGE_NO")
            try:
                mdl = get(mep, **{"cond[HOUSE_MANAGE_NO::EQ]": hm})
            except Exception:  # noqa: BLE001
                mdl = []
            types = [{"ty": m.get("HOUSE_TY"), "ar": n(re.sub(r"[A-Z]+$", "", str(m.get("HOUSE_TY") or ""))), "top": n(m.get("LTTOT_TOP_AMOUNT")),
                      "hh": (m.get("SUPLY_HSHLDCO") or 0) + (m.get("SPSPLY_HSHLDCO") or 0)} for m in mdl]
            rows.append({"kind": kind, "type": d.get("HOUSE_SECD_NM"), "sub": d.get("HOUSE_DTL_SECD_NM"), "name": d.get("HOUSE_NM"), "addr": d.get("HSSPLY_ADRES"),
                         "area": d.get("SUBSCRPT_AREA_CODE_NM"), "hh": d.get("TOT_SUPLY_HSHLDCO") or sum(t["hh"] for t in types),
                         "pub": d.get("RCRIT_PBLANC_DE"), "rcpt0": d.get("RCEPT_BGNDE") or d.get("GNRL_RCEPT_BGNDE") or d.get("SPSPLY_RCEPT_BGNDE"),
                         "rcpt1": d.get("RCEPT_ENDDE") or d.get("GNRL_RCEPT_ENDDE") or d.get("SPSPLY_RCEPT_ENDDE"), "win": d.get("PRZWNER_PRESNATN_DE"),
                         "move": d.get("MVN_PREARNGE_YM"), "url": d.get("PBLANC_URL"), "priceCap": d.get("PARCPRC_ULS_AT"), "types": types})
            time.sleep(0.05)
    rows.sort(key=lambda r: r.get("rcpt0") or "", reverse=True)
    save("subscribe.json", {"rows": rows})


def main():
    if not K:
        print("DATA_GO_KR_KEY 없음")
        return
    for fn in (subscribe, regions):
        try:
            fn()
        except Exception:  # noqa: BLE001
            traceback.print_exc()


if __name__ == "__main__":
    main()
