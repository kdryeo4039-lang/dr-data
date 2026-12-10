"""종베 후보 (노라무 종가베팅 재현, 2026-12-08 연구).
그가 '종가베팅'이라 쓴 12건에서 뽑은 모양 — 이미 강한 추세 + 꼭지 근처 + 거래량 실린 강한 마감:
  그날 +3%↑, 그날 범위 위쪽 60%↑ 마감, 거래량 ≥ 20일 평균 1.5배, 종가가 20일선 +8%↑, 52주 고점 −10% 안, 20일 +10%↑
  + 시장 필터: 코스피·코스닥 둘 다 50일선 위 (아니면 '쉼').
청산 = 다음날 시가(그의 방식). 손절 칸 없음(다음날 시가에 무조건 정리).
과거(시총 상위 800, 거래대금 20일 평균 10억↑, 비용 0.25% 빼기 전):
  규칙 만들기 전 2024-06~2025-10: 필터 통과 1,696건 평균 +0.69% 중앙 +0.13% 승률 0.52 (전체 +0.16%)
  규칙 기간 2025-11~2026-11:      필터 통과 2,289건 평균 +1.21% 중앙 +0.18% 승률 0.53
  그의 실제 종가베팅 +1.13%(18건). 그의 JB 12건 중 7건이 이 규칙에 걸림.
  주의: 평균은 큰 갭 몇 개가 만듦(중앙은 0.1~0.2%). 하락장엔 신호가 거의 안 나옴.
업종 돈 몰림(12/8 추가): 그 종목 업종(KRX 산업분류 94개)의 거래대금 몫 10일 평균 ÷ 앞 60일 평균이 그날 업종들 중 상위 30%.
  그의 종베 10건 중 9건이 이 쪽(백분위 평균 0.80). 과거(시장 필터 켜진 날): 업종 상위 30% +0.88%(중앙 +0.22) vs 나머지 +0.56%(중앙 0) — 규칙 만들기 전 기간.
결과: data/jb_scan.json (오늘 후보 + 지난 후보 다음날 시가 채점 장부)"""
import json, os, time, datetime as dt
import numpy as np, pandas as pd
from common import DATA, KST
from regime import naver_daily, naver_top

ETF = ("KODEX", "TIGER", "KBSTAR", "RISE", "ACE", "SOL", "HANARO", "ARIRANG", "PLUS", "KoAct", "TIME", "WON", "BNK", "1Q", "TRUSTON", "UNICORN", "히어로즈", "마이티", "에셋플러스", "ETN")
COST = 0.25
BOOK = os.path.join(DATA, "jb_scan.json")
IND = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "industry_map.json"), encoding="utf-8"))

def sector_rank(frames):
    """업종별 거래대금 몫 변화(10일 ÷ 앞 60일)와 그날 업종 순위 함수."""
    V = pd.DataFrame({c: d.Close * d.Volume for c, d in frames.items() if c in IND}).fillna(0)
    if V.empty or len(V) < 80: return None
    tot = V.sum(axis=1); G = V.T.groupby(pd.Series({c: IND[c] for c in V.columns})).sum().T
    sh = G.div(tot, axis=0); ch = (sh.iloc[-10:].mean() / sh.iloc[-70:-10].mean()).replace([np.inf, -np.inf], np.nan).dropna()
    def rank(code):
        if code not in IND or IND[code] not in G: return None, None
        g = G[IND[code]] - V[code]; s2 = g / tot; b = s2.iloc[-70:-10].mean()
        if not b > 0: return None, None
        v = float(s2.iloc[-10:].mean() / b)
        return round(float((ch < v).mean()), 2), IND[code]
    return rank

def frame(code, n=300):
    d = naver_daily(code, n).rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
    return d[(d.High > 0) & (d.Low > 0)].sort_index()

