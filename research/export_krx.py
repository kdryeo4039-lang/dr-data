"""KRX 전체 종목 이름·코드 목록 → out/krx_list.csv (연구용, 노라무 그림 종목 찾기)."""
import os, io, pandas as pd
os.makedirs("out", exist_ok=True)
df = None
try:
    import FinanceDataReader as fdr
    df = fdr.StockListing("KRX")[["Code", "Name", "Market"]]
except Exception as e:
    print("fdr 실패", e)
if df is None or df.empty:
    import requests
    r = requests.get("https://kind.krx.co.kr/corpgeneral/corpList.do", params={"method": "download", "searchType": "13"}, timeout=60)
    t = pd.read_html(io.StringIO(r.content.decode("euc-kr")))[0]
    df = pd.DataFrame({"Code": t["종목코드"].astype(str).str.zfill(6), "Name": t["회사명"], "Market": t.get("시장구분", "")})
df.to_csv("out/krx_list.csv", index=False)
print(len(df))
