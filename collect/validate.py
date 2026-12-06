"""분석 화면의 판정 문장이 과거에 실제로 맞았는지 재는 검증 (일주일에 한 번, 결과 보고 기준을 바꾸지 않음).

출력 data/validate.json
  rs      상대강도: '업종보다 강함'(20일·60일 업종 대비 둘 다 +) 종목이 그 뒤 21·63거래일 동안 업종 평균보다 더 올랐나
          한국(코스피 200 + 코스닥 100, 약 4년) · 미국(S&P 500, 5년). 21거래일마다 한 번씩 표본 (겹치지 않게)
  regime  레짐: 종목 폭 5개 지표 판정(우호·중립·비우호)과 지수 60·120일선 위치별로, 그 뒤 20·60거래일 지수 수익률
  value   밸류: 과거 재무(그때의 PER)가 공짜 자료로 없어서 백테스트 불가 → 매주 '싼/비싼' 판정을 기록해 두고 63거래일(약 3개월) 지나면 채점
한계: 종목 목록이 '지금' 기준이라 그동안 빠진 종목(망한 회사)이 없음(생존 편향) — 레짐·상대강도 수치가 실제보다 좋게 나올 수 있음
"""
import io, os, sys, time, json, traceback, datetime as dt
import numpy as np
import pandas as pd
from common import get, save, load, KST
from regime import naver_daily, naver_top

NOW = dt.datetime.now(KST)
VER = 1


def stale():
    old = load("validate.json", {}) or {}
    if old.get("v") != VER or "force" in sys.argv:
        return True
    try:
        t = dt.datetime.strptime(old.get("at", ""), "%Y-%m-%d").replace(tzinfo=KST)
        return (NOW - t).days >= 6
    except ValueError:
        return True


# ---------------- 데이터 ----------------
def kr_data():
    base = load("kr_stocks.json", {}) or {}
    ind = {r["code"]: r.get("ind") for r in base.get("stocks", [])}
    lst = naver_top("KOSPI", 200) + naver_top("KOSDAQ", 100)
    closes = {}
    for s in lst:
        try:
            closes[s["code"]] = naver_daily(s["code"], 1000)["c"]
        except Exception as e:  # noqa: BLE001
            print("skip", s["code"], e)
        time.sleep(0.04)
    df = pd.DataFrame(closes).sort_index()
    idx = {}
    for sym, nm in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
        try:
            idx[nm] = naver_daily(sym, 1000)["c"].sort_index()
        except Exception as e:  # noqa: BLE001
            print("index fail", sym, e)
    return df, ind, idx


def us_data():
    import yfinance as yf
    html = get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies")
    tbl = pd.read_html(io.StringIO(html), attrs={"id": "constituents"})[0]
    ind = {str(t).replace(".", "-"): str(s) for t, s in zip(tbl["Symbol"], tbl["GICS Sector"])}
    df = yf.download(list(ind), period="5y", interval="1d", auto_adjust=True, progress=False, threads=True)["Close"]
    idx = {}
    for sym, nm in (("^GSPC", "S&P 500"), ("^NDX", "나스닥100")):
        s = yf.download(sym, period="5y", interval="1d", auto_adjust=True, progress=False)["Close"]
        idx[nm] = (s.iloc[:, 0] if isinstance(s, pd.DataFrame) else s).dropna()
    return df.sort_index(), ind, idx


