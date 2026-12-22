"""강사 종합분석 자동 전달 (유저봇, GitHub Actions에서 10분마다).

멤버방에서 새 글 중 조건에 맞는 것만 골라, 내 계정으로 내 봇(DR 강사자리 봇)에게 그대로 보냄.
봇은 지금 손으로 붙여넣을 때와 똑같이 자리를 뽑아 등록함.

읽기 전용: 멤버방에는 아무것도 보내지 않음. 로그에는 개수만 남김(공개 저장소라 글 내용·숫자를 찍지 않음).

비밀 값 (GitHub Secrets)
  TG_API_ID, TG_API_HASH, TG_SESSION  : 로그인 (login_local.py로 만든 것)
  TG_SRC     : 방 ID, 쉼표로 여러 개 (예: 정식멤버방,EP 커뮤니티)
  TG_FROM    : 강사 글쓴이 ID (쉼표로 여러 개 가능, 비우면 글쓴이 안 가림). 방 이름으로 쓴 글은 그 방 ID가 글쓴이 ID
  TG_TOPIC   : 종합분석 토픽 ID (비우면 토픽 안 가림)
  TG_MATCH   : 글에 이 정규식이 있어야 전달 (기본 '종합\\s*분석')
  TG_BOT_TOKEN, TG_CHAT : 문제 생겼을 때 봇으로 나에게 알림 (봇 토큰은 Cloudflare에 넣은 것과 같은 값)
  DRLAB_TOKEN : (선택) 비공개 저장소 dr-lab 쓰기 전용 토큰 → 강사 글(TG_FROM) 전부를 dr-lab posts/YYYY-MM/YYYY-MM-DD.jsonl 에 저장
지연 측정: 넘긴 글마다 '글→전달', '글→봇 답장'(분)을 로그(숫자만)와 posts/ 줄(lag_*, fwd_kst)에 남김.
상태: relay_state/last.json (actions/cache로 보관 — 글 번호만, 글 내용은 절대 넣지 않음: 공개 저장소 캐시)

12/15 (2번 채팅, 동령 승인): 종합분석 외에 짧은 '도착 알림'("단기 지지구간 들어왔네요")도 봇에 넘김.
  기준은 worker.js의 도착 알림 판정과 똑같이 맞춤 (80자 이하 + 구간/자리/지지/저항/OB/컨플 … 들어왔/왔네/왔습/도착/닿았/진입).
  도착 알림은 다른 토픽에 올라올 수 있어 토픽은 안 가림 (글쓴이 TG_FROM은 가림).
  읽는 위치(last)와 봇에 넘긴 위치(fwd)를 따로 둠: 저장이 실패하면 last를 안 올려 다음에 다시 읽고, 봇에는 두 번 안 넘김.

12/17 (2번 채팅, 동령 승인): 강사 글(TG_FROM)에 달린 사진도 비공개 dr-lab posts/img/YYYY-MM/<글 번호>.jpg 에 저장.
  사진만 있고 글이 없는 강사 글도 posts/ 줄로 남김(text ''). 이미 있는 파일(총괄이 넣은 512·518·520·521 등)은 덮어쓰지 않음.
  다른 회원 글의 사진은 안 받음. 공개 로그에는 사진 개수만. 사진 저장이 실패해도 글 저장은 막지 않음(줄에 img_err 표시, 개수만 로그).

12/18 (2번 채팅, 동령 승인 — A안 그림자 모드): CLAUDE_READ=on + ANTHROPIC_API_KEY가 있으면 저장한 강사 글을 Claude API로 읽어
  비공개 dr-lab posts/ai/YYYY-MM/<글번호>.json (답) · .md (원문과 뽑은 자리 나란히 + 총괄 대조 칸)에 남김. 봇에는 아직 안 넘김.
  공개 로그에는 개수만. 실패한 글은 번호만 relay_state에 두고 다음 실행에서 1번 더 시도. 실패 알림은 동령 1:1 봇 대화로(글 번호·이유 종류만).
"""
import asyncio, base64, datetime as dt, json, os, re, sys, urllib.error, urllib.request, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import claude_read
from telethon import TelegramClient, errors
from telethon.sessions import StringSession

