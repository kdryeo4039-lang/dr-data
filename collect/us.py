"""미국 주식: S&P 500 + Gate 주식 선물에 있는 종목의 일봉·밸류·업종 상대강도·기관 보유·공매도.

출력
  data/us_stocks.json     종목 목록·밸류·상대강도 (사이트 왼쪽 목록·기업 분석)
  data/us/{T}.json        종목별 1년 일봉(시고저종·거래량), 같은 업종 비교 종목, 회사 설명
  data/state/us_info.json 재무 캐시 — 재무는 천천히 바뀌어서 하루에 일부만 새로 받음 (야후 요청 한도)
"""
import io, os, json, time, traceback, statistics as st, datetime as dt
import pandas as pd
import requests
from common import get, save, load, DATA, KST

NOW = dt.datetime.now(KST)
INFO_PER_RUN = 400      # 한 번에 새로 받는 재무 수 (첫 실행 160개에 4분 — 요청 한도 안)
INFO_BUDGET = 10 * 60   # 재무 받기 시간 한도(초)
YF2GICS = {"Technology": "Information Technology", "Financial Services": "Financials", "Healthcare": "Health Care",
           "Consumer Cyclical": "Consumer Discretionary", "Consumer Defensive": "Consumer Staples", "Basic Materials": "Materials",
           "Communication Services": "Communication Services", "Industrials": "Industrials", "Energy": "Energy",
           "Utilities": "Utilities", "Real Estate": "Real Estate"}
SECTOR_KO = {"Information Technology": "정보기술", "Financials": "금융", "Health Care": "헬스케어", "Consumer Discretionary": "경기소비재",
             "Consumer Staples": "필수소비재", "Materials": "소재", "Communication Services": "커뮤니케이션", "Industrials": "산업재",
             "Energy": "에너지", "Utilities": "유틸리티", "Real Estate": "부동산"}


def universe():
    html = get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies")
    tbl = pd.read_html(io.StringIO(html), attrs={"id": "constituents"})[0]
    sp = {str(t).replace(".", "-"): {"name": str(n), "sector": str(s), "sub": str(i)}
          for t, n, s, i in zip(tbl["Symbol"], tbl["Security"], tbl["GICS Sector"], tbl["GICS Sub-Industry"])}
    gate = {}
    try:
        j = requests.get("https://api.gateio.ws/api/v4/futures/usdt/contracts", timeout=40, headers={"user-agent": "dr-collector"}).json()
        for x in j:
            if x.get("contract_type") == "stocks" and not x.get("in_delisting") and x["name"].endswith("_USDT"):
                gate[x["name"][:-5]] = float(x.get("last_price") or x.get("mark_price") or 0)
    except Exception as e:  # noqa: BLE001
        print("Gate 목록 실패", e)
    return sp, gate


def ret(c, n):
    return round((c[-1] / c[-1 - n] - 1) * 100, 2) if len(c) > n and c[-1 - n] else None


def prices(tickers):
    import yfinance as yf
    out = {}
    for i in range(0, len(tickers), 200):
        chunk = tickers[i:i + 200]
        df = yf.download(chunk, period="14mo", interval="1d", auto_adjust=True, progress=False, threads=True, group_by="ticker")
        for t in chunk:
            try:
                d = df[t] if len(chunk) > 1 else df
                d = d.dropna(subset=["Close"])
                if len(d) > 30:
                    out[t] = d.tail(260)
            except Exception:  # noqa: BLE001
                pass
    return out


