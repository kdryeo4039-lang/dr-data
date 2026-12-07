"""미장 '돈 쏠림' 재기용 — S&P500·나스닥100 현재 구성 종목 일봉(시가·고가·저가·종가·거래량) 전체 기간.
주의: 현재 구성 종목이라 사라진 종목(2000년 루슨트 등)은 빠짐(생존 편향). 결과: out/us_ohlcv.csv.gz, out/us_members.csv"""
import os, io, time, requests
import pandas as pd, yfinance as yf
OUT = "out"; os.makedirs(OUT, exist_ok=True)
H = {"User-Agent": "Mozilla/5.0"}
def wiki(url):
    return pd.read_html(io.StringIO(requests.get(url, headers=H, timeout=30).text))
sp = wiki("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies")[0]
sp = sp.rename(columns={"Symbol": "tk", "GICS Sector": "sector"})[["tk", "sector"]]; sp["idx"] = "SPX"
nq = None
for t in wiki("https://en.wikipedia.org/wiki/Nasdaq-100"):
    cols = [c for c in t.columns if str(c).lower() in ("ticker", "symbol")]
    if cols and len(t) > 90: nq = t.rename(columns={cols[0]: "tk"}); break
nq = nq[["tk"]].assign(sector=None, idx="NDX") if nq is not None else pd.DataFrame(columns=["tk", "sector", "idx"])
mem = pd.concat([sp, nq]); mem["tk"] = mem.tk.astype(str).str.replace(".", "-", regex=False)
mem.to_csv(f"{OUT}/us_members.csv", index=False)
tks = sorted(set(mem.tk)); print("tickers", len(tks))
parts = []
for i in range(0, len(tks), 50):
    b = tks[i:i + 50]
    try:
        d = yf.download(b, period="max", interval="1d", auto_adjust=True, group_by="ticker", threads=True, progress=False)
        for t in b:
            try:
                x = d[t][["Open", "High", "Low", "Close", "Volume"]].dropna()
                x = x[x.Volume > 0].round(4); x["tk"] = t; x.index.name = "date"
                parts.append(x.reset_index())
            except Exception: pass
    except Exception as e: print("batch fail", i, e)
    print(i, len(parts)); time.sleep(1)
for s in ("^GSPC", "^NDX", "^IXIC"):
    try:
        x = yf.download(s, period="max", interval="1d", auto_adjust=False, progress=False)
        if hasattr(x.columns, "levels"): x.columns = x.columns.get_level_values(0)
        x = x[["Open", "High", "Low", "Close", "Volume"]].dropna(); x["tk"] = s; x.index.name = "date"; parts.append(x.reset_index())
    except Exception as e: print("idx fail", s, e)
pd.concat(parts).to_csv(f"{OUT}/us_ohlcv.csv.gz", index=False, compression="gzip")
print("done", len(parts))
