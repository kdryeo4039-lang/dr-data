"""글 시점 T에 기계가 뽑을 수 있는 후보선들 (T 전에 마감된 봉만 사용)."""
import json, bisect, math
D = json.load(open(__import__('os').environ.get('DATA', '/tmp/btr/bt_data/BTC_USDT.json')))['iv']
SEC = {'1h': 3600, '4h': 14400, '1d': 86400}
B = {iv: [dict(t=x[0], o=x[1], h=x[2], l=x[3], c=x[4], v=x[5]) for x in D[iv]] for iv in SEC}
TT = {iv: [b['t'] for b in B[iv]] for iv in SEC}
def closed(iv, T, n=None):
    i = bisect.bisect_right(TT[iv], T - SEC[iv])   # t + 길이 <= T 인 봉까지
    return B[iv][max(0, i - n) if n else 0:i]
def pivots(bars, k):
    out = []
    for i in range(k, len(bars) - k):
        w = bars[i-k:i+k+1]
        if bars[i]['h'] >= max(b['h'] for b in w): out.append(('H', bars[i]['h'], i))
        if bars[i]['l'] <= min(b['l'] for b in w): out.append(('L', bars[i]['l'], i))
    return out
def zigzag(bars, p):
    if not bars: return []
    pts = [('?', bars[0]['c'], 0)]; d = 0; ext = bars[0]['c']; ei = 0
    for i, b in enumerate(bars):
        if d >= 0 and b['h'] > ext: ext, ei = b['h'], i
        if d <= 0 and b['l'] < ext: ext, ei = b['l'], i
        if d >= 0 and b['l'] <= ext * (1 - p) and (d == 1 or b['l'] < pts[-1][1] * (1 - p) or True):
            if d == 1 or ext > pts[-1][1]:
                pts.append(('H', ext, ei)); d = -1; ext, ei = b['l'], i; continue
        if d <= 0 and b['h'] >= ext * (1 + p):
            if d == -1 or ext < pts[-1][1]:
                pts.append(('L', ext, ei)); d = 1; ext, ei = b['h'], i; continue
    pts.append(('H' if d > 0 else 'L', ext, ei))
    return pts[1:]
FIB = (0.382, 0.5, 0.618, 0.705, 0.786, 0.886)
def fibs(bars, p, legs=3):
    z = zigzag(bars, p); out = []
    for a, b in zip(z[-legs-1:-1], z[-legs:]):
        hi, lo = max(a[1], b[1]), min(a[1], b[1])
        for f in FIB:
            out.append(hi - (hi - lo) * f if b[0] == 'H' else lo + (hi - lo) * f)
    return out
def vp(bars, step=0.0025, top=8):
    if not bars: return []
    ref = bars[-1]['c']; H = {}
    for b in bars:
        lo, hi = math.floor(math.log(b['l'] / ref) / step), math.floor(math.log(b['h'] / ref) / step)
        n = hi - lo + 1
        for k in range(lo, hi + 1): H[k] = H.get(k, 0) + b['v'] / n
    ks = sorted(H); peaks = [k for k in ks if H[k] >= H.get(k-1, 0) and H[k] >= H.get(k+1, 0)]
    peaks.sort(key=lambda k: -H[k])
    return [ref * math.exp((k + .5) * step) for k in peaks[:top]]
def obs(bars, n=5):
    out = []
    for i in range(len(bars) - n):
        b = bars[i]; nxt = bars[i+1:i+1+n]
        if b['c'] < b['o'] and all(x['c'] > x['o'] for x in nxt): out.append(('+', b['l'], b['h'], i))
        if b['c'] > b['o'] and all(x['c'] < x['o'] for x in nxt): out.append(('-', b['l'], b['h'], i))
    live = []
    for s, lo, hi, i in out:                       # 종가로 뚫리면 무효
        later = bars[i+1+n:]
        if s == '+' and any(x['c'] < lo for x in later): continue
        if s == '-' and any(x['c'] > hi for x in later): continue
        live.append((lo + hi) / 2)
    return live
def safe(bars, maxLen=40, accel=2.5):
    C = [b['c'] for b in bars]; dyn = None
    dl = [abs(c - (C[i-1] if i else 0)) for i, c in enumerate(C)]
    for i, c in enumerate(C):
        if i < 199: dyn = c if dyn is None else dyn; continue
        mx = max(abs(x) for x in C[i-199:i+1]); ln = 5 + (c + mx) / (2 * mx) * (maxLen - 5)
        md = max(dl[i-199:i+1]) or 1; al = min(1, 2 / (ln + 1) * (1 + dl[i] / md * accel)); dyn = al * c + (1 - al) * dyn
    return dyn
def candidates(T):
    h1, h4, d1 = closed('1h', T, 24 * 30), closed('4h', T, 6 * 120), closed('1d', T, 400)
    px = h1[-1]['c']
    C = {
        '1H 고저점': [p for _, p, _ in pivots(h1, 3)],
        '4H 고저점': [p for _, p, _ in pivots(h4, 2)],
        '날봉 고저점': [p for _, p, _ in pivots(d1, 2)],
        '4H 피보': fibs(h4, 0.05), '날봉 피보': fibs(d1, 0.10),
        '1H 매물대(30일)': vp(h1), '4H 매물대(120일)': vp(h4),
        '1H OB': obs(h1), '4H OB': obs(h4),
        '녹색선': [safe(closed('1h', T, 400)), safe(closed('4h', T, 600)), safe(closed('1d', T, 900))],
        '천 단위': [k * 1000 for k in range(int(px * .7 / 1000), int(px * 1.3 / 1000) + 1)],
        '전일·전주 고저': [d1[-1]['h'], d1[-1]['l'], max(b['h'] for b in d1[-7:]), min(b['l'] for b in d1[-7:])],
    }
    return px, C
