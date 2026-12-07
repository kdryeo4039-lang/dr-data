"""종베 규칙을 넓은 비교군에서 재기용 — 한국 시가총액 상위 800종목 일봉 시가·고가·저가·종가·거래량(2023-06~).
결과: out/kr_ohlcv.csv.gz (date,code,Open,High,Low,Close,Volume)"""
import os, time
import pandas as pd, FinanceDataReader as fdr
OUT = "out"; os.makedirs(OUT, exist_ok=True)
L = fdr.StockListing("KRX")
code = "Code" if "Code" in L else "Symbol"
L = L[L["Market"].isin(["KOSPI", "KOSDAQ", "KOSDAQ GLOBAL"])]
if "Marcap" in L: L = L.sort_values("Marcap", ascending=False)
rows = []
for i, c in enumerate(L[code].head(800)):
    try:
        d = fdr.DataReader(c, "2023-06-01")[["Open", "High", "Low", "Close", "Volume"]].dropna()
        d = d.reset_index().rename(columns={d.index.name or "index": "date"}); d["code"] = c
        rows.append(d)
    except Exception as e:
        print("fail", c, str(e)[:60])
    if i % 100 == 0: print(i, c)
    time.sleep(0.05)
pd.concat(rows).to_csv(f"{OUT}/kr_ohlcv.csv.gz", index=False, compression="gzip")
print("done", len(rows))
