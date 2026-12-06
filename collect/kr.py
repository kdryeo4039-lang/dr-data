"""한국 주식: 종목별 일봉·수급·밸류 + 증설 밸류체인(DART 공급계약·시설투자·유형자산취득).

출력
  data/kr_stocks.json   종목 목록·밸류·수급 요약·업종 상대강도 (사이트 왼쪽 목록·한눈에)
  data/kr/{code}.json   종목별 1년 일봉 종가·거래량, 20일 수급
  data/disclosures.json 최근 공시 표 (직전 대비·규모 대비)
  data/state/disc_hist.json  회사별 과거 공시 (직전 비교용, 누적)
"""
import io, os, re, sys, time, zipfile, traceback, datetime as dt
import requests
from common import get, save, load, DATA, KST
from regime import naver_daily, naver_top

KEY = os.environ.get("DART_KEY", "")
NOW = dt.datetime.now(KST)


def num(s):
    s = str(s or "").replace(",", "").replace("+", "").strip()
    m = re.search(r"-?\d+(\.\d+)?", s)
    return float(m.group()) if m else None


def eok(s):
    """'937조 9,224억' → 억 단위 숫자"""
    s = str(s or "")
    jo = re.search(r"([\d,]+)조", s)
    ek = re.search(r"([\d,]+)억", s)
    v = (num(jo.group(1)) or 0) * 10000 if jo else 0
    v += num(ek.group(1)) or 0 if ek else 0
    return v or None


# ---------------- 종목별 ----------------
def stock_detail(code):
    j = get(f"https://m.stock.naver.com/api/stock/{code}/integration", as_json=True)
    info = {x["code"]: x.get("value") for x in j.get("totalInfos", [])}
    per, pbr, eps, bps = num(info.get("per")), num(info.get("pbr")), num(info.get("eps")), num(info.get("bps"))
    v = {"per": per, "pbr": pbr, "roe": round(eps / bps * 100, 1) if eps and bps else None,
         "div": num(info.get("dividendYieldRatio")), "mcap": eok(info.get("marketValue")),
         "per_e": num(info.get("cnsPer")), "hi52": num(info.get("highPriceOf52Weeks")), "lo52": num(info.get("lowPriceOf52Weeks")),
         "ind": j.get("industryCode"), "peers": [p.get("itemCode") for p in (j.get("industryCompareInfo") or []) if p.get("itemCode") != code][:8],
         "desc": (j.get("description") or "")[:300]}
    t = get(f"https://m.stock.naver.com/api/stock/{code}/trend", params={"pageSize": 20}, as_json=True)
    flows = [{"d": x["bizdate"], "f": num(x.get("foreignerPureBuyQuant")), "o": num(x.get("organPureBuyQuant")),
              "i": num(x.get("individualPureBuyQuant")), "c": num(x.get("closePrice"))} for x in (t or [])]
    flows.reverse()
    return v, flows


def corp_codes():
    """DART 고유번호 ↔ 종목코드"""
    r = requests.get("https://opendart.fss.or.kr/api/corpCode.xml", params={"crtfc_key": KEY}, timeout=60)
    z = zipfile.ZipFile(io.BytesIO(r.content))
    t = z.read(z.namelist()[0]).decode("utf-8", "ignore")
    m = {}
    for blk in re.findall(r"<list>(.*?)</list>", t, re.S):
        sc = re.search(r"<stock_code>\s*(\d{6})\s*</stock_code>", blk)
        cc = re.search(r"<corp_code>(\d+)</corp_code>", blk)
        if sc and cc:
            m[sc.group(1)] = cc.group(1)
    return m


def debt_ratio(cc):
    """가장 최근 정기보고서(연결 우선)의 부채총계 ÷ 자본총계"""
    y = NOW.year
    for year, rc in ((y, "11014"), (y, "11012"), (y, "11013"), (y - 1, "11011"), (y - 1, "11014")):
        try:
            j = get("https://opendart.fss.or.kr/api/fnlttSinglAcnt.json", params={"crtfc_key": KEY, "corp_code": cc, "bsns_year": year, "reprt_code": rc}, as_json=True)
        except Exception:  # noqa: BLE001
            continue
        if j.get("status") != "000":
            continue
        rows = j.get("list", [])
        for fs in ("CFS", "OFS"):
            d = {r["account_nm"]: num(r.get("thstrm_amount")) for r in rows if r.get("fs_div") == fs and r.get("sj_div") == "BS"}
            if d.get("부채총계") and d.get("자본총계"):
                q = {"11014": "Q3", "11012": "Q2", "11013": "Q1", "11011": "Q4"}[rc]
                return round(d["부채총계"] / d["자본총계"] * 100, 1), f"{year}{q}"
    return None, None


def ret(c, n):
    return round((c[-1] / c[-1 - n] - 1) * 100, 2) if len(c) > n and c[-1 - n] else None


