"""시장 레짐: 한국(코스피·코스닥 시총 상위) · 미국(S&P 500) 브레드스 + VIX.

지표 5개 (EPT 시장 레짐 카드와 같은 항목)
  ① 20일선 위 종목 비율  ② 60일선 위  ③ 120일선 위   (50% 넘으면 ↑)
  ④ ADR 20일 = 20일간 상승 종목 수 합 ÷ 하락 종목 수 합 × 100   (100 넘으면 ↑)
  ⑤ 신고-신저 = 52주 신고가 종목 수 − 52주 신저가 종목 수   (0 넘으면 ↑)
판정: ↑ 4개 이상 우호 · 1개 이하 비우호 · 그 사이 중립
"""
import io, re, sys, time, traceback
import numpy as np
import pandas as pd
from common import get, save, load

HIST = 120  # 차트용 일수


def breadth(close: pd.DataFrame):
    close = close.sort_index().dropna(axis=1, thresh=130)
    close = close.ffill()
    out = {}
    ma = {n: close.rolling(n).mean() for n in (20, 60, 120)}
    chg = close.diff()
    up = (chg > 0).sum(axis=1)
    dn = (chg < 0).sum(axis=1)
    adr = up.rolling(20).sum() / dn.rolling(20).sum().replace(0, np.nan) * 100
    hi = close.rolling(252, min_periods=200).max()
    lo = close.rolling(252, min_periods=200).min()
    nh = (close >= hi).sum(axis=1)
    nl = (close <= lo).sum(axis=1)
    valid = close.notna().sum(axis=1)
    p = {n: ((close > ma[n]) & ma[n].notna()).sum(axis=1) / ma[n].notna().sum(axis=1).replace(0, np.nan) * 100 for n in ma}
    idx = close.index[-HIST:]
    out["hist"] = {
        "d": [d.strftime("%Y-%m-%d") for d in idx],
        "p20": [round(float(x), 1) for x in p[20].loc[idx]],
        "p60": [round(float(x), 1) for x in p[60].loc[idx]],
        "p120": [round(float(x), 1) for x in p[120].loc[idx]],
        "adr": [None if pd.isna(x) else round(float(x), 1) for x in adr.loc[idx]],
        "nhnl": [int(x) for x in (nh - nl).loc[idx]],
    }
    last = close.index[-1]
    m = {
        "p20": round(float(p[20].loc[last]), 1),
        "p60": round(float(p[60].loc[last]), 1),
        "p120": round(float(p[120].loc[last]), 1),
        "adr20": round(float(adr.loc[last]), 1),
        "nh": int(nh.loc[last]), "nl": int(nl.loc[last]), "nhnl": int(nh.loc[last] - nl.loc[last]),
        "n": int(valid.loc[last]), "date": last.strftime("%Y-%m-%d"),
    }
    ups = [bool(x) for x in (m["p20"] > 50, m["p60"] > 50, m["p120"] > 50, m["adr20"] > 100, m["nhnl"] > 0)]
    m["up"], m["down"] = int(sum(ups)), 5 - int(sum(ups))
    m["verdict"] = "우호" if m["up"] >= 4 else "비우호" if m["up"] <= 1 else "중립"
    m["flags"] = ups
    out["now"] = m
    return out


def index_state(s: pd.Series):
    s = s.dropna()
    last = float(s.iloc[-1])
    r = {"close": round(last, 2), "date": s.index[-1].strftime("%Y-%m-%d")}
    for n in (20, 60, 120):
        mv = float(s.rolling(n).mean().iloc[-1])
        r[f"ma{n}"] = round(mv, 2)
        r[f"above{n}"] = bool(last > mv)
    r["chg1d"] = round((last / float(s.iloc[-2]) - 1) * 100, 2)
    r["hist"] = {"d": [d.strftime("%Y-%m-%d") for d in s.index[-HIST:]], "c": [round(float(x), 2) for x in s.iloc[-HIST:]]}
    return r


# ---------------- 한국 (네이버 금융) ----------------
def naver_daily(symbol, count=300):
    t = get("https://fchart.stock.naver.com/sise.nhn", params={"symbol": symbol, "timeframe": "day", "count": count, "requestType": 0})
    rows = re.findall(r'data="([^"]+)"', t)
    recs = []
    for r in rows:
        f = r.split("|")
        if len(f) >= 5 and f[4] not in ("", "null"):
            recs.append((pd.Timestamp(f[0]), float(f[4]), float(f[1] or f[4]), float(f[2] or f[4]), float(f[3] or f[4]), float(f[5] or 0) if len(f) > 5 else 0))
    df = pd.DataFrame(recs, columns=["d", "c", "o", "h", "l", "v"]).set_index("d")
    return df


