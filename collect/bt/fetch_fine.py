"""사진 시간 맞추기용 잔봉(1m·5m) 받기.
Gate 무기한 → 안 되거나 기간이 모자라면 OKX 무기한(BTC-USDT-SWAP)으로 채움.
사용: python fetch_fine.py 시작YYYY-MM-DD BTC_USDT
저장: data/fine/{계약}_{봉}.json  = {"src":..., "bars":[[t,o,h,l,c,v],...]}"""
import json, sys, time, os, urllib.request, urllib.error, datetime as dt
UA = {'User-Agent': 'Mozilla/5.0 dr-fine'}
START = int(dt.datetime.strptime(sys.argv[1], '%Y-%m-%d').replace(tzinfo=dt.timezone.utc).timestamp())
CS = sys.argv[2:]
SEC = {'1m': 60, '5m': 300}
def get(u, tries=5):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=25) as r: return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 400: print('400', u[:90]); return None
            print('retry', u[:90], str(e)[:120], flush=True); time.sleep(1.5 + i * 2)
        except Exception as e:
            print('retry', u[:90], str(e)[:120], flush=True); time.sleep(1.5 + i * 2)
    return None
def gate(c, iv):
    G = 'https://api.gateio.ws/api/v4/futures/usdt/'; p = SEC[iv]; now = int(time.time()); out = {}; t = START
    while t < now:
        to = min(now, t + p * 1999)
        j = get(f"{G}candlesticks?contract={c}&interval={iv}&from={t}&to={to}")
        if not isinstance(j, list): print('Gate', c, iv, str(j)[:150]); t = to + p; continue
        for k in j: out[int(k['t'])] = [int(k['t']), float(k['o']), float(k['h']), float(k['l']), float(k['c']), float(k.get('v', 0))]
        t = to + p; time.sleep(0.12)
    return [out[k] for k in sorted(out)]
def okx(c, iv):
    inst = c.replace('_USDT', '-USDT-SWAP'); bar = {'1m': '1m', '5m': '5m'}[iv]; out = {}; after = int(time.time() * 1000)
    while True:
        j = get(f'https://www.okx.com/api/v5/market/history-candles?instId={inst}&bar={bar}&limit=100&after={after}')
        if not j or j.get('code') != '0': print('OKX 실패', c, iv, (j or {}).get('msg') if j else None); break
        rows = j['data']
        if not rows: break
        for r in rows:
            t = int(r[0]) // 1000; out[t] = [t, float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])]
        after = int(rows[-1][0])
        if after // 1000 <= START: break
        time.sleep(0.11)
    return [out[k] for k in sorted(out) if k >= START]
if __name__ == '__main__':
    os.makedirs('data/fine', exist_ok=True)
    for c in CS:
        for iv in SEC:
            B = gate(c, iv); src = 'gate'
            first = B[0][0] if B else None
            print(c, iv, 'gate', len(B), first and time.strftime('%Y-%m-%d', time.gmtime(first)), flush=True)
            if not B or first > START + 2 * 86400:
                O = okx(c, iv)
                print(c, iv, 'okx', len(O), O and time.strftime('%Y-%m-%d', time.gmtime(O[0][0])), flush=True)
                if O and (not B or O[0][0] < first): B, src = O, 'okx'
            json.dump({'src': src, 'contract': c, 'iv': iv, 'bars': B}, open(f'data/fine/{c}_{iv}.json', 'w'), separators=(',', ':'))