def stocks():
    base = load("regime.json", {}) or {}
    lst = ((base.get("kr") or {}).get("stocks")) or []
    if not lst:
        lst = naver_top("KOSPI", 200) + naver_top("KOSDAQ", 100)
    print("종목", len(lst))
    os.makedirs(os.path.join(DATA, "kr"), exist_ok=True)
    cmap = {}
    if KEY:
        try:
            cmap = corp_codes()
        except Exception as e:  # noqa: BLE001
            print("corpCode 실패", e)
    out, closes = [], {}
    dcache = (load("state/debt.json", {}) or {}).get("d", {})
    stale = sorted([x["code"] for x in lst], key=lambda c: (dcache.get(c) or {}).get("t", ""))[:40]
    for k, s in enumerate(lst):
        code = s["code"]
        try:
            df = naver_daily(code, 260)
            c = [float(x) for x in df["c"]]
            closes[code] = c
            v, flows = stock_detail(code)
            if code in stale and code in cmap and KEY:
                dr, drq = debt_ratio(cmap[code])
                dcache[code] = {"v": dr, "q": drq, "t": NOW.strftime("%Y-%m-%d")}
            dr, drq = (dcache.get(code) or {}).get("v"), (dcache.get(code) or {}).get("q")
            vol = None
            if len(c) > 61:
                import statistics as st
                rr = [c[i] / c[i - 1] - 1 for i in range(len(c) - 60, len(c))]
                vol = round(st.pstdev(rr) * (252 ** 0.5) * 100, 1)
            f20 = {k2: sum((x.get(k2) or 0) for x in flows) for k2 in ("f", "o", "i")}
            row = {"code": code, "name": s.get("name"), "mkt": "KOSPI" if k < 200 else "KOSDAQ", "close": c[-1],
                   "chg": round((c[-1] / c[-2] - 1) * 100, 2), "r1m": ret(c, 21), "r3m": ret(c, 63), "r6m": ret(c, 126),
                   "vol": vol, "debt": dr, "debtQ": drq, "f20": f20, **{kk: v[kk] for kk in ("per", "pbr", "roe", "div", "mcap", "per_e", "ind", "hi52", "lo52")}}
            out.append(row)
            json_path = os.path.join(DATA, "kr", code + ".json")
            import json
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump({"code": code, "name": s.get("name"), "d": [d.strftime("%Y-%m-%d") for d in df.index], "c": c,
                           "o": [float(x) for x in df["o"]], "h": [float(x) for x in df["h"]], "l": [float(x) for x in df["l"]],
                           "v": [float(x) for x in df["v"]], "flows": flows, "peers": v["peers"], "desc": v["desc"]}, f, ensure_ascii=False, separators=(",", ":"))
        except Exception as e:  # noqa: BLE001
            print("skip", code, e)
        time.sleep(0.05)
    # 업종 상대강도: 같은 업종코드 종목 평균 수익률 대비
    by = {}
    for r in out:
        by.setdefault(r["ind"], []).append(r)
    allm20 = [r for r in out if r["code"] in closes and len(closes[r["code"]]) > 61]
    mkt20 = sum(ret(closes[r["code"]], 20) or 0 for r in allm20) / max(1, len(allm20))
    mkt60 = sum(ret(closes[r["code"]], 60) or 0 for r in allm20) / max(1, len(allm20))
    for r in out:
        c = closes.get(r["code"], [])
        grp = [g for g in by.get(r["ind"], []) if g["code"] != r["code"] and len(closes.get(g["code"], [])) > 61]
        g20 = sum(ret(closes[g["code"]], 20) or 0 for g in grp) / len(grp) if grp else mkt20
        g60 = sum(ret(closes[g["code"]], 60) or 0 for g in grp) / len(grp) if grp else mkt60
        r["rs20"] = round((ret(c, 20) or 0) - g20, 1) if len(c) > 61 else None
        r["rs60"] = round((ret(c, 60) or 0) - g60, 1) if len(c) > 61 else None
        r["rsBase"] = "업종" if grp else "시장"
        r["indN"] = len(grp) + 1
    save("state/debt.json", {"d": dcache})
    save("kr_stocks.json", {"stocks": out, "mkt20": round(mkt20, 2), "mkt60": round(mkt60, 2)})


# ---------------- 증설 밸류체인 (DART) ----------------
CATS = (("공급계약", "단일판매ㆍ공급계약체결"), ("시설투자", "신규시설투자"), ("자산취득", "유형자산취득결정"))


