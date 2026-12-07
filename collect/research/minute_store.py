"""분봉 쌓기: 노라무 그림에 나오는 종목의 1분봉(최근 7일)·5분봉(최근 60일)을 매주 받아
GitHub 릴리스 파일로 보관 → 나중에 그가 올린 분봉 차트 그림을 실제 시세와 맞출 수 있게."""
import json, os, sys, tarfile, time, datetime as dt
import yfinance as yf
H = os.path.dirname(__file__)
TK = json.load(open(os.path.join(H, 'm_tickers.json')))
out = '/tmp/minute'; os.makedirs(out, exist_ok=True)
week = dt.date.today().isocalendar()
want5 = week[1] % 4 == 0 or '--all' in sys.argv          # 5분봉은 4주마다 (60일 창이라 빈틈 없음)
ok = 0
for t in TK:
    for iv, per in (('1m', '7d'),) + ((('5m', '60d'),) if want5 else ()):
        try:
            d = yf.download(t, interval=iv, period=per, progress=False, auto_adjust=False, threads=False)
            if d is None or not len(d): continue
            if hasattr(d.columns, 'levels'): d.columns = d.columns.get_level_values(0)
            d.index = d.index.tz_convert('Asia/Seoul').tz_localize(None)
            d[['Open', 'High', 'Low', 'Close', 'Volume']].round(4).to_csv(f"{out}/{t.replace('^','').replace('=','_').replace('.','_')}_{iv}.csv")
            ok += 1
        except Exception as e:
            print('skip', t, iv, str(e)[:60])
        time.sleep(0.3)
name = f"minute-{week[0]}-W{week[1]:02d}.tar.gz"
with tarfile.open(f'/tmp/{name}', 'w:gz') as tf:
    tf.add(out, arcname='minute')
print('files', ok, '->', name)
open(os.environ.get('GITHUB_OUTPUT', '/dev/null'), 'a').write(f"name={name}\n")
