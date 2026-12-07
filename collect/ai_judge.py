"""AI 판단 (노라무식) — 매일 한국장 마감 뒤.
노라무 그림·글에서 배운 두 모델로 종목마다 스스로 판단하고, 지난 판단을 스스로 채점한다.
 1) 선 고르기: 그 시점 보이는 차트(최근 120봉)의 후보 가격대(꼭짓점·몸통 끝) 중 그가 선을 그을 만한 곳
    → 현재가 아래 1순위 = 지지(깨지면 안 되는 선), 위 1순위 = 저항(목표)
 2) 진입 시점: 그가 '매수' 글을 쓴 날과 닮은 정도 (같은 종목 지난 1년 안 순위)
 계획: 손익비(저항까지 ÷ 지지 아래 손절까지) 1.5 이상이면 '진입 후보'. '그를 닮음'(순위 0.8 이상)은 따로 표시·채점.
 과거 시험(2024-01~2025-10, 53종목, 4,195판단): 모든 판단 +0.06R, 손익비≥1.5 +0.18R, 그를 닮음(순위≥0.8) −0.04R
  → 그의 진입 시점(강할 때 사기)을 그대로 따라 하면 대조군보다 못함. 그래서 후보는 손익비로만 고름.
 채점: 다음 날부터 손절(지지 − 0.3ATR) 먼저 닿으면 −1R, 목표 닿으면 +손익비 R, 20거래일 지나면 종가로 정산.
 대조군: 같은 날 모든 종목에 같은 방식(지지 손절·저항 목표)으로 들어갔다면 — 점수가 쓸모 있는지 비교.
결과: data/ai_judge.json (오늘 판단), data/ai_book.json (판단 장부·채점)."""
import json, os, sys, time, datetime as dt
import numpy as np, pandas as pd

H = os.path.dirname(os.path.abspath(__file__))
MODEL = json.load(open(os.path.join(H, 'ai_model.json')))
OUT = os.path.join(H, '..', 'data')

# ---------- 공통: 선 후보와 특징 (연구 시험과 같은 정의) ----------
def roundness(p):
    for k, s in ((4, 1.0), (3, 0.7), (2, 0.4)):
        mag = 10 ** (int(np.log10(p)) - k + 1) if p > 0 else 1
        if abs(p / mag - round(p / mag)) < 1e-9: return s
    return 0.0

LINE_F = ['strength', 'age', 'dist', 'adist', 'touch', 'btouch', 'ext', 'pos', 'above', 'rnd', 'atrd', 'cross', 't1', 'b1', 'recent',
          'src_bbot', 'src_body', 'src_btop', 'src_hi', 'src_lo']

def line_cands(d):
    Hh, Lw, O, C = d.High.values, d.Low.values, d.Open.values, d.Close.values
    n = len(d); last = C[-1]; rng = Hh.max() - Lw.min(); atr = np.mean(Hh - Lw); bodies = np.r_[O, C]
    out = []
    for i in range(n):
        for side, arr in (('hi', Hh), ('lo', Lw)):
            k = 0
            for w in (2, 3, 5, 8, 13, 21, 34, 55):
                a = max(0, i - w); b = min(n, i + w + 1)
                if (side == 'hi' and arr[i] >= arr[a:b].max()) or (side == 'lo' and arr[i] <= arr[a:b].min()): k = w
                else: break
            if k >= 2: out.append(dict(p=arr[i], i=i, src=side, strength=k))
    hist, edges = np.histogram(bodies, bins=40)
    for j in np.argsort(hist)[-6:]: out.append(dict(p=(edges[j] + edges[j + 1]) / 2, i=n - 1, src='body', strength=0))
    for i in range(n):
        out.append(dict(p=max(O[i], C[i]), i=i, src='btop', strength=0)); out.append(dict(p=min(O[i], C[i]), i=i, src='bbot', strength=0))
    F = []
    for c in out:
        p = c['p']
        if p <= 0: continue
        near = np.abs(np.r_[Hh, Lw] / p - 1) < 0.004; nearb = np.abs(bodies / p - 1) < 0.004
        f = dict(p=p, src=c['src'], strength=np.log1p(c['strength']), age=(n - 1 - c['i']) / n, dist=(p / last - 1), adist=abs(p / last - 1),
                 touch=near.sum(), btouch=nearb.sum(), ext=float(p >= Hh.max() * 0.999 or p <= Lw.min() * 1.001),
                 pos=(p - Lw.min()) / rng if rng > 0 else .5, above=float(p > last), rnd=roundness(p),
                 atrd=abs(p - last) / atr, cross=np.mean((Lw <= p) & (Hh >= p)), t1=(np.abs(np.r_[Hh, Lw] / p - 1) < 0.01).sum() / n,
                 b1=(np.abs(bodies / p - 1) < 0.01).sum() / n, recent=(np.abs(np.r_[Hh[-20:], Lw[-20:]] / p - 1) < 0.01).sum())
        for s in ('bbot', 'body', 'btop', 'hi', 'lo'): f['src_' + s] = float(c['src'] == s)
        F.append(f)
    F.sort(key=lambda f: (-f['strength'], -f['btouch'] - f['touch'])); keep = []
    for f in F:
        if all(abs(f['p'] / k['p'] - 1) > 0.003 for k in keep): keep.append(f)
    return keep