def check(d):
    if len(d) < 220: return None
    O, H, L, C, V = (d[k].values.astype(float) for k in ("Open", "High", "Low", "Close", "Volume"))
    j = len(d) - 1
    val20 = float(np.mean(C[-20:] * V[-20:]))
    rng = H[j] - L[j] + 1e-9
    f = dict(dayRet=C[j] / C[j - 1] - 1, closeLoc=(C[j] - L[j]) / rng, volX=V[j] / (np.mean(V[j - 20:j]) + 1),
             ma20=C[j] / np.mean(C[j - 19:j + 1]) - 1, fromHigh=C[j] / H[max(0, j - 249):j + 1].max() - 1, ret20=C[j] / C[j - 20] - 1, val20=val20)
    f["hit"] = bool(f["dayRet"] >= 0.03 and f["closeLoc"] >= 0.6 and f["volX"] >= 1.5 and f["ma20"] >= 0.08 and f["fromHigh"] >= -0.10 and f["ret20"] >= 0.10 and val20 >= 1e9)
    return f

def swings_low(L, H, th):
    lows = []; mode = "dn"; ext = L[0]; ei = 0
    for i in range(1, len(L)):
        if mode == "dn":
            if L[i] < ext: ext, ei = L[i], i
            elif H[i] / ext - 1 > th: lows.append((ei, ext)); mode = "up"; ext, ei = H[i], i
        else:
            if H[i] > ext: ext, ei = H[i], i
            elif 1 - L[i] / ext > th: mode = "dn"; ext, ei = L[i], i
    return lows

def sup_check(d):
    """눌림 자리(노라무 '지지 지키기' 16건 모양에서 뽑은 전술 — 그의 고르기 재현은 아님):
    20일 고점 돌파 없음 · 20일선 ±5% · 최근 스윙 저점이 6봉 안 · 52주 고점 −15% 아래 · 손절(스윙 저점)까지 3~8%."""
    if len(d) < 260: return None
    H, L, C, V = (d[k].values.astype(float) for k in ("High", "Low", "Close", "Volume")); j = len(d) - 1
    if np.mean(C[-20:] * V[-20:]) < 1e9: return None
    th = max(0.05, 2.0 * np.median((H[j-60:j+1] - L[j-60:j+1]) / C[j-60:j+1]))
    lows = swings_low(L[j-120:j+1], H[j-120:j+1], th)
    if not lows: return None
    since = 120 - lows[-1][0]; stop = float(lows[-1][1]); sw = C[j] / stop - 1
    ok = (C[j] <= H[j-20:j].max()) and abs(C[j] / C[j-19:j+1].mean() - 1) <= 0.05 and since <= 6 and C[j] / H[j-250:j+1].max() - 1 <= -0.15 and 0.03 <= sw <= 0.08
    return dict(hit=bool(ok), stop=stop, stopW=round(float(sw), 4), fromHigh=round(float(C[j] / H[j-250:j+1].max() - 1), 4), since=int(since))

def env_check(d):
    """노라무 P565(공개 글) '이평 정배열 + 엔벨로프(20,9) 하단 터치 → 반등'. 오늘 저가가 처음 엔벨 하단(20일선 −9%)에 닿음.
    지난 검증(국장 상위 800, 2024-06~): 1ATR 먼저 닿기 이김 0.57/짐 0.39(순 +0.18), 정배열 없는 터치 순 +0.08. 앞/뒤 절반 +0.22/+0.15."""
    if len(d) < 260: return None
    C = d.Close.astype(float); L = d.Low.astype(float); H = d.High.astype(float); O = d.Open.astype(float)
    m = {n: C.rolling(n).mean() for n in (20, 60, 120, 240)}
    if np.mean((C * d.Volume).iloc[-20:]) < 1e9: return None
    env = m[20] * 0.91
    up = m[20].iat[-1] > m[60].iat[-1] > m[120].iat[-1] > m[240].iat[-1]
    touch = L.iat[-1] <= env.iat[-1] and L.iat[-2] > env.iat[-2]
    atr = float(((H - L) / C).iloc[-21:-1].mean())
    entry = float(min(O.iat[-1], env.iat[-1]))
    return dict(hit=bool(up and touch), entry=round(entry, 1), atr=round(atr, 4), gap60=round(float(m[60].iat[-1] / m[240].iat[-1] - 1), 3))

