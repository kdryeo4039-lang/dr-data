"""큰 뷰용 차트 밖 자료 — 네이버 금융 일별 표: 증시 자금(고객예탁금·신용잔고), 투자자별 순매수. 행 글자에서 날짜를 정규식으로 찾음(표 모양 바뀌어도 버팀)."""
import os, io, re, time, datetime as dt
import pandas as pd, requests
OUT = "out"; os.makedirs(OUT, exist_ok=True)
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"
DATE = re.compile(r"^(\d{2})\.(\d{2})\.(\d{2})$")
def rows_of(url):
    r = S.get(url, timeout=20); r.encoding = "euc-kr"
    out = []
    for t in pd.read_html(io.StringIO(r.text)):
        for _, row in t.iterrows():
            v = [str(x).strip() for x in row.tolist()]
            m = DATE.match(v[0]) if v else None
            if m:
                nums = []
                for x in v[1:]:
                    try: nums.append(float(x.replace(",", "")))
                    except Exception: nums.append(None)
                out.append(("20%s-%s-%s" % m.groups(), nums))
    return out, r.text[:300]
STOP = "2023-12-01"
def crawl(urlf, name, cols):
    allr = []
    for page in range(1, 160):
        try: rr, head = rows_of(urlf(page))
        except Exception as e: print(name, "fail", page, e); break
        if page == 1: print(name, "첫 쪽 행", len(rr), rr[:2] if rr else head)
        if not rr: break
        allr += rr
        if rr[-1][0] < STOP: break
        time.sleep(0.35)
    df = pd.DataFrame([dict(date=d, **{c: (n[i] if i < len(n) else None) for i, c in enumerate(cols)}) for d, n in allr])
    if len(df): df = df.drop_duplicates("date").sort_values("date")
    df.to_csv(f"{OUT}/{name}.csv", index=False); print(name, len(df), df.date.min() if len(df) else None, df.date.max() if len(df) else None)
crawl(lambda p: f"https://finance.naver.com/sise/sise_deposit.naver?page={p}", "flow_deposit",
      ["deposit", "deposit_chg", "credit", "credit_chg", "fund_eq", "fund_eq_chg", "fund_mix", "fund_mix_chg", "fund_bond", "fund_bond_chg"])
today = dt.date.today().strftime("%Y%m%d")
for sosok, nm in (("", "kospi"), ("01", "kosdaq")):
    crawl(lambda p: f"https://finance.naver.com/sise/investorDealTrendDay.naver?bizdate={today}&sosok={sosok}&page={p}", f"flow_inv_{nm}",
          ["indiv", "foreign", "inst", "fin_inv", "insur", "trust", "bank", "etc_fin", "pension", "etc_corp"])