ENTRY_F = ['pos20', 'r5', 'vr', 'ma20', 'dd60', 'vday', 'sup_atr', 'res_atr', 'atrp', 'r1']

def entry_feats(d):
    C, Hh, L, V = d.Close, d.High, d.Low, d.Volume
    i = len(d) - 1
    if i < 65: return None
    hi20, lo20 = Hh.iloc[-20:].max(), L.iloc[-20:].min()
    f = dict(pos20=(C.iat[i] - lo20) / (hi20 - lo20) if hi20 > lo20 else .5, r5=(C.iat[i] / C.iat[i - 5] - 1) * 100,
             vr=V.iat[i] / V.iloc[-21:-1].mean() if V.iloc[-21:-1].mean() > 0 else np.nan,
             ma20=(C.iat[i] / C.rolling(20).mean().iat[i] - 1) * 100, dd60=(C.iat[i] / Hh.iloc[-60:].max() - 1) * 100,
             vday=20 - 1 - int(np.argmax(V.iloc[-20:].values)))
    Hv, Lv, Cv = Hh.values, L.values, C.values; n = len(d); last = Cv[-1]; atr = np.mean(Hv[-20:] - Lv[-20:])
    piv = [Lv[j] for j in range(max(5, n - 120), n - 5) if Lv[j] <= Lv[j - 5:j + 6].min() and Lv[j] < last]
    f['sup_atr'] = (last - max(piv)) / atr if piv else 10
    rs = [Hv[j] for j in range(max(5, n - 120), n - 5) if Hv[j] >= Hv[j - 5:j + 6].max() and Hv[j] > last]
    f['res_atr'] = (min(rs) - last) / atr if rs else 10
    f['atrp'] = atr / last * 100; f['r1'] = (Cv[-1] / Cv[-2] - 1) * 100
    return f

def logit(m, f, names):
    x = (np.array([f[k] for k in names], float) - np.array(m['mean'])) / np.array(m['std'])
    return float(1 / (1 + np.exp(-(x @ np.array(m['coef']) + m['b']))))

# ---------- 하루 판단 ----------
def judge(d):
    w = d.iloc[-120:]
    if len(w) < 60: return None
    last = float(w.Close.iat[-1]); atr = float(np.mean(w.High.values[-20:] - w.Low.values[-20:]))
    C = line_cands(w)
    for c in C: c['s'] = logit(MODEL['line'], c, LINE_F)
    below = sorted([c for c in C if c['p'] < last * 0.995], key=lambda c: -c['s'])
    above = sorted([c for c in C if c['p'] > last * 1.005], key=lambda c: -c['s'])
    if not below or not above: return None
    sup, res = below[0]['p'], above[0]['p']
    f = entry_feats(d)
    if not f or any(pd.isna(v) for v in f.values()): return None
    es = logit(MODEL['entry'], f, ENTRY_F)
    # 같은 종목 지난 1년 안 순위 (5일 간격)
    hist = []
    for j in range(max(70, len(d) - 250), len(d) - 1, 5):
        g = entry_feats(d.iloc[:j + 1])
        if g and not any(pd.isna(v) for v in g.values()): hist.append(logit(MODEL['entry'], g, ENTRY_F))
    rank = float(np.mean(np.array(hist) < es)) if hist else .5
    stop = sup - 0.3 * atr
    rr = (res - last) / (last - stop) if last > stop else 0
    return dict(close=round(last, 4), sup=round(float(sup), 4), res=round(float(res), 4), stop=round(float(stop), 4),
                rr=round(float(rr), 2), entry=round(es, 3), rank=round(rank, 2),
                lines=[round(float(c['p']), 4) for c in sorted(C, key=lambda c: -c['s'])[:5]],
                pick=bool(rr >= 1.5), like=bool(rank >= 0.8))

