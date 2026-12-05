"""텔레그램 유저봇 로그인 — 내 컴퓨터에서 딱 한 번 실행.

하는 일
  1) 내 텔레그램 계정으로 로그인 (전화번호·인증코드·2단계 비밀번호는 이 창에 내가 직접 입력)
  2) 로그인 열쇠(세션 문자열)를 tg_session.txt 파일에 저장  → GitHub 비밀 값 TG_SESSION 에 붙여넣기
  3) 내가 들어가 있는 단체방 목록을 보여주고, 고른 방의 "글쓴이 · 토픽" 개수만 보여줌 (글 내용은 안 보여줌)

주의
  - tg_session.txt 는 내 계정 전체를 여는 열쇠. Claude 포함 누구에게도 보내지 말고, GitHub에 붙여넣은 뒤 지울 것.
  - 세션을 끊고 싶으면: 텔레그램 → 설정 → 기기(Devices) → "dr-relay" 세션 종료.

실행
  pip install telethon
  python login_local.py
"""
import asyncio, collections
from telethon import TelegramClient
from telethon.sessions import StringSession


async def main():
    print('my.telegram.org → API development tools 에서 만든 값을 넣으세요.')
    api_id = int(input('api_id: ').strip())
    api_hash = input('api_hash: ').strip()
    client = TelegramClient(StringSession(), api_id, api_hash, device_model='dr-relay', app_version='1.0')
    await client.start()   # 전화번호 → 인증코드 → (있으면) 2단계 비밀번호를 여기서 직접 입력
    me = await client.get_me()
    with open('tg_session.txt', 'w', encoding='utf-8') as f:
        f.write(client.session.save())
    print(f'\n로그인 완료: {me.first_name} (내 ID {me.id})')
    print('→ tg_session.txt 안의 긴 문자열을 GitHub 비밀 값 TG_SESSION 에 붙여넣고, 파일은 지우세요.\n')

    groups = []
    async for d in client.iter_dialogs():
        if d.is_group or d.is_channel:
            groups.append(d)
    for i, d in enumerate(groups):
        print(f'{i:3d}. {d.title}  (ID {d.id})')
    k = input('\n강사 종합분석이 올라오는 방 번호를 고르세요 (그냥 Enter = 끝내기): ').strip()
    if not k:
        return
    d = groups[int(k)]
    who, topic = collections.Counter(), collections.Counter()
    async for m in client.iter_messages(d.entity, limit=300):
        s = await m.get_sender()
        name = getattr(s, 'title', None) or ' '.join(filter(None, [getattr(s, 'first_name', ''), getattr(s, 'last_name', '')])) or '?'
        who[(name, m.sender_id)] += 1
        r = m.reply_to
        t = (r.reply_to_top_id or r.reply_to_msg_id) if (r and getattr(r, 'forum_topic', False)) else 0
        topic[t] += 1
    print(f'\n[{d.title}] 최근 300개 글 — 글쓴이 (이름, ID): 개수')
    for (n, sid), c in who.most_common(10):
        print(f'  {n}  ID {sid}: {c}')
    print('토픽 ID: 개수 (0 = 토픽 없음/일반)')
    for t, c in topic.most_common(10):
        print(f'  {t}: {c}')
    print(f'\n→ Claude에게는 방 ID {d.id}, 강사 글쓴이 ID, 종합분석 토픽 ID 숫자만 알려주세요.')


asyncio.run(main())
