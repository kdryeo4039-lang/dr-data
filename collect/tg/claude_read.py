"""A안 (동령 12/18 승인): 강사 글을 Claude API(Sonnet 5.5)로 읽어 '지금 유효한 자리 / 방향 / 손절 기준 / 근거 원문 문장 / 자리가 아닌 문장'을 받음.

결과는 비공개 dr-lab posts/ai/에 남김. 12/19부터 WORKER_URL+RELAY_KEY가 있으면 유저봇이 자리·관찰 자리·근거 줄만 봇(워커 /claude)에 넘김 — 봇은 전부 [대기]로만 등록, 승인은 동령 손.
- 켜는 법: 환경 변수 CLAUDE_READ=on + ANTHROPIC_API_KEY (GitHub Secrets). 둘 중 하나라도 없으면 아무것도 안 함.
- 보안: 공개 저장소(dr-data)의 Actions 로그는 누구나 봄 → 이 모듈은 print를 하지 않음. 오류는 '종류·상태 코드'만 돌려줌(본문 X).
  원문·답은 호출한 쪽이 비공개 dr-lab에만 씀. 시험(t/test_claude_read.py)이 로그에 원문·답이 한 글자라도 새면 실패로 잡음.
- 봇 안 AI로 되돌아가지 않음: 실패하면 '실패'만 돌려주고, 호출한 쪽은 자리를 만들지 않음.
- 사진에서 읽은 자리는 source='image' → ⚠ 취급(자동 승인 대상 아님).
"""
import base64, json, os, socket, re, unicodedata, urllib.error, urllib.request

MODEL = os.environ.get('CLAUDE_MODEL') or 'claude-sonnet-5-5'
API = 'https://api.anthropic.com/v1/messages'

SYSTEM = """너는 코인 선물 강사의 멤버방 글에서 '지금 유효한 매매 자리'만 골라내는 도구다. 판단을 보태지 말고 글에 적힌 것만 옮긴다.
결과는 report 도구 하나로만 낸다 (아래 모양).
{
 "direction": {"side": "롱|숏|없음", "quote": "방향을 말한 원문 문장 그대로 또는 빈 문자열"},
 "zones": [{"side": "롱|숏", "lo": 숫자, "hi": 숫자, "inv": 숫자 또는 null, "quote": "근거 원문 문장을 글자 그대로", "source": "text|image"}],
 "watch": [{"side": "롱|숏", "lo": 숫자, "hi": 숫자, "quote": "근거 원문 문장을 글자 그대로", "source": "text|image", "why": "패턴|날봉|큰그림|기타"}],
 "not_zones": [{"quote": "원문 문장 그대로", "why": "지난일|가정|조건|목표가|현재가|설명|기타"}]
}
규칙:
1. zones에는 글을 쓴 시점에 앞으로 진입을 노리는 가격 자리만 넣는다. 이미 지난 매매·놓친 자리·체결 안 된 주문 이야기("노렸지만 오지 않았", "하지 못하였", "놓쳤", "익절했", "진입했")는 not_zones(지난일)로.
2. "~라면", "~한다고 가정", "만약" 같은 가정·조건, 목표가·도달 예상가, 현재가 설명은 zones가 아니다 → not_zones.
3. 가격은 달러 숫자로. "43.6K" → 43600, "43.6~44K" → lo 43600 hi 44000, 한 값이면 lo=hi. 비트코인 글에서 K 없이 쓴 두세 자리 숫자(예: "50", "52.5")도 천 단위(50000, 52500).
8. 비트코인이 아닌 종목(다른 코인·주식 이야기)의 가격은 zones가 아니다 → not_zones(다른종목). 어느 종목인지 글에서 알 수 없으면 not_zones(기타)로 두고 zones에 넣지 않는다.
9. not_zones는 많아야 15개, quote는 그 문장 앞부분 60자까지만. zones의 quote는 자르지 말고 그 줄 그대로.
4. inv는 글에 손절 기준·무효화선이 그 자리에 대해 명시된 경우만 숫자, 아니면 null.
5. quote는 원문을 한 글자도 바꾸지 말고 그 문장(한 줄) 그대로 옮긴다. 원문에 없는 문장을 만들지 않는다.
6. 사진에서만 읽을 수 있는 가격은 source "image", quote에는 사진을 가리키는 원문 문장(없으면 빈 문자열).
7. 자리가 없으면 zones는 빈 배열.
10. watch(관찰 자리) = 지금 바로 들어갈 자리는 아니지만, 강사가 방향과 가격을 붙여 앞으로 매매를 준비한 곳. 예: 패턴(플래그·페넌트 등)의 상단·하단이 만들어질 것으로 본 가격, 날봉·주봉 주요 지지·저항으로 짚은 가격, "그 부근 반응을 보고 숏/롱" 같은 큰 그림의 매매 준비 가격. 지난 일·다른 종목·방향 없이 도달만 예상한 목표가는 watch가 아니라 not_zones. 같은 가격을 zones와 watch에 둘 다 넣지 않는다 — 지금 진입을 노리면 zones."""