E = os.environ.get
ST = 'relay_state/last.json'


def notify(text):
    tok, chat = E('TG_BOT_TOKEN'), E('TG_CHAT')
    if not (tok and chat):
        return
    data = urllib.parse.urlencode({'chat_id': chat, 'text': text}).encode()
    try:
        urllib.request.urlopen(f'https://api.telegram.org/bot{tok}/sendMessage', data, timeout=15)
    except Exception:
        pass


def bot_username():
    tok = E('TG_BOT_TOKEN')
    with urllib.request.urlopen(f'https://api.telegram.org/bot{tok}/getMe', timeout=15) as r:
        return '@' + json.load(r)['result']['username']


ARRIVE = re.compile(r'(구간|자리|지지|저항|OB|컨플)[^\n]{0,8}(들어왔|왔네|왔습|도착|닿았|진입)')
KST = dt.timezone(dt.timedelta(hours=9))
LAB = 'https://api.github.com/repos/kdryeo4039-lang/dr-lab/contents/'


def is_arrival(text):
    return len(text) <= 80 and bool(ARRIVE.search(text))


def lab_req(method, path, body=None):
    req = urllib.request.Request(LAB + urllib.parse.quote(path), method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Authorization': 'Bearer ' + E('DRLAB_TOKEN'), 'Accept': 'application/vnd.github+json',
                                          'User-Agent': 'dr-relay', 'X-GitHub-Api-Version': '2022-11-28'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, None


def lab_put_bin(path, data, msg):
    """비공개 dr-lab에 파일 하나 올림. 이미 있으면 그대로 둠. 'new' / 'exists' / 'fail'."""
    code, _ = lab_req('GET', path)
    if code == 200:
        return 'exists'
    if code != 404:
        return 'fail'
    c2, _ = lab_req('PUT', path, {'message': msg, 'content': base64.b64encode(data).decode()})
    return 'new' if c2 in (200, 201) else ('exists' if c2 == 422 else 'fail')


def is_jpeg_media(m):
    if getattr(m, 'photo', None):
        return True   # 텔레그램 사진(압축)은 JPEG
    doc = getattr(m, 'document', None)
    return bool(doc and (getattr(doc, 'mime_type', '') or '') == 'image/jpeg')


async def save_photo(client, m):
    """강사 글 사진 → posts/img/YYYY-MM/<id>.jpg. 돌려주는 값: (경로 또는 None, 'new'|'exists'|'fail'|'skip')."""
    if not is_jpeg_media(m):
        return None, 'skip'
    path = f"posts/img/{m.date.astimezone(KST).strftime('%Y-%m')}/{m.id}.jpg"
    try:
        code, _ = lab_req('GET', path)
        if code == 200:
            return path, 'exists'
        data = await client.download_media(m, file=bytes)
        if not data:
            return None, 'fail'
        r = lab_put_bin(path, data, f'posts/img: {m.id}')
        return (path if r != 'fail' else None), r
    except Exception:
        return None, 'fail'


def lab_put_text(path, text, msg):
    """비공개 dr-lab에 텍스트 파일 하나 (있으면 덮어씀 — 다시 읽은 결과로 바꿈)."""
    code, cur = lab_req('GET', path)
    body = {'message': msg, 'content': base64.b64encode(text.encode()).decode()}
    if code == 200:
        body['sha'] = cur['sha']
    c2, _ = lab_req('PUT', path, body)
    return c2 in (200, 201)


async def ai_shadow(client, src, rows, st, key):
    """A안 그림자 모드: rows(이번에 저장한 강사 글) + 지난번 실패한 글 번호를 Claude로 읽어 dr-lab posts/ai/에 남김.
    돌려주는 값: (읽은 글 수, 자리 수, 실패 [(글번호, 이유 종류)]) — 글 내용은 돌려주지 않음."""
    pend = st.setdefault('ai_retry', {})
    todo = {r['id']: r for r in rows}
    # 12/19 (동령 승인): Claude가 읽은 자리만 봇에 넘김 — 워커 /claude (WORKER_URL + RELAY_KEY). 둘 다 없으면 그림자 모드 그대로
    wurl, rkey = E('WORKER_URL'), E('RELAY_KEY')
    bq = st.setdefault('bot_retry', [])   # 못 보낸 글 [ym, 글번호] — 다음 실행에 dr-lab posts/ai/의 결과로 다시 (글 내용은 상태 파일에 안 남김)
    if wurl and rkey:
        left = []
        for ym, pid in bq[:20]:
            code, cur = lab_req('GET', f'posts/ai/{ym}/{pid}.json')
            if code == 200:
                j = json.loads(base64.b64decode(cur['content']).decode())
                if claude_read.send_bot(wurl, rkey, claude_read.bot_payload(pid, j.get('kst', ''), j)):
                    continue
            left.append([ym, pid])
        bq[:] = left
    for sid in list(pend.get(str(src), [])):   # 지난번 실패 → 1번만 더
        if sid in todo:
            continue
        try:
            ms = await client.get_messages(src, ids=[sid])
            m = ms[0] if ms else None
        except Exception:
            m = None
        if m:
            todo[sid] = {'src': src, 'id': m.id, 'kst': m.date.astimezone(KST).strftime('%Y-%m-%d %H:%M:%S'), 'kind': '', 'text': (m.message or '').strip(), 'retry': True, '_m': m}
    groups = {}
    for r in todo.values():   # 사진 묶음(album)은 한 글로
        groups.setdefault(r.get('album') or ('one', r['id']), []).append(r)
    n, nz, fails, again = 0, 0, [], []
    for g in groups.values():
        g.sort(key=lambda r: r['id'])
        head = next((r for r in g if r.get('text')), g[0])
        text = '\n'.join(r['text'] for r in g if r.get('text'))
        imgs = []
        for r in g:
            m = r.get('_m')
            try:
                if m is None and (r.get('img') or r.get('img_err')):
                    ms = await client.get_messages(src, ids=[r['id']]); m = ms[0] if ms else None
                if m is not None and is_jpeg_media(m):
                    b = await client.download_media(m, file=bytes)
                    if b:
                        imgs.append(b)
            except Exception:
                pass
        if not claude_read.worth_reading(text, len(imgs)):
            continue
        ok, res = claude_read.read_post(key, text, imgs[:4])
        n += 1
        row = {**{k: v for k, v in head.items() if k != '_m'}, 'text': text, 'img': ', '.join(r['img'] for r in g if r.get('img'))}
        ym, pid = head['kst'][:7], head['id']
        if ok:
            nz += len(res['zones'])
            lab_put_text(f'posts/ai/{ym}/{pid}.json', json.dumps({'post': pid, 'src': src, 'kst': head['kst'], 'ids': [r['id'] for r in g], **res}, ensure_ascii=False, indent=1), f'posts/ai: {pid}')
            lab_put_text(f'posts/ai/{ym}/{pid}.md', claude_read.side_by_side(row, res, True), f'posts/ai: {pid} 대조표')
            if wurl and rkey and not claude_read.send_bot(wurl, rkey, claude_read.bot_payload(pid, head['kst'], res)):
                bq.append([ym, pid])
        else:
            fails.append((pid, res))
            if not head.get('retry'):
                again.append(pid)
            else:
                lab_put_text(f'posts/ai/{ym}/{pid}.md', claude_read.side_by_side(row, {}, False, res), f'posts/ai: {pid} 실패')
                if wurl and rkey:   # 두 번째 실패 → 봇에 '읽기 실패' 한 줄만 (봇 안 AI로 대신 안 읽음)
                    claude_read.send_bot(wurl, rkey, claude_read.bot_payload(pid, head['kst'], None, res))
    pend[str(src)] = again
    return n, nz, fails


def save_posts(rows):
    """rows를 KST 날짜별 jsonl에 덧붙임 (같은 방·글 번호는 한 번만). 하나라도 실패하면 False."""
    by_day = {}
    for r in rows:
        by_day.setdefault(r['kst'][:10], []).append(r)
    for day, rs in by_day.items():
        path = f'posts/{day[:7]}/{day}.jsonl'
        for _ in range(3):   # 동시에 고쳐져 sha가 바뀌면 다시
            code, cur = lab_req('GET', path)
            if code not in (200, 404):
                return False
            old = base64.b64decode(cur['content']).decode() if code == 200 else ''
            seen = {(j['src'], j['id']) for j in (json.loads(x) for x in old.splitlines() if x.strip())}
            add = [r for r in rs if (r['src'], r['id']) not in seen]
            if not add:
                break
            new = old + ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in add)
            body = {'message': f'posts: {day} +{len(add)}', 'content': base64.b64encode(new.encode()).decode()}
            if code == 200:
                body['sha'] = cur['sha']
            c2, _ = lab_req('PUT', path, body)
            if c2 in (200, 201):
                break
            if c2 != 409:
                return False
        else:
            return False
    return True


