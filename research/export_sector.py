"""'돈이 들어왔다' 재기용 — 한국 시가총액 상위 600종목 일별 종가·거래대금(종가×거래량)과 업종.
그가 말한 방법: '거래대금·차트 위치·시황 짬뽕', '흔적이 남는 자금을 추적하는데 그게 차트에 나옴', 외인·기관 순매수는 안 믿음.
결과: out/sector_map.csv (code,name,market,sector,industry,marcap), out/kr_value.csv.gz (date,code,close,value)"""
import os, time
import pandas as pd, FinanceDataReader as fdr
OUT = "out"; os.makedirs(OUT, exist_ok=True)
L = fdr.StockListing("KRX")
code = "Code" if "Code" in L else "Symbol"
mc = "Marcap" if "Marcap" in L else None
L = L[L["Market"].isin(["KOSPI", "KOSDAQ", "KOSDAQ GLOBAL"])]
if mc: L = L.sort_values(mc, ascending=False)
top = L.head(600)
try:
    Dd = fdr.StockListing("KRX-DESC")[[ "Code", "Sector", "Industry"]].rename(columns={"Code": code})
    top = top.merge(Dd, on=code, how="left")
except Exception as e:
    print("desc fail", e); top["Sector"] = None; top["Industry"] = None
top[[code, "Name", "Market", "Sector", "Industry"] + ([mc] if mc else [])].to_csv(f"{OUT}/sector_map.csv", index=False)
rows = []
for i, c in enumerate(top[code]):
    try:
        d = fdr.DataReader(c, "2016-01-01")
        d = d[["Close", "Volume"]].dropna()
        d["value"] = (d.Close * d.Volume).round(0)
        d = d.reset_index().rename(columns={d.index.name or "index": "date"})
        d["code"] = c; rows.append(d[["date", "code", "Close", "value"]])
    except Exception as e:
        print("fail", c, str(e)[:60])
    if i % 50 == 0: print(i, c)
    time.sleep(0.1)
pd.concat(rows).to_csv(f"{OUT}/kr_value.csv.gz", index=False, compression="gzip")
print("done", len(rows))
