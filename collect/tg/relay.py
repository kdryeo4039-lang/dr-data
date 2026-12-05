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
상태: relay_state/last.json (actions/cache로 보관)
"""
import asyncio, json, os, re, sys, urllib.request, urllib.parse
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
    total, sent, bot = 0, 0, None
    for src in srcs:
        k = str(src)
        if k not in last:   # 이 방 처음: 지금까지 글은 건너뛰고 기준점만 잡음 (옛 글이 한꺼번에 몰려가지 않게)
            msgs = await client.get_messages(src, limit=1)
            last[k] = msgs[0].id if msgs else 0
            print('기준점 저장 (처음 보는 방)')
            continue
        new = [m async for m in client.iter_messages(src, min_id=last[k], reverse=True, limit=200)]
        total += len(new)
        for m in new:
            last[k] = max(last[k], m.id)
            text = (m.message or '').strip()
            if not text or (frm and m.sender_id not in frm) or (top is not None and topic_of(m) != top) or not pat.search(text):
                continue
            bot = bot or bot_username()
            for i in range(0, len(text), 4000):   # 텔레그램 한 메시지 4096자 제한
                await client.send_message(bot, text[i:i + 4000])
            sent += 1
            await asyncio.sleep(2)
    json.dump(st, open(ST, 'w'))
    await client.disconnect()
    print(f'새 글 {total}개 확인, 전달 {sent}개')


asyncio.run(main())