def naver_top(market, n):
    """시총 상위 종목 (코드, 이름). 모바일 API → 안 되면 PC 시세 페이지."""
    out = []
    try:
        for page in range(1, n // 100 + 2):
            j = get(f"https://m.stock.naver.com/api/stocks/marketValue/{market}", params={"page": page, "pageSize": 100}, as_json=True)
            for s in j.get("stocks", []):
                if s.get("stockEndType", "stock") == "stock" or True:
                    out.append({"code": s.get("itemCode"), "name": s.get("stockName"), "mcap": s.get("marketValue"),
                                "chg": s.get("fluctuationsRatio"), "close": s.get("closePrice")})
            if len(out) >= n:
                break
    except Exception as e:  # noqa: BLE001
        print("모바일 API 실패 → PC 페이지:", e)
        out = []
        sosok = 0 if market == "KOSPI" else 1
        for page in range(1, n // 50 + 2):
            h = get("https://finance.naver.com/sise/sise_market_sum.naver", params={"sosok": sosok, "page": page})
            for code, name in re.findall(r'/item/main\.naver\?code=(\d{6})" class="tltle">([^<]+)<', h):
                out.append({"code": code, "name": name})
            if len(out) >= n:
                break
    # 우선주·ETF 같은 것도 섞여 있을 수 있음 — 코드 6자리 숫자만
    seen, res = set(), []
    for s in out:
        c = str(s.get("code") or "")
        if re.fullmatch(r"\d{6}", c) and c not in seen:
            seen.add(c)
            res.append(s)
    return res[:n]


def korea():
    res = {"market": "한국", "universe": "코스피 시총 상위 200 + 코스닥 상위 100"}
    names = {}
    closes = {}
    for mkt, n in (("KOSPI", 200), ("KOSDAQ", 100)):
        lst = naver_top(mkt, n)
        print(mkt, len(lst), "종목")
        for s in lst:
            names[s["code"]] = s
            try:
                closes[s["code"]] = naver_daily(s["code"])["c"]
            except Exception as e:  # noqa: BLE001
                print("skip", s["code"], e)
            time.sleep(0.05)
    df = pd.DataFrame(closes)
    res.update(breadth(df))
    res["index"] = {}
    for sym, nm in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
        try:
            res["index"][nm] = index_state(naver_daily(sym)["c"])
        except Exception as e:  # noqa: BLE001
            print("index fail", sym, e)
    # 종목 목록 (시총순, 오늘 등락)
    last2 = df.ffill().iloc[-2:]
    lst = []
    for code, s in names.items():
        if code in df:
            c = df[code].dropna()
            if len(c) >= 2:
                lst.append({"code": code, "name": s.get("name"), "close": float(c.iloc[-1]), "chg": round((float(c.iloc[-1]) / float(c.iloc[-2]) - 1) * 100, 2)})
    res["stocks"] = lst
    return res


# ---------------- 미국 (S&P 500, yfinance) ----------------
def us():
    import yfinance as yf
    res = {"market": "미국", "universe": "S&P 500"}
    html = get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies")
    tbl = pd.read_html(io.StringIO(html), attrs={"id": "constituents"})[0]
    tickers = [str(t).replace(".", "-") for t in tbl["Symbol"]]
    print("S&P 500", len(tickers))
    data = yf.download(tickers, period="14mo", interval="1d", auto_adjust=True, progress=False, threads=True)["Close"]
    res.update(breadth(data))
    res["index"] = {}
    for sym, nm in (("^GSPC", "S&P 500"), ("^NDX", "나스닥100")):
        try:
            s = yf.download(sym, period="14mo", interval="1d", auto_adjust=True, progress=False)["Close"]
            if isinstance(s, pd.DataFrame):
                s = s.iloc[:, 0]
            res["index"][nm] = index_state(s)
        except Exception as e:  # noqa: BLE001
            print("index fail", sym, e)
    return res


def vix():
    t = get("https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv")
    df = pd.read_csv(io.StringIO(t))
    df.columns = [c.strip().upper() for c in df.columns]
    df["DATE"] = pd.to_datetime(df["DATE"])
    df = df.tail(260)
    last = float(df["CLOSE"].iloc[-1])
    pct = float((df["CLOSE"] < last).mean() * 100)
    return {"close": round(last, 2), "date": df["DATE"].iloc[-1].strftime("%Y-%m-%d"), "pct1y": round(pct, 1),
            "level": "낮음(안정)" if last < 15 else "보통" if last < 20 else "높음(불안)" if last < 30 else "공포",
            "hist": {"d": [d.strftime("%Y-%m-%d") for d in df["DATE"].tail(HIST)], "c": [round(float(x), 2) for x in df["CLOSE"].tail(HIST)]}}


def main():
    which = sys.argv[1:] or ["kr", "us"]
    old = load("regime.json", {}) or {}
    out = {k: old.get(k) for k in ("kr", "us", "vix")}
    errors = {}
    for k, fn in (("kr", korea), ("us", us), ("vix", vix)):
        if k == "vix" or k in which:
            try:
                out[k] = fn()
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                errors[k] = str(e)[:300]
    out["errors"] = errors
    save("regime.json", out)
    if errors and not any(out.get(k) for k in ("kr", "us")):
        sys.exit(1)


if __name__ == "__main__":
    main()
