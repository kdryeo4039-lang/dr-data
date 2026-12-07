"""큰 뷰 경고 (2026-12-07 시험 통과분만, 노라무·버터망고 말에서 나온 것).
 1) 코스피 거래대금 마름: 20일 평균 / 120일 평균 < 0.75  — 1997~ 30년: 켜진 날 60일 뒤 평균 −2.1% (평소 +2.8%), 하락 54% (평소 41%), 독립 구간 22개
 2) 반도체 → 은행 자금 이동: KODEX 반도체 상대강도(÷KODEX200)가 60일 안 250일 상위 10%였다가 20일 고점 대비 −8% 꺾임 + 은행 20일 상대강도 플러스
    — 60일 뒤 −2.1%, 하락 66% (14구간). 둘 다 약함 → '경고'일 뿐, 매매 신호 아님.
 참고(시험에서 반대로 나온 것, 표시만): 거래대금 과열(>1.6)·개인 레버리지 쏠림은 과거엔 상승 지속 쪽."""
import pandas as pd, yfinance as yf
from common import save
def dl(t, period="3y"):
    d = yf.download(t, period=period, interval="1d", auto_adjust=False, progress=False)
    if isinstance(d.columns, pd.MultiIndex): d.columns = d.columns.get_level_values(0)
    return d.dropna(subset=["Close"])
out = {}
ks = dl("^KS11"); ks = ks[ks.Volume > 0]
v = ks.Close * ks.Volume; r = (v.rolling(20).mean() / v.rolling(120).mean())
out["dry"] = {"on": bool(r.iat[-1] < 0.75), "ratio": round(float(r.iat[-1]), 2), "date": str(ks.index[-1].date()),
              "hist": "1997~ 켜진 날 60일 뒤 평균 −2.1% (평소 +2.8%), 하락 54% (평소 41%)",
              "hot": bool(r.iat[-1] > 1.6)}
semi, bank, k200 = dl("091160.KS").Close, dl("091170.KS").Close, dl("069500.KS").Close
rs = (semi / k200).dropna(); rb = (bank / k200).dropna()
hiq = rs.rolling(60).max() >= rs.rolling(250).quantile(0.9)
drop = rs / rs.rolling(20).max() - 1
bk = (rb / rb.shift(20) - 1).reindex(rs.index)
on = bool(hiq.iat[-1] and drop.iat[-1] < -0.08 and bk.iat[-1] > 0)
out["rot"] = {"on": on, "semiDrop": round(float(drop.iat[-1]) * 100, 1), "bank20": round(float(bk.iat[-1]) * 100, 1), "date": str(rs.index[-1].date()),
              "hist": "켜진 날 60일 뒤 평균 −2.1%, 하락 66% (14구간)"}
out["note"] = "둘 다 약한 경고(독립 구간 적음). 매매 신호가 아니라 큰 뷰를 '하락 경계'로 볼지 참고. 시험: 노라무_판단재현시험_04."
save("warn.json", out); print(out)