# ---------------- 상대강도 ----------------
def rs_test(df, ind):
    df = df.dropna(axis=1, thresh=300).ffill()
    cols = [c for c in df.columns if ind.get(c)]
    df = df[cols]
    sect = pd.Series({c: ind[c] for c in cols})
    r20, r60 = df / df.shift(20) - 1, df / df.shift(60) - 1
    f21, f63 = df.shift(-21) / df - 1, df.shift(-63) / df - 1

    def vs_sector(x):   # 같은 업종 평균을 뺀 값 (업종에 종목이 2개 이상일 때만)
        g = x.T.groupby(sect)
        m, n = g.transform("mean").T, g.transform("count").T
        return (x - m).where(n >= 2)
    rs20, rs60, e21, e63 = vs_sector(r20), vs_sector(r60), vs_sector(f21), vs_sector(f63)
    dates = df.index[60:-21:21]
    rows, spreads = [], []
    for d in dates:
        a, b, x21, x63 = rs20.loc[d], rs60.loc[d], e21.loc[d], e63.loc[d]
        ok = a.notna() & b.notna() & x21.notna()
        strong, weak = ok & (a > 0) & (b > 0), ok & (a < 0) & (b < 0)
        if strong.sum() < 5 or weak.sum() < 5:
            continue
        s21, w21 = x21[strong].mean(), x21[weak].mean()
        spreads.append({"d": d.strftime("%Y-%m-%d"), "s": round(s21 * 100, 2), "w": round(w21 * 100, 2)})
        for grp, m in (("강함", strong), ("약함", weak), ("엇갈림", ok & ~strong & ~weak)):
            rows += [(grp, float(v21), float(v63) if pd.notna(v63) else None) for v21, v63 in zip(x21[m], x63[m])]

    def summ(g):
        a = [r for r in rows if r[0] == g]
        f = np.array([r[1] for r in a]) * 100
        f63 = np.array([r[2] for r in a if r[2] is not None]) * 100
        return {"n": len(a), "m21": round(float(f.mean()), 2) if len(f) else None, "hit21": round(float((f > 0).mean() * 100), 1) if len(f) else None,
                "m63": round(float(f63.mean()), 2) if len(f63) else None, "hit63": round(float((f63 > 0).mean() * 100), 1) if len(f63) else None}
    win = sum(1 for s in spreads if s["s"] > s["w"])
    return {"from": df.index[0].strftime("%Y-%m-%d"), "to": df.index[-1].strftime("%Y-%m-%d"), "stocks": len(cols),
            "groups": {g: summ(g) for g in ("강함", "엇갈림", "약함")}, "dates": len(spreads), "win": win, "spreads": spreads[-60:]}


# ---------------- 레짐 ----------------
def regime_test(df, idx):
    df = df.dropna(axis=1, thresh=300).ffill()
    ma = {n: df.rolling(n).mean() for n in (20, 60, 120)}
    p = {n: ((df > ma[n]) & ma[n].notna()).sum(axis=1) / ma[n].notna().sum(axis=1).replace(0, np.nan) * 100 for n in ma}
    ch = df.diff()
    adr = (ch > 0).sum(axis=1).rolling(20).sum() / (ch < 0).sum(axis=1).rolling(20).sum().replace(0, np.nan) * 100
    hi, lo = df.rolling(252, min_periods=200).max(), df.rolling(252, min_periods=200).min()
    nhnl = (df >= hi).sum(axis=1) - (df <= lo).sum(axis=1)
    up = (p[20] > 50).astype(int) + (p[60] > 50).astype(int) + (p[120] > 50).astype(int) + (adr > 100).astype(int) + (nhnl > 0).astype(int)
    verdict = up.map(lambda u: "우호" if u >= 4 else "비우호" if u <= 1 else "중립")
    valid = hi.notna().sum(axis=1) > df.shape[1] * 0.5
    out = {}
    for nm, s in idx.items():
        s = s.reindex(df.index).ffill()
        f20, f60 = s.shift(-20) / s - 1, s.shift(-60) / s - 1
        weak = (s < s.rolling(60).mean()) & (s < s.rolling(120).mean())
        strong = (s > s.rolling(60).mean()) & (s > s.rolling(120).mean())
        base = valid & f20.notna() & s.rolling(120).mean().notna()

        def st(mask):
            m = base & mask
            a, b = f20[m] * 100, f60[m & f60.notna()] * 100
            if len(a) < 20:
                return {"n": int(len(a))}
            return {"n": int(len(a)), "m20": round(float(a.mean()), 2), "up20": round(float((a > 0).mean() * 100), 1),
                    "m60": round(float(b.mean()), 2) if len(b) else None, "up60": round(float((b > 0).mean() * 100), 1) if len(b) else None}
        out[nm] = {"전체": st(pd.Series(True, index=df.index)), **{v: st(verdict == v) for v in ("우호", "중립", "비우호")},
                   "우호+지수 약세": st((verdict == "우호") & weak), "비우호+지수 강세": st((verdict == "비우호") & strong),
                   "지수 약세": st(weak), "지수 강세": st(strong)}
    return {"from": df.index[0].strftime("%Y-%m-%d"), "to": df.index[-1].strftime("%Y-%m-%d"), "stocks": int(df.shape[1]), "index": out}


