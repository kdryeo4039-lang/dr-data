"""블라인드 연습용 장기 주봉 데이터 → data/replay.json

종목마다 '그룹'을 붙여서, 같은 시기 같은 그룹(서로 비슷하게 움직이는 것)은
한 번만 나오게 화면에서 거른다. 30일에 한 번만 새로 받는다.
"""
import json, os, time
from datetime import datetime, timezone
import yfinance as yf

OUT = os.path.join(os.path.dirname(__file__), '..', 'data', 'replay.json')

# 그룹: 같은 그룹 + 같은 시기는 상관이 커서 한 번만 출제
T = {
    '^GSPC': 'us', '^NDX': 'us', '^DJI': 'us', '^RUT': 'us',
    'AAPL': 'us_stk', 'MSFT': 'us_stk', 'NVDA': 'us_stk', 'AMZN': 'us_stk', 'INTC': 'us_stk',
    'CSCO': 'us_stk', 'GE': 'us_stk2', 'XOM': 'us_stk2', 'JPM': 'us_stk2', 'KO': 'us_stk2',
    '^KS11': 'kr', '^KQ11': 'kr', '005930.KS': 'kr_stk', '000660.KS': 'kr_stk', '005380.KS': 'kr_stk2',
    '^N225': 'jp', '^GDAXI': 'eu', '^FTSE': 'eu', '^HSI': 'cn', '000001.SS': 'cn',
    'GC=F': 'gold', 'SI=F': 'gold', 'CL=F': 'oil', 'HG=F': 'metal',
    'BTC-USD': 'crypto', 'ETH-USD': 'crypto',
    'KRW=X': 'fx', 'JPY=X': 'fx', 'EURUSD=X': 'fx',
}


def sig(x):
    return float(f'{x:.5g}')


def main():
    if os.path.exists(OUT):
        try:
            old = json.load(open(OUT))
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(old['updated'])).days
            if age < 30 and old.get('v') == 2:
                print('replay.json 최신', age, '일')
                return
        except Exception:
            pass
    res = {}
    for t, g in T.items():
        try:
            df = yf.download(t, period='max', interval='1wk', auto_adjust=True, progress=False, threads=False)
            if df is None or df.empty:
                print('빈 데이터', t); continue
            if hasattr(df.columns, 'levels'):
                df.columns = [c[0] for c in df.columns]
            df = df.dropna(subset=['Open', 'High', 'Low', 'Close'])
            df = df[(df['High'] > 0) & (df['Low'] > 0)]
            rows = [[int(i.strftime('%Y%m%d')), sig(r.Open), sig(r.High), sig(r.Low), sig(r.Close), int(r.Volume) if 'Volume' in df.columns and r.Volume == r.Volume else 0] for i, r in df.iterrows()]
            if len(rows) < 300:
                print('짧음', t, len(rows)); continue
            res[t] = {'g': g, 's': rows}
            print(t, len(rows), rows[0][0])
        except Exception as e:
            print('실패', t, e)
        time.sleep(1)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({'v': 2, 'updated': datetime.now(timezone.utc).isoformat(), 'data': res}, open(OUT, 'w'), separators=(',', ':'))
    print('저장', len(res), '종목', os.path.getsize(OUT) // 1024, 'KB')


if __name__ == '__main__':
    main()
