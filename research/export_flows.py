"""큰 뷰용 차트 밖 자료: 증시 자금(고객예탁금·신용잔고·펀드), 투자자별 순매수(코스피·코스닥) — 네이버 금융 일별 표.
노라무가 뷰를 바꾼 이유 중 '수급(빚투·신용·예탁금)'·'외국인 이탈'을 재기 위함. 결과: out/flow_deposit.csv, out/flow_inv_kospi.csv, out/flow_inv_kosdaq.csv"""
import os, io, time, datetime as dt
import pandas as pd, requests
OUT = "out"; os.makedirs(OUT, exist_ok=True)
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"
def tables(url):
    r = S.get(url, timeout=20); r.encoding = "euc-kr"
    return pd.read_html(io.StringIO(r.text))
def num(x):
    try: return float(str(x).replace(",", "").replace("+", ""))
    except Exception: return None
STOP = "2023-12-01"
# 1) 증시 자금 동향
rows = []
for page in range(1, 140):
    try: t = [x for x in tables(f"https://finance.naver.com/sise/sise_deposit.naver?page={page}") if x.shape[1] >= 9][0]
    except Exception as e: print("deposit fail", page, e); break
    t = t.dropna(how="all"); got = 0
    for _, r in t.iterrows():
        d = str(r.iloc[0])
        if len(d) != 8 or d[2] != ".": continue
        day = "20" + d.replace(".", "-"); got += 1
        rows.append(dict(date=day, deposit=num(r.iloc[1]), credit=num(r.iloc[3]), fund_eq=num(r.iloc[5]), fund_mix=num(r.iloc[7]), fund_bond=num(r.iloc[9]) if t.shape[1] > 9 else None))
    if not got or rows[-1]["date"] < STOP: break
    time.sleep(0.4)
pd.DataFrame(rows).drop_duplicates("date").sort_values("date").to_csv(f"{OUT}/flow_deposit.csv", index=False)
print("deposit", len(rows), rows[-1]["date"] if rows else None)
# 2) 투자자별 매매동향 (억원)
today = dt.date.today().strftime("%Y%m%d")
for sosok, nm in (("", "kospi"), ("01", "kosdaq")):
    rows = []
    for page in range(1, 120):
        try:
            ts = tables(f"https://finance.naver.com/sise/investorDealTrendDay.naver?bizdate={today}&sosok={sosok}&page={page}")
            t = [x for x in ts if x.shape[1] >= 10][0]
        except Exception as e: print(nm, "fail", page, e); break
        got = 0
        for _, r in t.iterrows():
            d = str(r.iloc[0])
            if len(d) != 8 or d[2] != ".": continue
            got += 1
            rows.append(dict(date="20" + d.replace(".", "-"), indiv=num(r.iloc[1]), foreign=num(r.iloc[2]), inst=num(r.iloc[3]),
                             fin_inv=num(r.iloc[4]), pension=num(r.iloc[9]) if t.shape[1] > 9 else None))
        if not got or rows[-1]["date"] < STOP: break
        time.sleep(0.4)
    pd.DataFrame(rows).drop_duplicates("date").sort_values("date").to_csv(f"{OUT}/flow_inv_{nm}.csv", index=False)
    print(nm, len(rows), rows[-1]["date"] if rows else None)
