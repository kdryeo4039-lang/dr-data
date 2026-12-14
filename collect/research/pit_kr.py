"""그때의 주도주 시험용 — 한국 전 종목 일봉(2005~, 상장폐지 종목 포함).
종목: 지금 상장 보통주(FDR 'KRX') + 2005년 이후 상장폐지 주권(FDR 'KRX-DELISTING'). 스팩·우선주 제외.
시세: 네이버 siseJson(수정주가, 폐지 종목도 마지막 거래일까지).
사용: python pit_kr.py SHARD NSHARD  → /tmp/pit_kr_{SHARD}.csv.gz  (code,name,mkt,delist,date,o,h,l,c,v)"""
import sys, time, gzip, csv, re, ast, requests, os
import FinanceDataReader as fdr
H = {"User-Agent": "Mozilla/5.0"}

def universe():
    a = fdr.StockListing("KRX")
    cur = [(r["Code"], r["Name"], r["Market"], "") for _, r in a.iterrows()
           if str(r["Code"]).endswith("0") and "스팩" not in str(r["Name"]) and r["Market"] in ("KOSPI", "KOSDAQ", "KOSDAQ GLOBAL")]
    d = fdr.StockListing("KRX-DELISTING")
    d = d[(d["SecuGroup"] == "주권") & (d["DelistingDate"] >= "2005-01-01")]
    dl = [(r["Symbol"], r["Name"], r["Market"], str(r["DelistingDate"])[:10]) for _, r in d.iterrows()
          if str(r["Symbol"]).endswith("0") and "스팩" not in str(r["Name"])]
    seen = set(); out = []
    for x in cur + dl:
        if x[0] in seen: continue
        seen.add(x[0]); out.append(x)
    return sorted(out)

def bars(code):
    for k in range(3):
        try:
            r = requests.get("https://api.finance.naver.com/siseJson.naver", headers=H, timeout=30,
                             params={"symbol": code, "requestType": 1, "startTime": "20050101", "endTime": "20261231", "timeframe": "day"})
            t = r.text.strip()
            if not t: return []
            rows = ast.literal_eval(re.sub(r"\s+", " ", t))
            return [x[:6] for x in rows[1:] if x and str(x[0]).isdigit()]
        except Exception as e:
            print("retry", code, repr(e)[:80], flush=True); time.sleep(2 + 3 * k)
    return None

if __name__ == "__main__":
    sh, ns = int(sys.argv[1]), int(sys.argv[2])
    U = universe(); my = [u for i, u in enumerate(U) if i % ns == sh]
    print("전체", len(U), "이 조각", len(my), flush=True)
    out = f"/tmp/pit_kr_{sh}.csv.gz"; ok = fail = 0; t0 = time.time()
    with gzip.open(out, "wt", newline="") as f:
        w = csv.writer(f); w.writerow(["code","name","mkt","delist","date","o","h","l","c","v"])
        for i, (code, name, mkt, dl) in enumerate(my):
            b = bars(code)
            if b is None: fail += 1; continue
            for x in b: w.writerow([code, name, mkt, dl] + list(x))
            ok += 1
            if i % 100 == 0: print(i, code, name, len(b), f"{time.time()-t0:.0f}s", flush=True)
            time.sleep(0.15)
    print("done", out, "성공", ok, "실패", fail, flush=True)
    open(os.environ.get("GITHUB_OUTPUT", "/dev/null"), "a").write(f"file={out}\n")