def market_ok():
    out = {}
    for sym in ("KOSPI", "KOSDAQ"):
        c = naver_daily(sym, 120)["c"].sort_index()
        out[sym] = dict(close=float(c.iat[-1]), ma50=round(float(c.iloc[-50:].mean()), 2), above=bool(c.iat[-1] > c.iloc[-50:].mean()))
    return all(v["above"] for v in out.values()), out

def main():
    now = dt.datetime.now(KST)
    old = {}
    if os.path.exists(BOOK):
        try: old = json.load(open(BOOK, encoding="utf-8"))
        except Exception: old = {}
    book = old.get("book", [])
    mk, idx = market_ok()
    top = []
    for m in ("KOSPI", "KOSDAQ"):
        top += [t for t in naver_top(m, 430) if not str(t.get("name", "")).startswith(ETF) and "ETN" not in str(t.get("name", "")) and str(t["code"]).endswith("0")][:400]
    names = {t["code"]: t["name"] for t in top}
    today = None; hits = []; frames = {}; sups = []; envs = []
    pend = {b["code"] for b in book if b.get("nextOpen") is None}
    for t in top:
        c = t["code"]
        try:
            d = frame(c); frames[c] = d
            today = max(today, d.index[-1]) if today is not None else d.index[-1]
            f = check(d)
            g = sup_check(d)
            if g and g["hit"]:
                sups.append(dict(code=c, name=names[c], close=float(d.Close.iat[-1]), last=str(d.index[-1].date()), **{k: v for k, v in g.items() if k != "hit"}))
            e = env_check(d)
            if e and e["hit"]:
                envs.append(dict(code=c, name=names[c], close=float(d.Close.iat[-1]), last=str(d.index[-1].date()), **{k: v for k, v in e.items() if k != "hit"}))
            if f and f["hit"]:
                hits.append(dict(code=c, name=names[c], close=float(d.Close.iat[-1]), last=str(d.index[-1].date()), **{k: round(float(v), 4) for k, v in f.items() if k != "hit"}))
        except Exception as e: print("skip", c, e)
        time.sleep(0.12)
    # 지난 후보 채점: 신호 날 다음 거래일 시가
    for b in book:
        if b.get("nextOpen") is not None: continue
        d = frames.get(b["code"])
        if d is None:
            try: d = frame(b["code"], 30)
            except Exception: continue
        nxt = d[d.index > pd.Timestamp(b["date"])]
        if len(nxt):
            o = float(nxt.Open.iat[0]); b["nextOpen"] = o; b["ret"] = round((o / b["close"] - 1) * 100, 2); b["openDate"] = str(nxt.index[0].date())
    day = str(pd.Timestamp(today).date()) if today is not None else now.strftime("%Y-%m-%d")
    hits = [h for h in hits if h.pop("last") == day]          # 거래정지 등으로 오늘 봉 없는 종목 제외
    rk = sector_rank(frames)
    for h in hits:
        pct, nm = rk(h["code"]) if rk else (None, None)
        h["sectPct"] = pct; h["industry"] = nm; h["sect"] = bool(pct is not None and pct >= 0.7)
    hits.sort(key=lambda h: (not h["sect"], -h["volX"]))
    sups = [h for h in sups if h.pop("last") == day]
    for h in sups:
        pct, nm = rk(h["code"]) if rk else (None, None)
        h["sectPct"] = pct; h["industry"] = nm; h["sect"] = bool(pct is not None and pct >= 0.7)
    sups.sort(key=lambda h: (not h["sect"], h["stopW"]))
    sbook = old.get("sup", {}).get("book", [])
    # 눌림 장부 채점: 종가가 손절(스윙 저점) 아래로 마감하면 다음날 시가에 정리, 아니면 20봉 뒤 종가
    for b in sbook:
        if b.get("ret") is not None: continue
        d = frames.get(b["code"])
        if d is None:
            try: d = frame(b["code"], 60)
            except Exception: continue
        aft = d[d.index > pd.Timestamp(b["date"])]
        ex = None
        for k in range(min(len(aft), 20)):
            if aft.Close.iat[k] < b["stop"]:
                if k + 1 < len(aft): ex = (float(aft.Open.iat[k + 1]), str(aft.index[k + 1].date()), "손절")
                break
        else:
            if len(aft) >= 20: ex = (float(aft.Close.iat[19]), str(aft.index[19].date()), "20일")
        if ex:
            r = ex[0] / b["close"] - 1; risk = b["close"] / b["stop"] - 1
            b.update(ret=round(r * 100, 2), R=round(r / risk, 2) if risk > 0 else None, exitDate=ex[1], how=ex[2])
    if not any(b["date"] == day for b in sbook):
        for h in sups:
            sbook.append(dict(date=day, code=h["code"], name=h["name"], close=h["close"], stop=h["stop"], market=mk, sect=h["sect"], ret=None))
    sdone = [b for b in sbook if b.get("ret") is not None]
    def rstat(rows):
        if not rows: return None
        R = np.array([min(5, x["R"]) for x in rows if x.get("R") is not None]); r = np.array([x["ret"] for x in rows])
        return dict(n=len(r), avg=round(float(r.mean()), 2), med=round(float(np.median(r)), 2), win=round(float((r > 0).mean()), 2), avgR=round(float(R.mean()), 2) if len(R) else None)
    sup_out = dict(hits=sups[:40], n=len(sups), book=sbook[-600:],
                   rule="20일 고점 돌파 없음 · 20일선 ±5% · 스윙 저점 6봉 안 · 52주 고점 −15% 아래 · 손절(스윙 저점)까지 3~8% · 거래대금 10억↑, 시장 50일선 위일 때만",
                   past=dict(pre=dict(avgR=0.23, med=-3.17), post=dict(avgR=0.15, med=-3.73), base=dict(pre=-0.14, post=-0.26), sect=dict(pre=0.58, post=0.47), rest=dict(pre=0.37, post=0.25)),
                   note="[12/10 재검증: 철회] 날짜별로 묶어 다시 세니 같은 종목의 아무 날과 차이 없음(+0.75% vs +0.57%, 시장 필터 시 +1.65% vs +1.71%). 그의 눌림 콜 16건 중 4건만 잡음. 비교용으로만 남김 — 이 후보에 근거가 있다고 보지 말 것.",
                   score=dict(best=rstat([b for b in sdone if b.get("market") and b.get("sect")]), marketOk=rstat([b for b in sdone if b.get("market")]), marketNo=rstat([b for b in sdone if not b.get("market")])))
    # 엔벨 장부: 진입 = 엔벨 하단가(갭하락이면 시가). 다음 10봉 안에 +1ATR 먼저 = 이김, −1ATR 먼저(같은 날 둘 다 포함) = 짐, 10봉 끝 = 무승부
    envs = [h for h in envs if h.pop("last") == day]
    ebook = old.get("env", {}).get("book", [])
    for b in ebook:
        if b.get("res") is not None: continue
        d = frames.get(b["code"])
        if d is None:
            try: d = frame(b["code"], 40)
            except Exception: continue
        aft = d[d.index > pd.Timestamp(b["date"])]; e, a = b["entry"], b["atr"]; res = None
        for k in range(min(len(aft), 10)):
            if aft.Low.iat[k] <= e * (1 - a): res = (-1, str(aft.index[k].date())); break
            if aft.High.iat[k] >= e * (1 + a): res = (1, str(aft.index[k].date())); break
        else:
            if len(aft) >= 10: res = (0, str(aft.index[9].date()))
        if res: b.update(res=res[0], resDate=res[1])
    if not any(b["date"] == day for b in ebook):
        for h in envs:
            ebook.append(dict(date=day, code=h["code"], name=h["name"], entry=h["entry"], atr=h["atr"], market=mk, res=None))
    edone = [b for b in ebook if b.get("res") is not None]
    env_out = dict(hits=envs[:40], n=len(envs), book=ebook[-600:],
                   rule="20>60>120>240일선 정배열 · 오늘 저가가 처음 20일선 −9%(엔벨로프 20/9 하단)에 닿음 · 거래대금 10억↑",
                   past=dict(all=dict(win=0.57, lose=0.39), noTrend=dict(win=0.53, lose=0.45), pre=0.22, post=0.15),
                   note="노라무 공개 글(6/29 '기법') 그대로. [12/10 재검증] 미래 정보 제거 + 그의 운용(손절 5%·20일선 반익절·나머지 본절·20일)으로 다시 셈: 날짜별 +0.14R ±0.12, 별도 검산 +0.15R로 일치. 단 2026-02 이후 −0.04R로 효과 없음. 최근엔 근거 약함 — 관찰용.",
                   score=dict(n=len(edone), win=round(float(np.mean([b["res"] == 1 for b in edone])), 2) if edone else None,
                              lose=round(float(np.mean([b["res"] == -1 for b in edone])), 2) if edone else None))
    if not any(b["date"] == day for b in book):
        for h in hits:
            book.append(dict(date=day, code=h["code"], name=h["name"], close=h["close"], market=mk, sect=h.get("sect"), nextOpen=None, ret=None))
    done = [b for b in book if b.get("ret") is not None]
    def stat(rows):
        if not rows: return None
        r = np.array([x["ret"] for x in rows])
        return dict(n=len(r), avg=round(float(r.mean()), 2), med=round(float(np.median(r)), 2), win=round(float((r > 0).mean()), 2), net=round(float(r.mean() - COST), 2))
    out = dict(updated=now.strftime("%Y-%m-%d %H:%M"), day=day, marketOk=mk, index=idx, hits=hits,
               rule="그날 +3%↑ · 위쪽 60%↑ 마감 · 거래량 1.5배↑ · 20일선 +8%↑ · 52주 고점 −10% 안 · 20일 +10%↑ · 거래대금 10억↑, 시장(코스피·코스닥) 50일선 위일 때만",
               past=dict(pre=dict(n=1696, avg=0.69, med=0.13, win=0.52), post=dict(n=2289, avg=1.21, med=0.18, win=0.53), his=dict(n=18, avg=1.13), base=0.16,
                         sect=dict(pre=dict(n=659, avg=0.88, med=0.22), rest=dict(n=702, avg=0.56, med=0.0))),
               note="종가에 사서 다음날 시가에 정리(그의 방식). [12/10 재검증·별도 검산 일치] 날짜별·비용 뺀 값, 시장 필터 포함 +0.44% ±0.20. 그런데 규칙을 뽑은 기간(2025-11~) +0.81%, 그 이전 +0.15% ±0.22로 단순 '강한 마감+시장 필터'(+0.23%)보다 못함 → 규칙 고유의 우위는 확인 안 됨. 남는 건 강한 마감+시장 필터 효과. 연구용 — 매수 권유 아님.",
               score=dict(all=stat(done), marketOk=stat([b for b in done if b.get("market")]), marketNo=stat([b for b in done if not b.get("market")]),
                         best=stat([b for b in done if b.get("market") and b.get("sect")])),
               book=book[-400:], sup=sup_out, env=env_out)
    os.makedirs(DATA, exist_ok=True)
    json.dump(out, open(BOOK, "w", encoding="utf-8"), ensure_ascii=False)
    print(day, "시장", mk, "후보", [(h["name"], h["dayRet"]) for h in hits][:20], "채점", out["score"]["all"])
    print("엔벨 후보", len(envs), [(h["name"], h["entry"]) for h in envs][:15])
    print("눌림 후보", len(sups), [(h["name"], h["stopW"], h["sect"]) for h in sups][:15])

if __name__ == "__main__":
    main()