def doc_text(rno):
    r = requests.get("https://opendart.fss.or.kr/api/document.xml", params={"crtfc_key": KEY, "rcept_no": rno}, timeout=40)
    z = zipfile.ZipFile(io.BytesIO(r.content))
    t = z.read(z.namelist()[0]).decode("utf-8", "ignore")
    t = re.sub(r"<style.*?</style>", " ", t, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", t)


def parse(t, cat):
    amt = re.findall(r"(?:계약금액 총액|계약금액|투자금액|취득금액|취득가액)\s*\(원\)\s*:?\s*([\d,]{6,})", t)
    rat = re.findall(r"(매출액\s*대비|자기자본\s*대비|자산총액\s*대비)\s*\(%\)\s*:?\s*([\d.]+)", t)
    what = None
    for p in (r"판매ㆍ공급계약 (?:내용|구분)\s+(.+?)\s+(?:- 체결계약명\s+(.+?)\s+)?2\.", r"투자구분\s+(.+?)\s+(?:- 투자대상\s+(.+?)\s+)?2\.", r"취득(?:물건명|목적물)\s+(.+?)\s+2\."):
        m = re.search(p, t)
        if m:
            what = " ".join(g for g in m.groups() if g)[:60]
            break
    cp = re.search(r"3\. 계약상대(?:방)?\s+(.+?)\s+-\s*(?:최근 ?매출액|회사와의 ?관계|주요사업)", t) or re.search(r"3\. 거래상대(?:방)?\s+(.+?)\s+4\.", t)
    a = num(amt[-1]) if amt else None
    return {"amt": round(a / 1e8) if a else None, "ratio": float(rat[-1][1]) if rat else None,
            "base": ({"매출액": "매출", "자기자본": "자기자본", "자산총액": "자산총액"}[re.sub(r"\s*대비", "", rat[-1][0]).strip()] if rat else None),
            "what": what, "cp": (cp.group(1).strip()[:40] if cp else None)}


def disclosures():
    if not KEY:
        print("DART_KEY 없음 → 공시 건너뜀")
        return
    hist = load("state/disc_hist.json", {}) or {}
    items = hist.get("items", {})  # rcept_no → row
    days = 60 if not items else 10
    d1 = NOW.strftime("%Y%m%d")
    d0 = (NOW - dt.timedelta(days=days)).strftime("%Y%m%d")
    cand = []
    # 기간이 길면 DART가 3개월 제한 → 30일씩 끊어서
    start = NOW - dt.timedelta(days=days)
    while start < NOW:
        end = min(NOW, start + dt.timedelta(days=30))
        p = 1
        while True:
            j = get("https://opendart.fss.or.kr/api/list.json", params={"crtfc_key": KEY, "bgn_de": start.strftime("%Y%m%d"), "end_de": end.strftime("%Y%m%d"), "pblntf_ty": "I", "page_count": 100, "page_no": p}, as_json=True)
            for x in j.get("list", []):
                n = x["report_nm"].strip()
                if n.startswith("[") or "해지" in n:  # 정정·해지는 제외
                    continue
                for cat, key in CATS:
                    if key in n.replace(" ", ""):
                        cand.append((cat, x))
            if p >= j.get("total_page", 1):
                break
            p += 1
        start = end + dt.timedelta(days=1)
    print("후보", len(cand), "기간", d0, d1)
    new = [(c, x) for c, x in cand if x["rcept_no"] not in items]
    new.sort(key=lambda cx: cx[1]["rcept_no"], reverse=True)
    for i, (cat, x) in enumerate(new[:250]):
        try:
            p = parse(doc_text(x["rcept_no"]), cat)
            items[x["rcept_no"]] = {"no": x["rcept_no"], "d": x["rcept_dt"], "corp": x["corp_name"], "code": x.get("stock_code"), "cat": cat,
                                    "sub": "자회사" if "자회사" in x["report_nm"] or "종속회사" in x["report_nm"] else "", **p}
        except Exception as e:  # noqa: BLE001
            print("doc fail", x["rcept_no"], e)
        time.sleep(0.05)
    # 1년 넘은 건 정리
    cut = (NOW - dt.timedelta(days=400)).strftime("%Y%m%d")
    items = {k: v for k, v in items.items() if v["d"] >= cut}
    save("state/disc_hist.json", {"items": items})
    # 직전 대비 (같은 회사·같은 종류의 바로 전 공시)
    rows = sorted(items.values(), key=lambda r: r["no"])
    last = {}
    for r in rows:
        k = (r["corp"], r["cat"])
        prev = last.get(k)
        r["prevAmt"] = prev["amt"] if prev else None
        r["x"] = round(r["amt"] / prev["amt"], 2) if prev and prev.get("amt") and r.get("amt") else None
        last[k] = r
    recent = [r for r in rows if r["d"] >= (NOW - dt.timedelta(days=21)).strftime("%Y%m%d")]
    recent.sort(key=lambda r: r["no"], reverse=True)
    big = [r for r in recent if (r.get("x") or 0) >= 1.5 or (r.get("ratio") or 0) >= 30]
    save("disclosures.json", {"rows": recent[:250], "big": big[:60], "total": len(items)})


def main():
    what = sys.argv[1:] or ["stocks", "disc"]
    if "disc" in what:
        try:
            disclosures()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    if "stocks" in what:
        stocks()


if __name__ == "__main__":
    main()
