"""그때의 주도주 시험용 — 한국 전 종목 일별 시세(폐지 종목 포함, 그날 상장돼 있던 전부).
자료: 한국거래소(pykrx). 출력: /tmp/pit_kr_{년}.csv.gz
열: date,code,name,mkt,open,high,low,close,vol,value,mcap,shares
사용: python pit_kr.py 2005 [2007]   (시작~끝 연도, 끝 포함)"""
import sys, time, gzip, csv, datetime as dt
from pykrx import stock

def days(y0, y1):
    d = dt.date(y0, 1, 1); end = min(dt.date(y1, 12, 31), dt.date.today())
    while d <= end:
        if d.weekday() < 5: yield d
        d += dt.timedelta(days=1)

def one(d):
    s = d.strftime("%Y%m%d"); rows = []
    for mkt in ("KOSPI", "KOSDAQ"):
        for k in range(3):
            try:
                o = stock.get_market_ohlcv_by_ticker(s, market=mkt)
                c = stock.get_market_cap_by_ticker(s, market=mkt)
                break
            except Exception as e:
                print("retry", s, mkt, e, flush=True); time.sleep(3 + 5 * k)
        else:
            return None
        if o is None or len(o) == 0 or float(o["거래량"].sum()) == 0: continue   # 휴장일
        for code, r in o.iterrows():
            cc = c.loc[code] if code in c.index else None
            rows.append([d.isoformat(), code, "", mkt, r["시가"], r["고가"], r["저가"], r["종가"], r["거래량"],
                         r.get("거래대금", ""), cc["시가총액"] if cc is not None else "", cc["상장주식수"] if cc is not None else ""])
    return rows

if __name__ == "__main__":
    A = [a for a in sys.argv[1:] if not a.startswith("--")]
    y0 = int(A[0]); y1 = int(A[1]) if len(A) > 1 else y0
    if "--probe" in sys.argv:
        for s in ("20050103", "20211001", "20261211"):
            o = stock.get_market_ohlcv_by_ticker(s, market="KOSPI"); print("probe", s, len(o), list(o.columns)[:8], flush=True)
        sys.exit(0)
    out = f"/tmp/pit_kr_{y0}" + (f"_{y1}" if y1 != y0 else "") + ".csv.gz"
    n = 0; t0 = time.time()
    with gzip.open(out, "wt", newline="") as f:
        w = csv.writer(f); w.writerow(["date","code","name","mkt","open","high","low","close","vol","value","mcap","shares"])
        for d in days(y0, y1):
            r = one(d)
            if r is None: print("FAIL", d, flush=True); continue
            if r: w.writerows(r); n += 1
            if n % 50 == 0 and r: print(d, n, "일", f"{time.time()-t0:.0f}s", flush=True)
    # 이름은 마지막 날짜 기준 한 번만(폐지 종목은 빈칸) — 분석엔 코드만 씀
    print("done", out, n, "거래일", flush=True)
    import os; open(os.environ.get("GITHUB_OUTPUT", "/dev/null"), "a").write(f"file={out}\n")
