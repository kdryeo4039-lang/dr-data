"""주도주 꼭지 경고판 (노라무 6월 꼭지 연구, 2026-12-07).
주도주 = 그 시장 최근 60일 거래대금 상위 5종목. 종목마다 4가지:
 ① 고점 5% 안 ② 3파 끝(주봉 오름 다리 ≥2, 마지막 다리 가파름 ≥1.5배) ③ 돈 쏠림(그 종목 거래대금 몫이 20일 새 1.5배 또는 1년 최고)
 ④ 지침(쌍봉@볼린저 상단 뒤 이탈, 또는 다리 안 작은 다리 ≥3)
과거 시험: 주도주가 ①+③이면 60일 안 −20% 넘게 빠질 확률 국장 52%(평소 29%)·미장 29%(평소 12%).
 단 20일 뒤는 평균 +9%·+4% (먼저 더 쏨). 그의 실행(분할 숏)을 기계로 따라 하면 중앙값 −0.6R → 숏 신호 아님, '추가 매수 금지·비중 줄이기' 경고로 씀.
결과: data/leader_warn.json"""
import json, os, time, datetime as dt
import numpy as np, pandas as pd
from common import DATA, KST
from regime import naver_daily, naver_top
from chart_shape import legs, sublegs, dtop_bb

US = ["NVDA","MSFT","AAPL","AMZN","GOOGL","META","AVGO","TSLA","MU","AMD","SNDK","WDC","STX","PLTR","ORCL","NFLX","LLY","JPM","V","MA",
      "COST","WMT","XOM","UNH","INTC","QCOM","TXN","AMAT","LRCX","KLAC","ADBE","CRM","NOW","IBM","CSCO","SMCI","DELL","ANET","COIN","MSTR",
      "BA","GE","CAT","GS","MS","BAC","HOOD","APP","VRT","CEG","VST","RKLB","IONQ","UBER","SHOP","PANW","CRWD","ARM","TSM","ASML"]

def judge(frames, names):
    """frames: {코드: DataFrame(Open,High,Low,Close,Volume)}"""
    V = pd.DataFrame({c: d.Close * d.Volume for c, d in frames.items()}).fillna(0)
    V = V[V.index >= V.index.max() - pd.Timedelta(days=500)]
    tot = V.sum(axis=1); S = V.div(tot, axis=0).rolling(20).mean()
    top = V.iloc[-60:].sum().sort_values(ascending=False).index[:5]
    rows = []
    for c in top:
        d = frames[c][["Open", "High", "Low", "Close"]].dropna()
        if len(d) < 300: continue
        last = float(d.Close.iat[-1]); hi = float(d.High.iloc[-250:].max())
        near = last >= hi * 0.95
        g = legs(d) or {}
        c2 = bool(g.get("leg", 0) >= 2 and g.get("steep", 0) >= 1.5)
        s = S[c].dropna()
        c3 = bool(len(s) > 25 and (s.iat[-1] >= 1.5 * s.iat[-21] or s.iat[-1] >= s.iloc[-250:].max() * 0.999))
        c4 = bool(any(dtop_bb(d.iloc[:len(d) - k]) for k in range(0, 10, 2)) or (g.get("near_high") and sublegs(d) >= 3))
        lvl = "경고" if near and c3 and (c2 or c4) else "주의" if near and (c3 or (c2 and c4)) else "보통"
        rows.append(dict(code=c, name=names.get(c, c), close=round(last, 2), fromHigh=round((last / hi - 1) * 100, 1),
                         share=round(float(s.iat[-1]) * 100, 1) if len(s) else None,
                         share20=round(float(s.iat[-21]) * 100, 1) if len(s) > 21 else None,
                         near=bool(near), wave3=c2, money=c3, tired=c4, leg=g.get("leg"), steep=g.get("steep"), level=lvl))
    return rows

ETF = ("KODEX", "TIGER", "KBSTAR", "RISE", "ACE", "SOL", "HANARO", "ARIRANG", "PLUS", "KoAct", "TIME", "WON", "BNK", "1Q", "TRUSTON", "UNICORN", "히어로즈", "마이티", "에셋플러스", "ETN")

def kr(market):
    top = [t for t in naver_top(market, 140) if not str(t.get("name", "")).startswith(ETF) and "ETN" not in str(t.get("name", ""))][:120]   # ETF·ETN 빼고 종목만
    names = {t["code"]: t["name"] for t in top}; frames = {}
    for t in top:
        try:
            d = naver_daily(t["code"], 600).rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
            if len(d) > 300: frames[t["code"]] = d
        except Exception as e: print("skip", t["code"], e)
        time.sleep(0.15)
    return judge(frames, names)

def us():
    import yfinance as yf
    d = yf.download(US, period="2y", interval="1d", auto_adjust=True, group_by="ticker", threads=True, progress=False)
    frames = {}
    for t in US:
        try:
            x = d[t][["Open", "High", "Low", "Close", "Volume"]].dropna()
            if len(x) > 300: frames[t] = x
        except Exception: pass
    return judge(frames, {t: t for t in US})

def main():
    out = dict(updated=dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
               note="주도주 = 최근 60일 거래대금 상위 5. 경고 = 고점 근처 + 돈 쏠림 + (3파 끝 또는 지침). 과거: 60일 안 −20% 확률 약 2배, 단 먼저 더 오르는 경우 많음 → 숏이 아니라 추가 매수 금지·비중 줄이기.",
               past=dict(kr=dict(base=0.29, money=0.52, up20=9), us=dict(base=0.12, money=0.29, up20=4)))
    for k, f in (("KOSPI", lambda: kr("KOSPI")), ("KOSDAQ", lambda: kr("KOSDAQ")), ("US", us)):
        try: out[k] = f()
        except Exception as e: print(k, "실패", e); out[k] = []
    os.makedirs(DATA, exist_ok=True)
    json.dump(out, open(os.path.join(DATA, "leader_warn.json"), "w"), ensure_ascii=False)
    for k in ("KOSPI", "KOSDAQ", "US"):
        print(k, [(r["name"], r["level"]) for r in out[k]])

if __name__ == "__main__":
    main()