def squash(x):
    return re.sub(r'[\s「」"\'·,]', '', unicodedata.normalize('NFKC', str(x or '')))


# 12/19: 답을 report 도구(정해진 JSON 모양)로 받음 — 글자로 받은 JSON은 긴 글에서 깨지거나 잘릴 수 있었음
TOOL = {'name': 'report', 'description': '강사 글에서 읽은 자리 보고', 'input_schema': {'type': 'object', 'required': ['direction', 'zones', 'not_zones'], 'properties': {
    'direction': {'type': 'object', 'properties': {'side': {'type': 'string', 'enum': ['롱', '숏', '없음']}, 'quote': {'type': 'string'}}, 'required': ['side', 'quote']},
    'zones': {'type': 'array', 'items': {'type': 'object', 'required': ['side', 'lo', 'hi', 'quote', 'source'], 'properties': {
        'side': {'type': 'string', 'enum': ['롱', '숏']}, 'lo': {'type': 'number'}, 'hi': {'type': 'number'}, 'inv': {'type': ['number', 'null']},
        'quote': {'type': 'string'}, 'source': {'type': 'string', 'enum': ['text', 'image']}}}},
    'watch': {'type': 'array', 'items': {'type': 'object', 'required': ['side', 'lo', 'hi', 'quote', 'source'], 'properties': {
        'side': {'type': 'string', 'enum': ['롱', '숏']}, 'lo': {'type': 'number'}, 'hi': {'type': 'number'},
        'quote': {'type': 'string'}, 'source': {'type': 'string', 'enum': ['text', 'image']}, 'why': {'type': 'string'}}}},
    'not_zones': {'type': 'array', 'items': {'type': 'object', 'required': ['quote', 'why'], 'properties': {'quote': {'type': 'string'}, 'why': {'type': 'string'}}}}}}}


def worth_reading(text, n_images):
    """두 자리 이상 숫자가 있거나 사진이 있으면 부름 (12/19: K 없이 쓴 가격도 읽기 대상)."""
    t = unicodedata.normalize('NFKC', text or '')
    return n_images > 0 or bool(re.search(r'\d{2}', t))


def build_request(text, images):
    content = [{'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': base64.b64encode(b).decode()}} for b in images]
    content.append({'type': 'text', 'text': '강사 글:\n' + (text or '(글 없음, 사진만)')})
    return {'model': MODEL, 'max_tokens': 8000, 'system': SYSTEM, 'tools': [TOOL], 'tool_choice': {'type': 'auto'},   # 이 모델은 도구 강제(tool·any) 안 됨 — 12/19 HTTP 400
            'messages': [{'role': 'user', 'content': content}]}


LAST_ERR = ''