async def measure(client, bot, out, posted, wait=45):
    """봇 답장을 최대 wait초 기다려 지연(분)을 잼. 첫 답(받음)과 창 안의 마지막 답(자리 등록·도착 알림)을 둘 다 남김."""
    fwd_min = (out.date - posted).total_seconds() / 60
    first = lastr = None
    for _ in range(wait // 5):
        await asyncio.sleep(5)
        rs = [r for r in await client.get_messages(bot, limit=10) if r.id > out.id and not r.out]
        if rs:
            first = min(rs, key=lambda r: r.id).date
            lastr = max(rs, key=lambda r: r.id).date
            if (lastr - out.date).total_seconds() > 25 or len(rs) >= 2:
                break
    f = lambda d: round((d - posted).total_seconds() / 60, 1) if d else None
    return {'fwd_kst': out.date.astimezone(KST).strftime('%Y-%m-%d %H:%M:%S'), 'lag_fwd_min': round(fwd_min, 1),
            'lag_reply1_min': f(first), 'lag_reply_min': f(lastr)}


def topic_of(m):
    r = m.reply_to
    return (r.reply_to_top_id or r.reply_to_msg_id) if (r and getattr(r, 'forum_topic', False)) else 0


async def main():
    os.makedirs('relay_state', exist_ok=True)
    st = json.load(open(ST)) if os.path.exists(ST) else {}
    frm = {int(x) for x in (E('TG_FROM') or '').replace(' ', '').split(',') if x}
    top = int(E('TG_TOPIC')) if E('TG_TOPIC') else None
    pat = re.compile(E('TG_MATCH') or r'종합\s*분석')
    client = TelegramClient(StringSession(E('TG_SESSION')), int(E('TG_API_ID')), E('TG_API_HASH'),
                            device_model='dr-relay', app_version='1.0', receive_updates=False)
    why = None
    try:
        await client.connect()
        if not await client.is_user_authorized():
            why = '로그인 안 됨'
    except (errors.AuthKeyUnregisteredError, errors.SessionRevokedError, errors.UserDeactivatedError,
            errors.AuthKeyDuplicatedError) as e:
        why = type(e).__name__
    if why:
        notify(f'⚠ 종합분석 자동 전달: 텔레그램 세션이 끊겼어요 ({why}). '
               'login_local.py로 다시 로그인해서 GitHub 비밀 값 TG_SESSION을 바꿔 주세요. 그 전까지는 종합분석을 손으로 전달하세요.')
        print('세션 끊김'); sys.exit(1)

    await client.get_dialogs()   # 방 ID로 찾을 수 있게 목록을 한 번 받아 둠
    srcs = [int(x) for x in E('TG_SRC').replace(' ', '').split(',') if x]
    last = st.setdefault('last', {})
    if isinstance(last, int):
        last = st['last'] = {}
    fwd = st.setdefault('fwd', {})
    keep = bool(E('DRLAB_TOKEN'))
    total, sent, saved, arr, bot, fail, lags = 0, 0, 0, 0, None, False, []
    other, empty = 0, 0
    pics, pic_fail = 0, 0
    akey = E('ANTHROPIC_API_KEY') if (E('CLAUDE_READ') or '').lower() == 'on' else None
    if (E('CLAUDE_READ') or '').lower() == 'on':   # 값은 절대 안 찍음 — 있음/길이만
        kind = ('sk-ant- 시작' if akey.startswith('sk-ant-') else 'sk-ant- 아님') if akey else ''   # 12/19: 키 종류(sk-ant-usr 등)가 여럿이라 시작만 봄 — 실제로 되는지는 아래 인증 확인으로
        chk = ''
        if akey:   # 돈 안 드는 확인: 모델 목록 요청 → 상태 코드만
            try:
                urllib.request.urlopen(urllib.request.Request('https://api.anthropic.com/v1/models', headers={'x-api-key': akey, 'anthropic-version': '2023-06-01'}), timeout=15); chk = ' · 인증 통과'
            except urllib.error.HTTPError as e:
                chk = f' · 인증 실패 HTTP {e.code}'
            except Exception as e:
                chk = f' · 확인 못 함 ({type(e).__name__})'
        shape = f" · 형식 {kind} · 줄바꿈 {akey.count(chr(10))}개 · 공백 {akey.count(' ')}개{chk}" if akey else ''
        print(f"Claude 키: {'있음 (길이 ' + str(len(akey)) + ')' if akey else '없음 — 읽기 건너뜀'}{shape} · {'봇에 넘김 (WORKER_URL·RELAY_KEY 있음)' if E('WORKER_URL') and E('RELAY_KEY') else '그림자 모드 (봇에는 안 넘김)'}")
    ai_n, ai_z, ai_fail = 0, 0, []
    for src in srcs:
        k = str(src)
        if k not in last:   # 이 방 처음: 지금까지 글은 건너뛰고 기준점만 잡음 (옛 글이 한꺼번에 몰려가지 않게)
            msgs = await client.get_messages(src, limit=1)
            last[k] = fwd[k] = msgs[0].id if msgs else 0
            print('기준점 저장 (처음 보는 방)')
            continue
        fwd.setdefault(k, last[k])
        new = [m async for m in client.iter_messages(src, min_id=last[k], reverse=True, limit=200)]
        total += len(new)
        rows = []
        for m in new:
            text = (m.message or '').strip()
            if frm and m.sender_id not in frm:
                other += 1
                continue                      # 다른 회원 글: 글도 사진도 안 받음
            pic = keep and is_jpeg_media(m)
            if not text and not pic:
                empty += 1                    # 강사 글인데 글자도 JPEG 사진도 없음 (영상·스티커·파일 등)
                continue
            arrival = bool(text) and is_arrival(text)
            summary = bool(text) and (top is None or topic_of(m) == top) and bool(pat.search(text))
            if keep:
                row = {'src': src, 'id': m.id, 'kst': m.date.astimezone(KST).strftime('%Y-%m-%d %H:%M:%S'),
                       'topic': topic_of(m), 'reply_to': (m.reply_to.reply_to_msg_id if m.reply_to else None),
                       'kind': '종합분석' if summary else ('도착' if arrival else ''), 'text': text}
                if getattr(m, 'grouped_id', None):
                    row['album'] = m.grouped_id       # 여러 장 묶음: 같은 값끼리 한 글
                if pic:
                    ip, how = await save_photo(client, m)
                    if ip:
                        row['img'] = ip
                        pics += how == 'new'
                    else:
                        row['img_err'] = True
                        pic_fail += 1
                rows.append(row)
            if not text or m.id <= fwd[k] or not (summary or arrival):
                continue
            bot = bot or bot_username()
            for i in range(0, len(text), 4000):   # 텔레그램 한 메시지 4096자 제한
                out = await client.send_message(bot, text[i:i + 4000])
            fwd[k] = m.id
            sent += 1
            # 지연 측정 (총괄 지시 12/15): 글 올라온 시각 → 봇에 전달 → 봇이 나에게 보낸 답장(알림) 시각. 전부 텔레그램 시각.
            lag = await measure(client, bot, out, m.date)
            lags.append(lag)
            if keep and rows and rows[-1]['id'] == m.id:
                rows[-1].update(lag)
            arr += arrival and not summary
            await asyncio.sleep(2)
        if new:
            fwd[k] = max(fwd[k], new[-1].id)
        if keep and rows and not save_posts(rows):
            fail = True          # last를 안 올림 → 다음 실행에 다시 읽어 저장 (봇에는 fwd 때문에 두 번 안 감)
            continue
        saved += len(rows)
        if new:
            last[k] = max(last[k], new[-1].id)
        if keep and akey:
            try:
                a, b, c = await ai_shadow(client, src, rows, st, akey)
                ai_n += a; ai_z += b; ai_fail += c
            except Exception as e:   # 어떤 오류도 글 내용을 로그에 내지 않음
                ai_fail.append((0, type(e).__name__))
    if ai_fail:   # 동령 1:1 봇 대화로만 (글 번호·이유 종류)
        notify('⚠ Claude 글 읽기 실패' + (' (봇에는 두 번째 실패 때 \'읽기 실패\' 한 줄만 감)' if E('WORKER_URL') and E('RELAY_KEY') else ' (그림자 모드 — 봇 자리에는 영향 없음)') + ': ' + ', '.join(f'#{i} {w}' for i, w in ai_fail[:10]) + ' — 다음 실행에서 1번 더 시도')
    if fail and not st.get('fail'):   # 처음 실패했을 때만 알림 (10분마다 쏟아지지 않게)
        notify('⚠ 종합분석 자동 전달: dr-lab posts/ 저장 실패 (DRLAB_TOKEN 권한·만료 확인). 다음 실행에 다시 시도해요.')
    st['fail'] = fail
    json.dump(st, open(ST, 'w'))
    await client.disconnect()
    for x in lags:   # 숫자만 (공개 로그)
        print(f"지연: 글→전달 {x['lag_fwd_min']}분 · 글→봇 첫 답 {x['lag_reply1_min']}분 · 글→봇 마지막 답 {x['lag_reply_min']}분")
    print(f'새 글 나눔: 강사 아닌 글 {other}개 · 강사 글인데 글자·사진 없음 {empty}개')   # 숫자만
    print(f'새 글 {total}개 확인, 전달 {sent}개 (도착 알림 {arr}), 저장 {saved}개, 사진 {pics}장'
          + (f' (사진 실패 {pic_fail})' if pic_fail else '')
          + ('' if keep else ' — DRLAB_TOKEN 없음, 저장 안 함') + (' · 저장 실패' if fail else ''))
    if akey:
        print(f'Claude 읽기 {ai_n}개 · 자리 {ai_z}개 · 실패 {len(ai_fail)}개')
        print(f"Claude→봇: {'켜짐' if E('WORKER_URL') and E('RELAY_KEY') else '꺼짐 (그림자 모드)'} · 못 보낸 글 {len(st.get('bot_retry', []))}개")
        if claude_read.FAIL_CODES:   # 상태 숫자/응답 길이만 (403/2B = 워커가 열쇠 거절 · 400 = 보낸 모양 거절 · 0 = 접속 실패 · -1 = 시간 초과)
            print('봇 전달 실패 응답:', ' '.join(str(c) for c in claude_read.FAIL_CODES[:20]))


asyncio.run(main())
