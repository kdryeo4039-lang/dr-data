"""백테스트 실행: 과거 1시간마다 '그 시점까지의 데이터만' 준 채 DR 데스크를 띄워 판정·자리를 기록.
사용: python run.py BTC_USDT 시작epoch 끝epoch 15m사용(0/1) [docs경로]"""
import json, sys, os, time
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__))
c, a, b, tf15 = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4] == '1'
HTML = sys.argv[5] if len(sys.argv) > 5 else os.path.join(HERE, '..', '..', 'docs', 'index.html')
data = json.load(open(os.path.join('bt_data', f'{c}.json')))
H1 = data['iv']['1h']
if a == 0:   # 자동: 워밍업(1h 2,000봉 · 15m 3,000봉) 뒤부터
    a = (data['iv']['15m'][0][0] + 32 * 86400) if tf15 else (H1[0][0] + 85 * 86400)
    a = max(a, H1[0][0] + int(os.environ.get('WARM_DAYS', '85')) * 86400)
if b == 0 or b > H1[-1][0]: b = H1[-1][0]          # 마지막 봉(진행 중)은 체결 확인용으로 남김 · 데이터 끝 넘지 않게
a = (a // 3600) * 3600
steps = list(range(a, b, 3600))
AUTO = {"box": True, "fib": True, "ob": True, "tf": {"15m": tf15, "1h": True, "4h": True}}
for k in ('W', 'L', 'tol'):   # 자동 피보 설정 바꿔 보기 (AUTO_W=300 AUTO_L=8 AUTO_tol=0.25)
    if os.environ.get('AUTO_' + k): AUTO[k] = float(os.environ['AUTO_' + k]) if k == 'tol' else int(os.environ['AUTO_' + k])
TAG = os.environ.get('TAG', '')
init = {"auto": AUTO,
        "calc": {"seed": 3685, "risk": 1, "fm": 0.02, "ft": 0.05, "mmr": 0.5, "rmul": "1", "et": "limit", "split": "1", "xm": "tp2"},
        "interval": "1h", "market": "coin", "contract": c}
ls = ''.join(f"localStorage.setItem('epdesk.{k}',{json.dumps(json.dumps(v))});" for k, v in init.items())
bt = "window.__BT=" + json.dumps({"T": steps[0], "iv": data['iv'], "info": data['info']}) + ";"
shim = open(os.path.join(HERE, 'shim.js')).read()
out, t0, errs = [], time.time(), []
with sync_playwright() as pw:
    exe = '/usr/bin/google-chrome' if os.path.exists('/usr/bin/google-chrome') else None
    br = pw.chromium.launch(executable_path=exe, args=['--no-sandbox'])
    ctx = br.new_context(viewport={'width': 1200, 'height': 800}, timezone_id='Asia/Seoul', locale='ko-KR')
    ctx.add_init_script(ls + bt + shim)
    LWC = os.environ.get('LWC')
    def route(r):
        u = r.request.url
        if u.startswith('file:'): return r.continue_()
        if 'unpkg.com' in u: return r.fulfill(path=LWC, content_type='application/javascript') if LWC else r.continue_()
        return r.fulfill(body='[]', content_type='application/json')
    ctx.route('**/*', route)
    pg = ctx.new_page()
    pg.on('pageerror', lambda e: errs.append(str(e)[:200]))
    pg.goto('file://' + os.path.abspath(HTML)); pg.wait_for_function('window.DR', timeout=60000); pg.wait_for_timeout(1500)
    B = 24
    for i in range(0, len(steps), B):
        try:
            out += pg.evaluate('([c,Ts])=>DR.bt(c,Ts)', [c, steps[i:i + B]])
        except Exception as e:
            print('batch 실패', i, str(e)[:200])
        if i % (B * 10) == 0:
            el = time.time() - t0; done = len(out)
            print(f"{c} {done}/{len(steps)} · {el/ max(1,done):.2f}s/스텝 · 남은 {el/max(1,done)*(len(steps)-done)/60:.0f}분", flush=True)
    br.close()
os.makedirs('bt_out', exist_ok=True)
fn = f"bt_out/{c}_{'15' if tf15 else 'no15'}_{a}{TAG}.json"
json.dump({'c': c, 'tf15': tf15, 'auto': {k: AUTO.get(k) for k in ('W', 'L', 'tol')}, 'steps': out, 'errs': errs[:30]}, open(fn, 'w'), ensure_ascii=False)
nz = sum(1 for x in out if any((x.get(sd) or [0,''])[1] for sd in ('롱','숏')))
print('저장', fn, len(out), '스텝 · 자리 있는 스텝', nz, f'{time.time()-t0:.0f}s', '페이지 오류', len(errs), errs[:3])
