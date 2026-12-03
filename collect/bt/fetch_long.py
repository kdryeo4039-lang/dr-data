"""긴 기간 백테스트용 1시간봉 (약 4년). Gate는 1시간봉이 약 410일뿐이라 다른 거래소에서 받음.
순서: OKX 무기한(BTC-USDT-SWAP) → 안 되면 Coinbase 현물(BTC-USD). 4시간봉·날봉은 1시간봉을 UTC 기준으로 묶어 만듦.
계약 정보(계약 단위 등)는 Gate에서 받음 — 주문 크기 계산이 Gate 기준이라서.
사용: python fetch_long.py 일수 BTC_USDT ETH_USDT"""
import json, sys, time, os, urllib.request, datetime as dt
DAYS = int(sys.argv[1]); CS = sys.argv[2:]
UA = {'User-Agent': 'Mozilla/5.0 dr-bt'}

def get(u, tries=5):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=25) as r: return json.load(r)
        except Exception as e:
            print('retry', u[:90], str(e)[:120], flush=True); time.sleep(1.5 + i * 2)
    return None

def okx(c, start):
    inst = c.replace('_USDT', '-USDT-SWAP'); out = {}; after = int(time.time() * 1000)
    while True:
        j = get(f'https://www.okx.com/api/v5/market/history-candles?instId={inst}&bar=1H&limit=100&after={after}')
        if not j or j.get('code') != '0': print('OKX 실패', c, (j or {}).get('msg') if j else None); return None
        rows = j['data']
        if not rows: break
        for r in rows:
            t = int(r[0]) // 1000; out[t] = [t, float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])]
        after = int(rows[-1][0])
        if after // 1000 <= start: break
        time.sleep(0.12)
    return [out[k] for k in sorted(out) if k >= start]

def coinbase(c, start):
    prod = c.replace('_USDT', '-USD'); out = {}; t = start; now = int(time.time())
    while t < now:
        e = min(now, t + 3600 * 300)
        iso = lambda x: dt.datetime.fromtimestamp(x, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        j = get(f'https://api.exchange.coinbase.com/products/{prod}/candles?granularity=3600&start={iso(t)}&end={iso(e)}')
        if j is None or isinstance(j, dict): print('Coinbase 실패', c, j); return None
        for r in j: out[int(r[0])] = [int(r[0]), float(r[3]), float(r[2]), float(r[1]), float(r[4]), float(r[5])]
        t = e; time.sleep(0.35)
    return [out[k] for k in sorted(out)]

def agg(H, p):
    G = {}
    for b in H:
        k = b[0] // p * p
        if k not in G: G[k] = [k, b[1], b[2], b[3], b[4], b[5]]
        else: g = G[k]; g[2] = max(g[2], b[2]); g[3] = min(g[3], b[3]); g[4] = b[4]; g[5] += b[5]
    return [G[k] for k in sorted(G)]

os.makedirs('bt_data', exist_ok=True)
start = (int(time.time()) - DAYS * 86400) // 3600 * 3600
for c in CS:
    H, src = okx(c, start), 'OKX 무기한'
    if not H or len(H) < DAYS * 20: H, src = coinbase(c, start), 'Coinbase 현물'
    if not H: print('데이터 없음', c); continue
    info = get(f'https://api.gateio.ws/api/v4/futures/usdt/contracts/{c}') or {}
    d = {'src': src, 'info': {k: info.get(k) for k in ('name', 'quanto_multiplier', 'order_price_round', 'leverage_max', 'contract_type', 'funding_interval', 'maintenance_rate')},
         'iv': {'1h': H, '4h': agg(H, 14400), '1d': agg(H, 86400)}}
    gaps = sum(1 for a, b in zip(H, H[1:]) if b[0] - a[0] > 3600)
    print(c, src, len(H), '봉', time.strftime('%Y-%m-%d', time.gmtime(H[0][0])), '~', time.strftime('%Y-%m-%d', time.gmtime(H[-1][0])), '· 빈 구간', gaps, flush=True)
    json.dump(d, open(f'bt_data/{c}.json', 'w'))
