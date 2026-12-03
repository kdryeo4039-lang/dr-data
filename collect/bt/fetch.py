"""백테스트용 과거 데이터 받기 (Gate.io): 1d·4h 600일, 1h 약 410일, 15m 약 100일"""
import json, sys, time, os, urllib.request
G = 'https://api.gateio.ws/api/v4/futures/usdt/'
P = {'15m': 900, '1h': 3600, '4h': 14400, '1d': 86400}
BACK = {'15m': 102, '1h': 410, '4h': 600, '1d': 900}
def get(u):
    for i in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'dr-bt'}), timeout=20) as r: return json.load(r)
        except Exception as e:
            print('retry', u[-80:], e); time.sleep(2 + i * 2)
    return []
def series(c, iv):
    now = int(time.time()); p = P[iv]; start = now - BACK[iv] * 86400; out = {}
    t = start
    while t < now:
        to = min(now, t + p * 999)
        j = get(f"{G}candlesticks?contract={c}&interval={iv}&from={t}&to={to}")
        if isinstance(j, dict): print(c, iv, j); t = to + p; continue
        for k in j: out[int(k['t'])] = [int(k['t']), float(k['o']), float(k['h']), float(k['l']), float(k['c']), float(k.get('v', 0))]
        t = to + p; time.sleep(0.15)
    return [out[k] for k in sorted(out)]
if __name__ == '__main__':
    os.makedirs('bt_data', exist_ok=True)
    for c in sys.argv[1:]:
        info = get(f"{G}contracts/{c}")
        d = {'info': {k: info.get(k) for k in ('name', 'quanto_multiplier', 'order_price_round', 'leverage_max', 'contract_type', 'funding_interval', 'maintenance_rate')}, 'iv': {}}
        for iv in P: d['iv'][iv] = series(c, iv); print(c, iv, len(d['iv'][iv]), time.strftime('%Y-%m-%d', time.gmtime(d['iv'][iv][0][0])) if d['iv'][iv] else '-')
        json.dump(d, open(f'bt_data/{c}.json', 'w'))
