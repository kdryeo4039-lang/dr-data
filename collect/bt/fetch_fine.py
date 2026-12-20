"""사진 시간 맞추기용 잔봉(1m·5m) 받기.
Gate 무기한 → 안 되거나 기간이 모자라면 OKX 무기한(BTC-USDT-SWAP)으로 채움.
사용: python fetch_fine.py 시작YYYY-MM-DD BTC_USDT
저장: data/fine/{계약}_{봉}.json  = {"src":..., "bars":[[t,o,h,l,c,v],...]}
12/20 (동령 승인, 2번): 이어 붙이기 — 파일이 있으면 마지막 봉 2시간 전부터만 받아 합침(옛 봉은 안 지움).
시작일은 파일이 없을 때(처음 받을 때)만 씀. 새로 받은 게 0개거나, 합친 결과가 원래보다 짧거나, 출처가 바뀌면 저장하지 않고 실패로 끝냄."""
import json, sys, time, os, urllib.request, urllib.error, datetime as dt
UA = {'User-Agent': 'Mozilla/5.0 dr-fine'}
FIRST = int(dt.datetime.strptime(sys.argv[1], '%Y-%m-%d').replace(tzinfo=dt.timezone.utc).timestamp())
START = FIRST   # 아래에서 파일마다 이어 받을 시각으로 바꿈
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
    bad = 0
    for c in CS:
        for iv in SEC:
            path = f'data/fine/{c}_{iv}.json'
            have = json.load(open(path)) if os.path.exists(path) else None
            hb = (have or {}).get('bars') or []
            if hb:   # 이어 받기: 마지막 봉 2시간 전부터, 같은 출처로
                START = hb[-1][0] - 7200; src = have.get('src', 'okx')
                B = okx(c, iv) if src == 'okx' else gate(c, iv)
                print(c, iv, '이어 받기', src, len(B), '봉 ·', time.strftime('%Y-%m-%d %H:%M', time.gmtime(START)), '부터', flush=True)
                if not B:
                    print('⚠ 새로 받은 봉 0개 — 파일 그대로 두고 실패', c, iv); bad += 1; continue
                M = {b[0]: b for b in hb}
                for b in B: M[b[0]] = b
                out = [M[k] for k in sorted(M)]
                if len(out) < len(hb) or out[0][0] != hb[0][0]:
                    print('⚠ 합친 결과가 원래보다 짧음 — 저장 안 함', c, iv, len(hb), '→', len(out)); bad += 1; continue
                gap = max((out[i][0] - out[i - 1][0] for i in range(1, len(out))), default=0)
                print(c, iv, '합침', len(hb), '→', len(out), '봉 ·', time.strftime('%Y-%m-%d', time.gmtime(out[0][0])), '~', time.strftime('%Y-%m-%d %H:%M', time.gmtime(out[-1][0])), '· 가장 긴 빈 곳', gap // SEC[iv], '봉', flush=True)
                json.dump({'src': src, 'contract': c, 'iv': iv, 'bars': out}, open(path, 'w'), separators=(',', ':'))
                continue
            START = FIRST   # 처음 받기 (파일 없음)
            B = gate(c, iv); src = 'gate'
            first = B[0][0] if B else None
            print(c, iv, 'gate', len(B), first and time.strftime('%Y-%m-%d', time.gmtime(first)), flush=True)
            if not B or first > START + 2 * 86400:
                O = okx(c, iv)
                print(c, iv, 'okx', len(O), O and time.strftime('%Y-%m-%d', time.gmtime(O[0][0])), flush=True)
                if O and (not B or O[0][0] < first): B, src = O, 'okx'
            if not B:
                print('⚠ 받은 봉 0개 — 저장 안 함', c, iv); bad += 1; continue
            json.dump({'src': src, 'contract': c, 'iv': iv, 'bars': B}, open(path, 'w'), separators=(',', ':'))
    sys.exit(1 if bad else 0)