def call(key, req, timeout=60):
    """(True, 답 dict) 또는 (False, '오류 종류') — 오류 문자열에 본문을 넣지 않음."""
    data = json.dumps(req).encode()
    rq = urllib.request.Request(API, data=data, method='POST', headers={
        'x-api-key': key, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'})
    try:
        with urllib.request.urlopen(rq, timeout=timeout) as r:
            return True, json.load(r)
    except urllib.error.HTTPError as e:
        global LAST_ERR
        try:
            LAST_ERR = (json.loads(e.read().decode()).get('error') or {}).get('message', '')[:300]   # 찍지 않음 — 비공개 시험(a6)만 파일로 남김
        except Exception:
            LAST_ERR = ''
        return False, f'HTTP {e.code}'
    except Exception as e:
        return False, type(e).__name__


def parse(resp):
    """API 답에서 report 도구 입력(JSON)을 꺼냄. 도구 답이 없으면 글자 속 JSON을 찾아봄. 실패하면 None."""
    try:
        for b in resp.get('content', []):
            if b.get('type') == 'tool_use' and b.get('name') == 'report' and isinstance(b.get('input'), dict):
                return b['input']
        txt = ''.join(b.get('text', '') for b in resp.get('content', []) if b.get('type') == 'text')
        a, b = txt.find('{'), txt.rfind('}')
        return json.loads(txt[a:b + 1]) if a >= 0 and b > a else None
    except Exception:
        return None


def validate(j, text):
    """원문과 대조해 자리를 거름. 돌려주는 값: {'zones': [...], 'dropped': [...], 'not_zones': [...], 'direction': {...}}"""
    body = squash(text)
    out = {'zones': [], 'watch': [], 'dropped': [], 'not_zones': [], 'direction': {}}
    if not isinstance(j, dict):
        return None
    d = j.get('direction') or {}
    if isinstance(d, dict):
        out['direction'] = {'side': d.get('side') if d.get('side') in ('롱', '숏', '없음') else '없음', 'quote': str(d.get('quote') or '')[:300]}
    for n in j.get('not_zones') or []:
        if isinstance(n, dict) and n.get('quote'):
            out['not_zones'].append({'quote': str(n['quote'])[:300], 'why': str(n.get('why') or '기타')[:10]})
    for kind, z in [('zones', z) for z in j.get('zones') or []] + [('watch', z) for z in j.get('watch') or []]:
        if not isinstance(z, dict):
            continue
        try:
            side, lo, hi = z.get('side'), float(z.get('lo')), float(z.get('hi'))
        except Exception:
            out['dropped'].append({'z': str(z)[:200], 'why': '숫자 아님'}); continue
        if lo > hi:
            lo, hi = hi, lo
        inv = z.get('inv')
        try:
            inv = float(inv) if inv not in (None, '', 'null') else None
        except Exception:
            inv = None
        q, src = str(z.get('quote') or ''), z.get('source') if z.get('source') in ('text', 'image') else 'text'
        rec = {'side': side, 'lo': lo, 'hi': hi, 'inv': inv if kind == 'zones' else None, 'quote': q[:300], 'source': src}
        if kind == 'watch':
            rec['watch'] = True; rec['why'] = str(z.get('why') or '')[:10]
        if side not in ('롱', '숏') or not (lo > 0) or hi / lo > 1.2:
            out['dropped'].append({**rec, 'why': '방향·가격 이상'}); continue
        if src == 'text' and (len(squash(q)) < 4 or squash(q) not in body):
            out['dropped'].append({**rec, 'why': '근거 문장이 원문에 그대로 없음'}); continue
        if src == 'image':
            rec['flag'] = '사진에서 읽음 ⚠'
        out[kind].append(rec)
    return out


def bot_payload(pid, kst, res=None, fail=''):
    """봇(워커 /claude)에 보낼 것: 자리·관찰 자리·근거 원문 줄·자리 아님 문장(15개, 앞 60자). 글 전체는 안 보냄."""
    if res is None:
        return {'post': pid, 'kst': kst, 'fail': fail[:40]}
    z = lambda r: {k: r.get(k) for k in ('side', 'lo', 'hi', 'inv', 'quote', 'source', 'why')}
    return {'post': pid, 'kst': kst, 'model': res.get('model', MODEL), 'direction': res.get('direction') or {},
            'zones': [z(r) for r in res.get('zones', [])], 'watch': [z(r) for r in res.get('watch', [])],
            'not_zones': [{'why': n.get('why', ''), 'quote': n.get('quote', '')[:60]} for n in res.get('not_zones', [])[:15]]}


FAIL_CODES = []   # 12/22 (동령): 봇 전달 실패마다 응답 상태 숫자만 (본문·키·주소 안 남김). 접속 실패 = 0, 시간 초과 = -1


def send_bot(url, key, payload, timeout=20):
    """워커 /claude 로 보냄. True/False만 (본문·오류 내용 안 돌려줌). 실패하면 상태 숫자만 FAIL_CODES에."""
    if not (url and key):
        return False
    rq = urllib.request.Request(url.rstrip('/') + '/claude', data=json.dumps(payload, ensure_ascii=False).encode(), method='POST',
                                headers={'content-type': 'application/json', 'X-Relay-Key': key, 'User-Agent': 'dr-relay'})
    try:
        with urllib.request.urlopen(rq, timeout=timeout) as r:
            if r.status == 200:
                return True
            FAIL_CODES.append(int(r.status))
            return False
    except urllib.error.HTTPError as e:
        try:
            n = len(e.read() or b'')   # 길이 숫자만 (워커 자신의 거절 답 'no' = 2바이트, Cloudflare 앞단 차단은 더 김)
        except Exception:
            n = -1
        FAIL_CODES.append(f'{int(e.code)}/{n}B')
    except (TimeoutError, socket.timeout):
        FAIL_CODES.append(-1)
    except Exception as e:
        FAIL_CODES.append(-1 if 'timed out' in str(getattr(e, 'reason', '')) else 0)
    return False


def read_post(key, text, images):
    """(True, 결과) 또는 (False, '실패 이유') — 실패면 자리를 만들지 않음 (봇 안 AI로 되돌아가지 않음)."""
    ok, r = call(key, build_request(text, images))
    if not ok:
        return False, r
    if r.get('stop_reason') == 'max_tokens':
        return False, '답이 잘림(길이 한도)'
    j = parse(r)
    if j is None:
        return False, '답이 JSON 아님'
    v = validate(j, text)
    if v is None:
        return False, '답 형식 이상'
    u = r.get('usage') or {}
    v['usage'] = {'in': u.get('input_tokens'), 'out': u.get('output_tokens')}
    v['model'] = r.get('model') or MODEL
    return True, v


def side_by_side(row, res, ok, why=''):
    """총괄 대조용: 원문과 뽑은 자리를 나란히 (비공개 dr-lab posts/ai/YYYY-MM/<글번호>.md)."""
    L = [f"# 글 #{row['id']} · {row['kst']} · {row.get('kind') or ''}", '', '## 원문', '```', row.get('text') or '(글 없음)', '```']
    if row.get('img'):
        L.append(f"사진: {row['img']}")
    L += ['', f"## Claude가 뽑은 것 ({res.get('model', MODEL) if ok else '실패'})"]
    if not ok:
        L.append(f'읽기 실패: {why} — 자리 등록 안 함')
    else:
        d = res.get('direction') or {}
        L.append(f"방향: {d.get('side', '없음')} 「{d.get('quote', '')}」")
        L.append('| 자리 | 손절 기준 | 근거 원문 | 표시 |')
        L.append('|---|---|---|---|')
        for z in res['zones']:
            inv = f"{z['inv']:,.0f}" if z['inv'] else '없음'
            L.append(f"| {z['side']} {z['lo']:,.0f}~{z['hi']:,.0f} | {inv} | 「{z['quote']}」 | {z.get('flag', '')} |")
        if not res['zones']:
            L.append('| 자리 없음 | | | |')
        if res.get('watch'):
            L += ['', '관찰 자리 (지금 들어갈 자리 아님 · 봇에 [대기·관찰] · 자동 승인 대상 아님):', '| 관찰 | 종류 | 근거 원문 | 표시 |', '|---|---|---|---|']
            L += [f"| {w['side']} {w['lo']:,.0f}~{w['hi']:,.0f} | {w.get('why', '')} | 「{w['quote']}」 | {w.get('flag', '')} |" for w in res['watch']]
        if res['dropped']:
            L += ['', '코드가 버린 것 (원문 대조 실패 등):'] + [f"- {x.get('side', '')} {x.get('lo', '')}~{x.get('hi', '')} 「{x.get('quote', x.get('z', ''))}」 — {x['why']}" for x in res['dropped']]
        if res['not_zones']:
            L += ['', '자리가 아니라고 본 문장:'] + [f"- ({n['why']}) 「{n['quote']}」" for n in res['not_zones']]
    L += ['', '## 총괄 대조 (총괄이 채움 — 실계좌 자동 승인 30개 세기는 여기 \'맞음\'만 셈)', '판정: (맞음 / 틀림)', '틀린 점:', '대조한 사람·시각:']
    return '\n'.join(L) + '\n'