# ---------------- 밸류 (전진 기록) ----------------
def value_flag(r, us):
    per, roe = r.get("per"), r.get("roe")
    if per is None:
        return None
    cheap = per > 0 and per < (15 if us else 10) and (roe or 0) > (15 if us else 10)
    dear = (per > (40 if us else 30) or per < 0) and (roe is None or roe < 10)
    return "싼" if cheap else "비싼" if dear else "보통"


def value_log():
    log = (load("state/claims.json", {}) or {}).get("snaps", [])
    today = NOW.strftime("%Y-%m-%d")
    cur = {}
    for mkt, fn in (("kr", "kr_stocks.json"), ("us", "us_stocks.json")):
        rows = (load(fn, {}) or {}).get("stocks", [])
        cur[mkt] = {r["code"]: r["close"] for r in rows if r.get("close")}
        snap = [[r["code"], value_flag(r, mkt == "us"), r["close"]] for r in rows if r.get("close") and value_flag(r, mkt == "us")]
        if snap and not any(s["d"] == today and s["mkt"] == mkt for s in log):
            log.append({"d": today, "mkt": mkt, "rows": snap})
    log = log[-60:]
    save("state/claims.json", {"snaps": log})
    res = {}
    for mkt in ("kr", "us"):
        scored, first = [], None
        for s in [x for x in log if x["mkt"] == mkt]:
            age = (NOW - dt.datetime.strptime(s["d"], "%Y-%m-%d").replace(tzinfo=KST)).days
            first = first or (dt.datetime.strptime(s["d"], "%Y-%m-%d") + dt.timedelta(days=91)).strftime("%Y-%m-%d")
            if age < 91:
                continue
            rr = [(f, cur[mkt][c] / p - 1) for c, f, p in s["rows"] if c in cur[mkt] and p]
            if len(rr) < 30:
                continue
            avg = np.mean([x for _, x in rr])
            scored.append({g: round(float(np.mean([x - avg for f, x in rr if f == g]) * 100), 2) for g in ("싼", "보통", "비싼") if any(f == g for f, _ in rr)})
        res[mkt] = {"snaps": len([x for x in log if x["mkt"] == mkt]), "scored": len(scored), "firstScore": first,
                    "avg": {g: round(float(np.mean([s[g] for s in scored if g in s])), 2) for g in ("싼", "보통", "비싼") if any(g in s for s in scored)} if scored else None}
    return res


def main():
    out = (load("validate.json", {}) or {})
    out["value"] = value_log()          # 밸류 기록은 매번 (같은 날 중복 없음)
    if stale():
        res = {"rs": {}, "regime": {}}
        for mkt, fn in (("kr", kr_data), ("us", us_data)):
            try:
                df, ind, idx = fn()
                print(mkt, "종목", df.shape)
                res["rs"][mkt] = rs_test(df, ind)
                res["regime"][mkt] = regime_test(df, idx)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        if res["rs"]:
            out.update(res)
            out["at"], out["v"] = NOW.strftime("%Y-%m-%d"), VER
    else:
        print("검증은 6일 안에 돌려서 건너뜀 (밸류 기록만)")
    out["note"] = "종목 목록이 지금 기준이라 생존 편향이 있음. 상대강도는 21거래일마다 표본, 레짐은 매일(겹침) — 독립 사례는 n보다 적음."
    out.pop("updated", None)
    save("validate.json", out)


if __name__ == "__main__":
    main()