def settle(plan, d):
    """계획 다음 날부터 손절·목표 확인 (같은 날 둘 다 닿으면 손절 먼저 = 보수적)."""
    after = d[d.index > pd.Timestamp(plan['date'])]
    risk = plan['close'] - plan['stop']
    if risk <= 0: return dict(R=0.0, how='무효', days=0)
    for k, (ix, r) in enumerate(after.iterrows(), 1):
        if r.Low <= plan['stop']: return dict(R=-1.0, how='손절', days=k)
        if r.High >= plan['res']: return dict(R=round((plan['res'] - plan['close']) / risk, 2), how='목표', days=k)
        if k >= 20: return dict(R=round((r.Close - plan['close']) / risk, 2), how='20일', days=k)
    return None

def main():
    import yfinance as yf
    tk = json.load(open(os.path.join(H, 'research', 'm_tickers.json')))
    tk = [t for t in tk if t.endswith(('.KS', '.KQ'))] + ['^KS11', '^KQ11', 'NQ=F']
    names = {}
    try: names = json.load(open(os.path.join(H, 'research', 'm_names.json')))
    except Exception: pass
    today = []; data = {}
    for t in tk:
        try:
            d = yf.download(t, period='2y', interval='1d', progress=False, auto_adjust=False, threads=False)
            if hasattr(d.columns, 'levels'): d.columns = d.columns.get_level_values(0)
            d = d[['Open', 'High', 'Low', 'Close', 'Volume']].dropna(); d = d[d.High > 0]
            if len(d) < 130: continue
            data[t] = d
            j = judge(d)
            if j: today.append(dict(tk=t, name=names.get(t, ''), date=str(d.index[-1].date()), **j))
        except Exception as e:
            print('skip', t, str(e)[:60])
        time.sleep(0.2)
    # 장부: 새 판단 추가(같은 종목·같은 날은 한 번), 지난 판단 채점
    bp = os.path.join(OUT, 'ai_book.json')
    try: book = json.load(open(bp))
    except Exception: book = dict(plans=[])
    have = {(p['tk'], p['date']) for p in book['plans']}
    for j in today:
        if (j['tk'], j['date']) in have or j['rr'] <= 0: continue
        book['plans'].append(dict(tk=j['tk'], name=j['name'], date=j['date'], close=j['close'], stop=j['stop'], res=j['res'], rr=j['rr'],
                                  rank=j['rank'], pick=j['pick'], like=j['like']))
    for p in book['plans']:
        if 'R' in p or p['tk'] not in data: continue
        s = settle(p, data[p['tk']])
        if s: p.update(s)
    book['plans'] = [p for p in book['plans'] if p['date'] >= str(dt.date.today() - dt.timedelta(days=400))]
    def summ(ps):
        ps = [p for p in ps if 'R' in p and p.get('how') != '무효']
        if not ps: return dict(n=0)
        R = np.array([p['R'] for p in ps])
        return dict(n=len(ps), win=round(float(np.mean(R > 0)), 3), avgR=round(float(R.mean()), 3), sumR=round(float(R.sum()), 1))
    book['score'] = dict(pick=summ([p for p in book['plans'] if p['pick']]), like=summ([p for p in book['plans'] if p.get('like')]), all=summ(book['plans']),
                         open=sum(1 for p in book['plans'] if 'R' not in p and p['pick']))
    book['updated'] = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime('%Y-%m-%d %H:%M')
    os.makedirs(OUT, exist_ok=True)
    json.dump(book, open(bp, 'w'), ensure_ascii=False)
    today.sort(key=lambda j: (-j['pick'], -j['rr']))
    json.dump(dict(updated=book['updated'], model=MODEL.get('info', {}), past=MODEL.get('past', {}), verdict=MODEL.get('verdict', ''), rows=today, score=book['score']),
              open(os.path.join(OUT, 'ai_judge.json'), 'w'), ensure_ascii=False)
    print('판단', len(today), '진입 후보', sum(j['pick'] for j in today), '장부', len(book['plans']), book['score'])

if __name__ == '__main__':
    main()