def fetch_info(t):
    import yfinance as yf
    i = yf.Ticker(t).info or {}
    f = lambda k: i.get(k) if isinstance(i.get(k), (int, float)) else None  # noqa: E731
    roe, inst, short, dy = f("returnOnEquity"), f("heldPercentInstitutions"), f("shortPercentOfFloat"), f("trailingAnnualDividendYield")
    return {"name": i.get("shortName") or i.get("longName"), "per": f("trailingPE"), "per_e": f("forwardPE"), "pbr": f("priceToBook"),
            "roe": round(roe * 100, 1) if roe is not None else None, "debt": f("debtToEquity"),
            "div": round(dy * 100, 2) if dy is not None else None, "mcap": f("marketCap"),
            "inst": round(inst * 100, 1) if inst is not None else None, "short": round(short * 100, 1) if short is not None else None,
            "sector": YF2GICS.get(i.get("sector")), "industry": i.get("industry"), "qt": i.get("quoteType"),
            "desc": (i.get("longBusinessSummary") or "")[:400], "t": NOW.strftime("%Y-%m-%d")}


def main():
    sp, gate = universe()
    tickers = sorted(set(sp) | set(gate))
    print("S&P 500", len(sp), "· Gate 주식", len(gate), "· 합계", len(tickers))
    px = prices(tickers)
    print("일봉 받음", len(px))
    # Gate 이름이 미국 티커와 다른 종목(예: 비상장·한국 종목)이 엉뚱한 미국 종목으로 잡히지 않게: 가격이 15% 넘게 다르면 버림
    for t, gp in gate.items():
        if t in px and t not in sp and gp > 0:
            c = float(px[t]["Close"].iloc[-1])
            if not (0.85 < c / gp < 1.18):
                print("가격 불일치로 뺌", t, round(c, 2), gp)
                del px[t]
    cache = (load("state/us_info.json", {}) or {}).get("i", {})
    order = sorted(px, key=lambda t: ((cache.get(t) or {}).get("t", ""), t not in gate, t not in sp))   # 오래된(없는) 것 먼저, 그중 Gate·S&P 겹치는 종목 먼저
    t0, n_new = time.time(), 0
    for t in order:
        if n_new >= INFO_PER_RUN or time.time() - t0 > INFO_BUDGET:
            break
        if (cache.get(t) or {}).get("t") == NOW.strftime("%Y-%m-%d"):
            continue
        try:
            cache[t] = fetch_info(t)
            n_new += 1
        except Exception as e:  # noqa: BLE001
            print("info 실패", t, str(e)[:80])
            if "Too Many Requests" in str(e) or "429" in str(e):
                break
        time.sleep(0.4)
    print("재무 새로 받음", n_new, "· 캐시", len(cache))
    save("state/us_info.json", {"i": cache})

    closes = {t: [float(x) for x in d["Close"]] for t, d in px.items()}
    rows = []
    for t, d in px.items():
        c, inf, s = closes[t], cache.get(t) or {}, sp.get(t) or {}
        rr = [c[i] / c[i - 1] - 1 for i in range(max(1, len(c) - 60), len(c))]
        sector = s.get("sector") or inf.get("sector")
        rows.append({"code": t, "name": s.get("name") or inf.get("name") or t, "mkt": "S&P 500" if t in sp else "Gate 선물", "gate": t in gate,
                     "close": round(c[-1], 2), "chg": round((c[-1] / c[-2] - 1) * 100, 2), "r1m": ret(c, 21), "r3m": ret(c, 63), "r6m": ret(c, 126),
                     "vol": round(st.pstdev(rr) * (252 ** 0.5) * 100, 1) if len(rr) > 20 else None,
                     "hi52": round(max(d["High"]), 2), "lo52": round(min(d["Low"]), 2),
                     "ind": sector, "indKo": SECTOR_KO.get(sector, "ETF·기타" if inf.get("qt") == "ETF" else "기타"), "sub": s.get("sub") or inf.get("industry"),
                     **{k: inf.get(k) for k in ("per", "per_e", "pbr", "roe", "debt", "div", "mcap", "inst", "short")}, "infoT": inf.get("t")})
    # 업종 상대강도: 같은 GICS 섹터(S&P 500 종목) 평균 수익률 대비. 섹터 없으면(ETF 등) S&P 500 평균 대비
    spr = [r for r in rows if r["mkt"] == "S&P 500" and len(closes[r["code"]]) > 61]
    m20 = sum(ret(closes[r["code"]], 20) or 0 for r in spr) / max(1, len(spr))
    m60 = sum(ret(closes[r["code"]], 60) or 0 for r in spr) / max(1, len(spr))
    by = {}
    for r in spr:
        by.setdefault(r["ind"], []).append(r)
    for r in rows:
        c = closes[r["code"]]
        grp = [g for g in by.get(r["ind"], []) if g["code"] != r["code"]] if r["ind"] else []
        g20 = sum(ret(closes[g["code"]], 20) or 0 for g in grp) / len(grp) if grp else m20
        g60 = sum(ret(closes[g["code"]], 60) or 0 for g in grp) / len(grp) if grp else m60
        r["rs20"] = round((ret(c, 20) or 0) - g20, 1) if len(c) > 61 else None
        r["rs60"] = round((ret(c, 60) or 0) - g60, 1) if len(c) > 61 else None
        r["rsBase"] = "업종" if grp else "S&P 500"
        r["indN"] = len(grp) + 1
    # 종목별 파일
    os.makedirs(os.path.join(DATA, "us"), exist_ok=True)
    bysub = {}
    for r in rows:
        bysub.setdefault(r["sub"], []).append(r)
    for r in rows:
        t, d = r["code"], px[r["code"]]
        same = [p for p in bysub.get(r["sub"], []) if p["code"] != t] or [p for p in by.get(r["ind"], []) if p["code"] != t]
        peers = [p["code"] for p in sorted(same, key=lambda p: -(p.get("mcap") or 0))[:8]]
        r2 = lambda s: [round(float(x), 4 if float(x) < 10 else 2) for x in s]  # noqa: E731
        with open(os.path.join(DATA, "us", t + ".json"), "w", encoding="utf-8") as f:
            json.dump({"code": t, "name": r["name"], "d": [x.strftime("%Y-%m-%d") for x in d.index], "o": r2(d["Open"]), "h": r2(d["High"]),
                       "l": r2(d["Low"]), "c": r2(d["Close"]), "v": [int(x) for x in d["Volume"].fillna(0)], "peers": peers,
                       "desc": (cache.get(t) or {}).get("desc", "")}, f, ensure_ascii=False, separators=(",", ":"))
    rows.sort(key=lambda r: -(r.get("mcap") or 0))
    save("us_stocks.json", {"stocks": rows, "mkt20": round(m20, 2), "mkt60": round(m60, 2),
                            "info": {"have": sum(1 for r in rows if r.get("infoT")), "n": len(rows)}})
    print("종목", len(rows))


