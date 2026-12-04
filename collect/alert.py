"""24시간 알림: DR 데스크(docs/index.html)를 화면 없이 띄워 판정·자리·주문서를 뽑고,
바뀐 게 있을 때만 ntfy로 휴대폰에 보낸다. 같은 내용은 다시 보내지 않는다."""
import json, os, sys, time, urllib.request, datetime as dt
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(ROOT, 'collect', 'watch.json'), encoding='utf-8'))
TOPIC = os.environ.get('NTFY_TOPIC', '').strip()
SITE = os.environ.get('SITE_URL', 'https://kdryeo4039-lang.github.io/dr-data/')
STATE_F = os.path.join(ROOT, 'alert_state', 'alert.json')
DRY = '--dry' in sys.argv or not TOPIC
KST = dt.timezone(dt.timedelta(hours=9))

def load_state():
    try: return json.load(open(STATE_F, encoding='utf-8'))
    except Exception: return {}

def save_state(s):
    os.makedirs(os.path.dirname(STATE_F), exist_ok=True)
    json.dump(s, open(STATE_F, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

def send(title, msg, pri=3, tags=None, c=None):
    m = msg.encode()[:3800].decode(errors="ignore")  # ntfy 한 건 4KB 제한 (한글 3바이트)
    body = {"topic": TOPIC, "title": title, "message": m, "priority": pri, "tags": tags or []}
    if c: body["click"] = f"{SITE}#c={c}"
    print(f"--- [{pri}] {title}")   # 본문(진입가·수량)은 공개 Actions 로그에 남기지 않음
    if DRY: return
    req = urllib.request.Request('https://ntfy.sh/', data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    for i in range(3):
        try: urllib.request.urlopen(req, timeout=15).read(); return
        except Exception as e: print('ntfy 실패', e); time.sleep(3)

def fp(x, prec):
    return f"{x:,.{prec}f}" if isinstance(x, (int, float)) else '–'

def zkey(o, prec):
    return f"{o.get('g')}|{round(o['E'], prec)}" if o and o.get('E') else ''

def main():
    st = load_state(); first = not st; now = dt.datetime.now(KST)
    init = {"auto": {"box": True, "fib": True, "ob": True},
            "calc": {"seed": CFG.get('seed', 1000), "risk": CFG.get('risk', 1), "fm": 0.02, "ft": 0.05, "mmr": 0.5,
                     "rmul": "auto", "et": "limit", "split": "1", "xm": CFG.get("exit", "tp2")},
            "interval": "1h", "market": "coin"}
    js = ''.join(f"localStorage.setItem('epdesk.{k}',{json.dumps(json.dumps(v))});" for k, v in init.items())
    res = []
    with sync_playwright() as pw:
        exe = '/usr/bin/google-chrome' if os.path.exists('/usr/bin/google-chrome') else None
        b = pw.chromium.launch(executable_path=exe, args=['--no-sandbox'])
        ctx = b.new_context(viewport={'width': 1400, 'height': 900}, timezone_id='Asia/Seoul', locale='ko-KR')
        ctx.add_init_script(js)
        pg = ctx.new_page()
        pg.on('pageerror', lambda e: print('PAGEERR', e))
        pg.goto('file://' + os.path.join(ROOT, 'docs', 'index.html'))
        pg.wait_for_function('window.DR', timeout=30000); pg.wait_for_timeout(1500)
        for c in CFG['contracts']:
            try:
                r = pg.evaluate('c=>DR.scan(c)', c)
                if r.get('err'): print(c, r['err']); continue
                res.append(r); print(c, r['core'], {k: (v['k'], v.get('st')) for k, v in r['sides'].items()})
            except Exception as e:
                print(c, '실패', e)
        b.close()

    near = CFG.get('near_pct', 1.5)
    for r in res:
        c, p, U = r['c'], r['prec'], r['c'][:-5]
        prev = st.get(c, {}); ps = prev.get('sides', {}); cur = {'core': r['core'], 'sides': {}}
        msgs = []   # (우선순위, 제목, 본문)
        if prev.get('core') and prev['core'] != r['core']:
            msgs.append((5 if r['allow'] != prev.get('allow') else 4, f"{U} 날봉 판정 바뀜: {prev['core']} → {r['core']}",
                         f"{r['day']}\n걸어 둔 {U} 주문이 있으면 방향이 맞는지 확인하세요."))
        for sd, o in r['sides'].items():
            pk = ps.get(sd, {}); zk = zkey(o, p); active = o['k'] in ('wait', 'go') and bool(zk)
            was = pk.get('active', False); same = pk.get('z') == zk
            nr = active and o.get('dist') is not None and o['dist'] <= near
            cur['sides'][sd] = {'k': o['k'], 'z': zk, 'st': o.get('st'), 'active': active,
                                'near': nr or (same and pk.get('near', False) and active)}
            head = f"{U} {sd} {o.get('g','')}급 {fp(o.get('bot'), p)}~{fp(o.get('top'), p)}"
            order = o.get('order', '')
            if active and (not was or not same):
                t = '주문 바꾸기' if was and not same else '새 자리 · 주문 걸기'
                msgs.append((4, f"{head} — {t}", f"{order}\n\n판정: {o['t']}\n날봉: {r['day']}\n4H: {o['h4']}"))
            elif was and not active:
                msgs.append((5, f"{U} {sd} 주문 취소", f"{o['t']}\n날봉: {r['day']}\n(이전 자리 {pk.get('z','').split('|')[-1]})"))
            elif active and same:
                if o.get('st') != pk.get('st') and o.get('st') == 'now':
                    msgs.append((5, f"{head} — 자리 도착", f"{o.get('stt','')}\n이번 1H 마감까지 기다리기. 1H가 자리 밖에서 마감하면 취소."))
                elif o.get('st') != pk.get('st') and o.get('st') == 'ok':
                    msgs.append((5, f"{head} — 진입 검토", f"{order}\n\n{o['t']}\n체크리스트 마지막 3개(근거 한 문장 · 뇌동 아님 · 손절 주문 먼저)는 직접 확인."))
                elif o.get('st') != pk.get('st') and o.get('st') == 'bad':
                    msgs.append((5, f"{head} — 자리 깨짐", f"{o.get('stt','')}\n미체결 주문은 취소하세요."))
                elif nr and not pk.get('near'):
                    msgs.append((4, f"{head} — 곧 도착 ({o['dist']:.2f}%)", f"지금 {fp(r['last'], p)} · 진입 {fp(o['E'], p)} · 손절 {fp(o['SL'], p)}\n주문이 걸려 있는지 확인하세요."))
        if first:
            act = [f"{sd}: {o['t']}" for sd, o in r['sides'].items() if o['k'] != 'no'] or ['양쪽 다 패스']
            msgs = [(3, f"{U} 알림 시작 — {r['core']}", f"{r['day']}\n" + '\n'.join(act))]
        for pri, t, m in msgs: send(t, m, pri, ['chart_with_downwards_trend'] if '숏' in t else ['chart_with_upwards_trend'] if '롱' in t else [], c)
        cur['allow'] = r['allow']; st[c] = cur

    # 매일 아침 9시 날봉 마감 뒤 한 번: 오늘 할 일 요약
    today = now.strftime('%Y-%m-%d')
    if first and now.hour >= 9: st['_brief'] = today
    if res and now.hour >= 9 and st.get('_brief') != today:
        lines = []
        for r in res:
            U, p = r['c'][:-5], r['prec']
            a = [f"{sd} {o.get('g','')}급 {fp(o.get('bot'),p)}~{fp(o.get('top'),p)} ({o['t'].split(' — ')[0]})" for sd, o in r['sides'].items() if o['k'] != 'no' and o.get('E')]
            lines.append(f"■ {U} {fmt_last(r)} · {r['core']}\n  " + ('\n  '.join(a) if a else '걸 주문 없음 — 쉼'))
        send(f"오늘 할 일 · {now.strftime('%m/%d')} 날봉 마감", '\n'.join(lines), 3, ['sunrise'])
        st['_brief'] = today
    st['_t'] = now.isoformat(timespec='minutes')
    if DRY: print('NTFY_TOPIC 없음 → 보내지 않고 상태도 저장 안 함 (토픽 넣으면 "알림 시작"부터 옴)'); return
    save_state(st)

def fmt_last(r):
    return f"{r['last']:,.{r['prec']}f}"

if __name__ == '__main__':
    main()