LONG = {"NDX": "^NDX", "GSPC": "^GSPC", "QQQ": "QQQ", "SPY": "SPY", "SOXX": "SOXX", "NVDA": "NVDA", "TSLA": "TSLA", "AAPL": "AAPL",
        "MSFT": "MSFT", "KS11": "^KS11", "005930": "005930.KS", "000660": "000660.KS", "GOLD": "GC=F", "BTC": "BTC-USD"}


def long_weekly():
    """시나리오 탭 '장기 시야'용: 지수·대표 종목 주봉 전체 기간 → data/long/{이름}.json"""
    import yfinance as yf
    for k, t in LONG.items():
        try:
            d = yf.Ticker(t).history(period="max", interval="1wk", auto_adjust=True)
            if hasattr(d.columns, "levels"):
                d.columns = d.columns.get_level_values(0)
            d = d.dropna(subset=["Close"])
            if len(d) < 60:
                continue
            r2 = lambda s: [round(float(x), 4) for x in s]  # noqa: E731
            save(f"long/{k}.json", {"code": k, "src": t, "d": [x.strftime("%Y-%m-%d") for x in d.index], "o": r2(d["Open"]), "h": r2(d["High"]),
                                    "l": r2(d["Low"]), "c": r2(d["Close"])})
            print("장기 주봉", k, len(d))
        except Exception as e:  # noqa: BLE001
            print("장기 주봉 실패", k, e)


if __name__ == "__main__":
    try:
        long_weekly()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    try:
        main()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        raise
