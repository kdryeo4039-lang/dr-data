/* DR 강사 자리 봇 — Cloudflare Worker (무료 플랜)
 *
 * 하는 일
 *  1) 텔레그램으로 전달받은 강사 글(종합분석 등)에서 롱·숏 가격 자리를 뽑아 비공개 저장소(KV)에 등록
 *  2) 매분: 가격이 자리 근처(기본 1.5%)에 오면 주문서 알림
 *  3) 매시 정각 직후: 1H 마감 확인(꼬리는 자리에 닿고 몸통은 자리 안에서 마감) → "진입 검토" + 주문서
 *                    1H가 자리 밖에서 마감 → "자리 깨짐, 미체결 주문 취소"
 *  4) 주문서 = 1R 정액 수량 · Gate 계약 수 · 추천 레버리지 · 증거금 · 손절(1H 박스 바깥) · 익절(반대편 강사 자리 또는 2R/4R)
 *  5) 시험 신호: 자리에서 CPR 근사(직전 반대색 봉을 몸통으로 덮고 거래량은 직전 봉의 0.7배 이하) 1H 마감 → 1R 주문서 (/시험 반 으로 ½R)
 *  6) 진입 검토 알림에 공부방용 기록 초안(2강 형식: 피보·매물대·정액매매)을 같이 보냄 · /기록 번호 로 다시 받기
 *  7) 자동매매(/자동 켜기): 5번 '진입 검토' 신호에서만 Gate에 시장가 진입 + 하드 손절 + 2R·4R 익절을 넣고 따라감.
 *     기본 테스트넷. 실계좌는 변수 GATE_NET=live + /자동 실계좌 확인 둘 다 필요. 꺼져 있으면 예전처럼 주문서만 보냄.
 *  8) (12/17 동령 승인) 자리 승인제: 강사 글에서 읽은 자리는 '대기'로 등록 → /승인 한 것만 자동 주문 대상. /추가 자리는 바로 대상.
 *     지정가 진입: 승인 + 무효화선 있는 자리는 자리마다 '지정가'(자리 끝 지정가 + 하드 손절)와 '마감'(1H 마감 시장가)을 고름.
 *
 * 필요한 설정 (Cloudflare 대시보드 → 이 Worker → 설정)
 *  - KV 바인딩: 이름 DR
 *  - (선택) Workers AI 바인딩: 이름 AI → 강사 글을 AI가 읽고 자리를 뽑음 (없으면 단어 규칙으로)
 *  - 비밀 값: TG_TOKEN(봇 토큰), WEBHOOK_SECRET(아무 긴 문자열), TG_CHAT(내 채팅 ID, /id 로 확인), NTFY_TOPIC(선택),
 *             SITE_KEY(선택: 사이트 차트에 자리를 띄울 때 쓰는 키, 아무 긴 문자열)
 *             GH_DISPATCH(선택: dr-data 'Actions 읽기·쓰기'만 있는 GitHub 토큰 → 10분마다 유저봇 실행. 없으면 GitHub 예약 실행만)
 *             GATE_KEY·GATE_SECRET(선택: 자동매매 — 선물 거래 권한만, 출금 권한 없는 키) · 변수 GATE_NET(live면 실계좌, 없으면 테스트넷)
 *  - 트리거 → Cron: * * * * *
 *  - 처음 한 번: https://<워커 주소>/setup?key=<WEBHOOK_SECRET> 열기 → 텔레그램 웹훅 연결
 */

const GATE = 'https://api.gateio.ws/api/v4/futures/usdt/';
const FM = 0.0002, FT = 0.0005;
const DEF = { seed: 3685, risk: 1, r1: 18.5, ctr: 'half', near: 1.5, c: 'BTC_USDT', life: 96, postZones: 'off', claudeZones: 'on', autoAp: 'off', cprR: 0.7, testR: 1, auto: 'off', autoMax: 3, autoLoss: 2 };

export default {
  async fetch(req, env, ctx) {
    CUR_ENV = env;
    const u = new URL(req.url);
    if (u.pathname === '/setup') {
      if (!env.WEBHOOK_SECRET || u.searchParams.get('key') !== env.WEBHOOK_SECRET) return new Response('key가 맞지 않아요', { status: 403 });
      const r = await tg(env, 'setWebhook', { url: `${u.origin}/tg`, secret_token: env.WEBHOOK_SECRET, allowed_updates: ['message', 'callback_query'] });
      return new Response('웹훅 연결: ' + JSON.stringify(r), { headers: { 'content-type': 'text/plain; charset=utf-8' } });
    }
    if (u.pathname === '/tg' && req.method === 'POST') {
      if (!env.WEBHOOK_SECRET || req.headers.get('X-Telegram-Bot-Api-Secret-Token') !== env.WEBHOOK_SECRET) return new Response('no', { status: 403 });
      const up = await req.json().catch(() => null);
      const m = up && up.message && up.message.chat ? up.message : null;
      // AI 해석이 수십 초 걸릴 수 있어 텔레그램에는 바로 답하고 뒤에서 처리
      const job = m ? onMessage(env, m).catch(e => say(env, '오류: ' + e.message, m.chat.id))
        : up && up.callback_query ? onButton(env, up.callback_query).catch(() => {}) : null;
      if (job) { if (ctx && ctx.waitUntil) ctx.waitUntil(job); else await job; }
      return new Response('ok');
    }
    if (u.pathname === '/claude' && req.method === 'POST') {   // 12/19 (동령 승인): 유저봇이 Claude가 읽은 자리만 보냄 (RELAY_KEY)
      if (!env.RELAY_KEY || req.headers.get('X-Relay-Key') !== env.RELAY_KEY) return new Response('no', { status: 403 });
      const b = await req.json().catch(() => null);
      if (!b || !(+b.post > 0)) return new Response('bad', { status: 400 });
      const job = onClaude(env, b).catch(e => say(env, 'Claude 자리 받기 오류: ' + String(e.message || e).slice(0, 120)));
      if (ctx && ctx.waitUntil) ctx.waitUntil(job); else await job;
      return new Response('ok');
    }
    if (u.pathname === '/zones') {   // 사이트 차트용: 등록된 자리 목록 (SITE_KEY 필요, 유료 자리라 키 없으면 안 줌)
      const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': 'X-Key', 'access-control-allow-methods': 'GET, OPTIONS', 'cache-control': 'no-store' };
      if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: cors });
      if (!env.SITE_KEY || req.headers.get('X-Key') !== env.SITE_KEY) return new Response('no', { status: 403, headers: cors });
      const cfg = await cfgOf(env), now = Date.now() / 1000;
      const Z = (await getJ(env, 'zones', [])).filter(z => z.exp > now && z.st !== 'done')
        .map(z => ({ id: z.id, sd: z.sd, lo: z.lo, hi: z.hi, txt: z.txt, st: z.st, own: !!z.own, t: z.t, exp: z.exp, ln: z.ln || null, inv: z.inv || null, ap: apOf(z), how: howOf(z) }));
      const T = await getJ(env, 'trades', []);
      return new Response(JSON.stringify({ c: cfg.c, zones: Z, now, trades: T, seed: cfg.seed, risk: cfg.risk }), { headers: { ...cors, 'content-type': 'application/json; charset=utf-8' } });
    }
    if (u.pathname === '/scen') {   // 사이트 시나리오 탭: 보관한 강사 글 (SITE_KEY 필요)
      const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': 'X-Key', 'access-control-allow-methods': 'GET, OPTIONS', 'cache-control': 'no-store' };
      if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: cors });
      if (!env.SITE_KEY || req.headers.get('X-Key') !== env.SITE_KEY) return new Response('no', { status: 403, headers: cors });
      return new Response(JSON.stringify({ scen: await getJ(env, 'scen', []) }), { headers: { ...cors, 'content-type': 'application/json; charset=utf-8' } });
    }
    return new Response('DR 강사 자리 봇', { headers: { 'content-type': 'text/plain; charset=utf-8' } });
  },
  async scheduled(ev, env, ctx) { CUR_ENV = env; ctx.waitUntil(cronRun(env)); ctx.waitUntil(relayKick(env, ev)); },
};

/* ---------- 텔레그램 ---------- */
async function tg(env, method, body) {
  const r = await fetch(`https://api.telegram.org/bot${env.TG_TOKEN}/${method}`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
  return r.json().catch(() => ({}));
}
async function say(env, text, chat, markup) {
  const id = chat || env.TG_CHAT;
  if (id) await tg(env, 'sendMessage', { chat_id: id, text: text.slice(0, 4000), disable_web_page_preview: true, ...(markup ? { reply_markup: markup } : {}) });
}
/* 12/19 (동령): [대기] 자리 알림 — 맨 위 '자동 주문 안 나감', [승인] 버튼, 손 일지 버튼은 맨 아래 따로, 주문서는 접어서(텔레그램 펼치는 인용) */
const escH = x => String(x).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
async function waitAlert(env, z, sh, title, line2, kind, how, pri = 4) {
  const plan = sh.pass ? '' : `손절 ${fmt(sh.SL)} · 1차 ${fmt(sh.tp1)} · 2차 ${fmt(sh.tp2)} · 1R ${sh.R1.toFixed(2)} USD`;
  const top = [`⏸ 자동 주문 안 나감 — 승인하려면 아래 [승인] 버튼`, `🔔 ${title}`, zLine(z), z.src ? `📄 근거: 「${String(z.src).slice(0, 120)}」` : '', line2, plan].filter(Boolean);
  const pk = sh.pass ? null : await planButtons(env, z, sh, kind, how);
  const kb = { inline_keyboard: [...apKb(z), ...(pk ? pk.inline_keyboard : [])] };
  const html = `<b>${escH(top[0])}</b>\n${top.slice(1).map(escH).join('\n')}\n<blockquote expandable>${escH(String(sh.text).slice(0, 2500))}</blockquote>`;
  const id = env.TG_CHAT; let r = null;
  if (id) r = await tg(env, 'sendMessage', { chat_id: id, text: html, parse_mode: 'HTML', disable_web_page_preview: true, reply_markup: kb });
  if (id && !(r && r.ok)) await say(env, top.join('\n') + '\n\n' + sh.text, null, kb);   // HTML이 거절되면 글자 그대로
  if (env.NTFY_TOPIC) await fetch('https://ntfy.sh/', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ topic: env.NTFY_TOPIC, title, message: top.slice(2).join('\n').slice(0, 1500), priority: pri }) }).catch(() => {});
}
const isWaitZ = z => !z.own && !z.watch && apOf(z) === 'wait';
/* 12/19 테스트넷 자동 승인: 켜져 있고 + 실계좌 아님(두 겹). 대상 = Claude 자리(cz) · ⚠ 없음 · 관찰 아님 · noAuto 아님 · 손으로 넣은 자리 아님 */
const autoApOn = (env, cfg) => cfg.autoAp === 'on' && !isLive(env);
const autoApOk = z => !!z.cz && !z.own && !z.watch && !z.noAuto && !isFlag(z) && apOf(z) === 'wait';
// [❌ #3 삭제] 버튼: 잘못 읽은 자리를 바로 지움
async function onButton(env, q) {
  const chat = String(q.message && q.message.chat && q.message.chat.id);
  if (q.from && String(q.from.id) !== String(env.TG_CHAT)) return tg(env, 'answerCallbackQuery', { callback_query_id: q.id });
  if (!env.TG_CHAT || chat !== String(env.TG_CHAT)) return tg(env, 'answerCallbackQuery', { callback_query_id: q.id, text: '등록된 채팅이 아니에요' });
  const tm = /^(pl|tr):(\w+):(\w+)$/.exec(q.data || '');
  if (tm) return onTrade(env, q, tm[2], tm[3]);
  const wm = /^(wap|wno):(\d+)$/.exec(q.data || '');
  if (wm) {   // 12/19 (동령 22:48): 관찰 자리 → 진입 자리 승인은 한 번 더 확인
    const Z = await getJ(env, 'zones', []), z = Z.find(x => x.id === +wm[2]);
    await tg(env, 'answerCallbackQuery', { callback_query_id: q.id, text: !z ? `#${wm[2]}는 이제 없어요` : wm[1] === 'wno' ? '취소했어요' : '한 번 더 확인해 주세요' });
    if (!z) return;
    if (wm[1] === 'wno') return say(env, `#${z.id} 관찰 자리 그대로 둬요 (승인 안 함).`);
    return watchAsk(env, z);
  }
  const am = /^ap:(\d+):(c|l)(:w)?$/.exec(q.data || '');
  if (am) {   // 12/17 승인 버튼 (:w = 관찰 자리 확인 버튼)
    const Z = await getJ(env, 'zones', []), z = Z.find(x => x.id === +am[1]);
    if (!z) return tg(env, 'answerCallbackQuery', { callback_query_id: q.id, text: `#${am[1]}는 이제 없어요` });
    const msg = await approve(env, Z, z, am[2] === 'l' ? 'limit' : 'close', { watchOk: !!am[3] });
    await tg(env, 'answerCallbackQuery', { callback_query_id: q.id, text: msg.includes('✅ 승인') ? `#${z.id} 승인` : '승인 안 됨' });
    return say(env, msg);
  }
  const m = /^del:(\d+)$/.exec(q.data || '');
  if (!m) return tg(env, 'answerCallbackQuery', { callback_query_id: q.id });
  const id = +m[1], Z = await getJ(env, 'zones', []), z = Z.find(x => x.id === id);
  if (z) { await putJ(env, 'zones', Z.filter(x => x.id !== id)); await limitCancel(env, id, '자리 지움'); }
  await tg(env, 'answerCallbackQuery', { callback_query_id: q.id, text: z ? `#${id} 지웠어요` : `#${id}는 이미 없어요` });
  if (z) await say(env, `🗑 #${id} ${z.sd} ${fmt(z.lo)}${z.hi !== z.lo ? '~' + fmt(z.hi) : ''} 지웠어요. 남은 자리 ${Z.length - 1}개`);
}
async function push(env, title, text, pri = 4, markup = null) {
  await say(env, `🔔 ${title}\n\n${text}`, null, markup);
  if (env.NTFY_TOPIC) await fetch('https://ntfy.sh/', { method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ topic: env.NTFY_TOPIC, title, message: new TextDecoder().decode(new TextEncoder().encode(text).slice(0, 3800)), priority: pri }) }).catch(() => {});
}

/* ---------- 1분 감시 실행 기록: 10분에 한 번 '돌았다' 표시, 오류는 바뀔 때만 저장 (KV 쓰기 하루 한도 1000 안에서) ---------- */
async function cronRun(env) {
  const now = Date.now() / 1000; let err = null;
  try { await tick(env); } catch (e) { err = String((e && (e.stack || e.message)) || e).slice(0, 600); }
  try {
    const c = await getJ(env, 'cron', {});
    if (err ? err !== c.err : !c.t || now - c.t >= 600) { c.t = now; if (err) { c.err = err; c.errT = now; } else c.ok = now; await putJ(env, 'cron', c); }
  } catch (e) {}
}

/* ---------- 유저봇 깨우기: GitHub 예약 실행은 1~2시간씩 밀려서, 10분마다(분 끝자리 3) 워커가 tg-relay를 직접 실행시킴 ----------
 * 비밀 값 GH_DISPATCH = dr-data 'Actions 읽기·쓰기'만 있는 GitHub 토큰. 없으면 아무것도 안 함.
 * KV 쓰기는 결과가 바뀔 때만 (하루 한도 1000) → /상태에 '유저봇 호출' 줄로 보임 */
async function relayKick(env, ev) {
  if (!env.GH_DISPATCH || new Date(ev.scheduledTime).getUTCMinutes() % 10 !== 3) return;
  let ok = false, why = '';
  try {
    const r = await fetch('https://api.github.com/repos/kdryeo4039-lang/dr-data/actions/workflows/tg-relay.yml/dispatches', {
      method: 'POST', body: JSON.stringify({ ref: 'main' }),
      headers: { authorization: 'Bearer ' + env.GH_DISPATCH, accept: 'application/vnd.github+json', 'user-agent': 'dr-zone-bot', 'x-github-api-version': '2022-11-28' } });
    ok = r.status === 204; if (!ok) why = 'HTTP ' + r.status;
  } catch (e) { why = String(e.message || e).slice(0, 80); }
  try {
    const k = await getJ(env, 'relay', {}), now = Date.now() / 1000;
    if (ok !== k.ok || (ok && now - (k.t || 0) >= 3600)) {
      if (!ok && k.ok !== false) await say(env, `⚠ 유저봇 호출 실패 (${why}) — GH_DISPATCH 토큰 권한·만료 확인. 그동안은 GitHub 예약 실행(1~2시간 늦음)만 돌아요.`);
      await putJ(env, 'relay', { ok, t: now, why });
    }
  } catch (e) {}
}

/* ---------- 아침 생존 알림: 매일 cfg.hb시(KST)에 한 번 — 이게 안 오면 봇이 멈춘 것 ---------- */
async function morning(env, cfg, Z, now) {
  const k = new Date((now + 9 * 3600) * 1000), day = k.toISOString().slice(0, 10), hb = cfg.hb ?? 8;
  if (k.getUTCHours() !== hb) return;
  if ((await env.DR.get('hb')) === day) return;
  await env.DR.put('hb', day);
  const st = await getJ(env, 'st', { lastBar: 0 }), T = await getJ(env, 'trades', []);
  const live = Z.filter(z => z.exp > now && z.st !== 'done'), open = T.filter(t => t.st === 'open');
  const kst = t => new Date((t + 9 * 3600) * 1000).toISOString().slice(5, 16).replace('T', ' ');
  const lastChk = st.lastBar ? st.lastBar + 3600 : 0, stale = !lastChk || now - lastChk > 2 * 3600;
  let mkt = '';
  try { const mk = await market(cfg.c); mkt = `현재가 ${fmt(mk.last)} · 날봉 ${mk.core.name}\n1H 녹색선 ${fmt(mk.safe['1H'])} · 4H 녹색선 ${fmt(mk.safe['4H'])}`; } catch (e) { mkt = `시세 못 받음 (${String(e.message || e).slice(0, 60)})`; }
  await say(env, [`☀️ 봇 정상 작동 중 (${day})`,
    `마지막 1H 점검: ${lastChk ? kst(lastChk) : '없음'}${stale ? ' ⚠ 2시간 넘게 점검이 없어요 — Gate 오류이거나 봇이 멈췄을 수 있어요' : ''}`,
    mkt,
    `감시 중 자리 ${live.length}개${live.length ? '\n' + live.map(z => '· ' + zLine(z)).join('\n') : ' — 오늘 종합분석 붙여넣기 잊지 마세요'}`,
    `진행 중 매매 ${open.length}건${open.length ? ' (/일지 로 버튼 다시 받기)' : ''}`].join('\n\n'));
}

/* ---------- 저장소 ---------- */
const getJ = async (env, k, d) => { const v = await env.DR.get(k); return v ? JSON.parse(v) : d; };
const putJ = (env, k, v) => env.DR.put(k, JSON.stringify(v));
/* 동령 규칙 원장(프로젝트 문서 00_동령규칙_원장, 12/15 23:11)을 봇에 강제 — 2번 채팅
 *  처음 시드 3,685 · 1R = 37 USD · 지금은 초반 단계 → '매매 1번 위험' 18.5 USD 정액 (시드·잔고와 무관, 낮추기만 가능)
 *  역추세·엇갈린 자리 = 그 절반(9.25) · 하루 최대 3건 · 하루 손실 −2 × 18.5 = 37 USD면 정지 · 누적 −15 × 18.5 = 277.5 USD면 자동 진입 멈춤
 *  한도는 R이 아니라 USD로 셈 (절반 크기 매매의 손실이 −1R로 부풀려 세지지 않게)
 *  3연패 → 매매 1번 위험 절반 (같은 계좌(테스트넷/실계좌) 끝난 매매 기준). 2연승이면 복귀 — 사이트 계산기와 같은 기준, 원장엔 해제 조건 없음(확인 필요)
 *  단계가 바뀌면(초반 → 1R 37 USD) 원장을 먼저 고치고 RULE.r1을 바꿈 */
const RULE = { r1: 18.5, max: 3, loss: 2, cum: 15 };
const cfgOf = async env => {
  const c = Object.assign({}, DEF, await getJ(env, 'cfg', {}));
  if (c.life === 72 && !c.lifeSet) c.life = 96;   // 예전 저장값(72시간) → 4일로 (백테스트: 4일이 건수 2배, 건당 수익 유지)
  c.r1 = Math.min(+c.r1 || RULE.r1, RULE.r1); c.autoMax = Math.min(+c.autoMax || RULE.max, RULE.max); c.autoLoss = Math.min(+c.autoLoss || RULE.loss, RULE.loss);
  const net = isLive(env) ? 'live' : 'test', T = (await getJ(env, 'trades', [])).filter(t => t.st === 'done' && (t.net || 'test') === net && isFinite(t.R));
  let half = false, lr = 0, wr = 0;   // 3연패면 절반, 그 뒤 2연승이면 복귀 (사이트 계산기 streak()와 같은 기준 — 원장엔 해제 조건이 없어 확인 필요)
  T.forEach(t => { if (t.R < 0) { lr++; wr = 0; if (lr >= 3) half = true; } else if (t.R > 0) { wr++; lr = 0; if (half && wr >= 2) half = false; } });
  const cum = T.filter(t => (t.tout || t.tin || 0) >= (c.cumFrom || 0)).reduce((a, t) => a + (isFinite(t.usd) ? t.usd : t.R * (t.R1 || RULE.r1)), 0);   // USD
  Object.defineProperty(c, '_rs', { value: { half, cum, net }, enumerable: false });   // 저장 안 됨
  return c;
};
const r1Of = cfg => cfg.r1 * (cfg._rs && cfg._rs.half ? 0.5 : 1);
const dayCap = cfg => cfg.autoLoss * cfg.r1, cumCap = () => RULE.cum * RULE.r1;   // 하루 37 USD · 누적 277.5 USD
const usd = v => (v >= 0 ? '+' : '') + v.toFixed(2) + ' USD';

/* ---------- 메시지 처리 ---------- */
async function onMessage(env, m) {
  const chat = String(m.chat.id), text = (m.text || m.caption || '').trim();
  if (m.chat.type && m.chat.type !== 'private') return;                      // 단체방에서 온 명령은 무시 (방 사람 누구나 명령하는 걸 막음)
  if (!env.TG_CHAT) return (text === '/id' || text === '/start') ? say(env, `내 채팅 ID: ${chat}\nCloudflare 비밀 값 TG_CHAT에 이 숫자를 넣으세요.`, chat) : null;
  if (chat !== String(env.TG_CHAT)) return;                                     // 등록된 주인 말고는 아무 답도 안 함 (설정 노출·쿼터 낭비 방지)
  if (text === '/id' || text === '/start') return say(env, `내 채팅 ID: ${chat} (등록된 주인이에요)`, chat);
  const cfg = await cfgOf(env);
  const cmd = text.split(/\s+/);
  if (/^\/(도움|help)$/.test(cmd[0])) return say(env, HELP);
  if (/^\/(시드|seed)$/.test(cmd[0]) && +cmd[1] > 0) { cfg.seed = +cmd[1]; await putJ(env, 'cfg', cfg); return say(env, `시드 ${cfg.seed} USDT (증거금·레버리지 계산용) · 매매 1번 위험은 시드와 상관없이 ${cfg.r1} USD 정액 (원장: 초반 단계)`); }
  if (/^\/(리스크|risk|1R|1r)$/.test(cmd[0]) && +cmd[1] > 0) {
    if (+cmd[1] > RULE.r1) return say(env, `매매 1번 위험은 원장상 지금 ${RULE.r1} USD(초반 단계)가 최대예요 — 1R 37 USD 단계로 가려면 원장부터 바꿔야 해요 (조건: 실전 30건 이상·건당 +0.2R 이상·위반 10% 이하·멈춤선 미도달).`);
    cfg.r1 = +cmd[1]; await putJ(env, 'cfg', cfg); return say(env, `매매 1번 위험 = ${cfg.r1} USD 정액 · 하루 한도 ${dayCap(cfg).toFixed(2)} USD`); }
  if (/^\/(반대|ctr)$/.test(cmd[0]) && ['half', 'full', 'block', '½', '1', '막기'].includes(cmd[1])) {
    cfg.ctr = { '½': 'half', '1': 'full', '막기': 'block' }[cmd[1]] || cmd[1]; await putJ(env, 'cfg', cfg);
    return say(env, `날봉 반대 방향 자리: ${{ half: '½R', full: '1R', block: '알림 안 함' }[cfg.ctr]}`);
  }
  if (/^\/(점검|tick)$/.test(cmd[0])) {    // 1분 감시를 지금 한 번 직접 돌려서 결과·오류를 바로 보여줌
    try { await tick(env); const st = await getJ(env, 'st', {}); return say(env, `점검 한 번 돌림 ✅ 오류 없음\n마지막 1H 점검: ${st.lastBar ? new Date((st.lastBar + 3600 + 9 * 3600) * 1000).toISOString().slice(5, 16).replace('T', ' ') : '없음'}${st.err ? '\n1H 점검 중 오류: ' + st.err : ''}`); }
    catch (e) { return say(env, `점검 오류 ❌\n${String((e && (e.stack || e.message)) || e).slice(0, 900)}`); }
  }
  if (/^\/(상태|status)$/.test(cmd[0])) {
    const st = await getJ(env, 'st', { lastBar: 0 }), now = Date.now() / 1000, kst = t => t ? new Date((t + 9 * 3600) * 1000).toISOString().slice(5, 16).replace('T', ' ') : '없음';
    const late = !st.lastBar || now - (st.lastBar + 3600) > 2 * 3600;
    const cr = await getJ(env, 'cron', {}), rk = await getJ(env, 'relay', null), g4 = await getJ(env, 'g429', null), gl = await getJ(env, 'g429log', []);
    const g4l = g4 ? `\nGate 429 마지막: ${kst(g4.t)} ${g4.path}${g4.remain || g4.limit ? ` · 남은 ${g4.remain || '?'}/${g4.limit || '?'}` : ' · 남은 횟수 정보 없음'}${g4.retry ? ` · retry-after ${g4.retry}` : ''}` : '\nGate 429: 기록 없음';
    const mins = {}; for (const x of gl) { const m = new Date((x.t + 9 * 3600) * 1000).getUTCMinutes(), k = m === 0 ? ':00' : m === 1 ? ':01' : '그 밖'; mins[k] = (mins[k] || 0) + 1; }
    const gll = gl.length ? `\nGate 429 최근 ${gl.length}건 (분별 ${Object.entries(mins).map(([k, v]) => `${k} ${v}`).join(' · ')}):\n` + gl.slice(-8).map(x => `· ${kst(x.t)}:${String(new Date((x.t + 9 * 3600) * 1000).getUTCSeconds()).padStart(2, '0')} ${x.path} 남은 ${x.remain || '?'}/${x.limit || '?'}`).join('\n') : '';
    return say(env, g4l.trim() + gll + '\n' + `유저봇 호출(10분마다): ${!env.GH_DISPATCH ? 'GH_DISPATCH 없음 — 꺼짐' : !rk ? '아직 기록 없음' : rk.ok ? `정상 (${kst(rk.t)} 확인)` : `실패 ${rk.why} (${kst(rk.t)})`}\n1분 감시 마지막 기록: ${kst(cr.t)}${cr.ok ? ` (정상 ${kst(cr.ok)})` : ''}${cr.err ? `\n감시 오류 (${kst(cr.errT)}): ${cr.err.slice(0, 300)}` : ''}\n마지막 1H 점검: ${kst(st.lastBar && st.lastBar + 3600)} 봉 마감분 (처리 ${kst(st.done)})${late ? '\n⚠ 2시간 넘게 점검이 없어요 — 1분마다 감시(Cron)가 꺼졌거나 매번 오류로 멈추는 중' : ' ✅'}\n마지막 오류: ${st.err || '없음'}\n아침 알림: 매일 ${cfg.hb ?? 8}시`);
  }
  if (/^\/(아침|hb)$/.test(cmd[0]) && cmd[1] !== undefined && +cmd[1] >= 0 && +cmd[1] <= 23) { cfg.hb = +cmd[1]; await putJ(env, 'cfg', cfg); return say(env, `아침 생존 알림: 매일 ${cfg.hb}시 (한국 시간)`); }
  if (/^\/(시험|test)$/.test(cmd[0]) && ['반', '½', '0.5', '1'].includes(cmd[1])) { cfg.testR = cmd[1] === '1' ? 1 : 0.5; await putJ(env, 'cfg', cfg); return say(env, `시험 신호(CPR 근사) 크기: ${cfg.testR < 1 ? '½R' : '1R'}`); }
  if (/^\/(유효|life)$/.test(cmd[0]) && +cmd[1] > 0) { cfg.life = +cmd[1]; cfg.lifeSet = true; await putJ(env, 'cfg', cfg); return say(env, `새로 등록하는 자리는 ${cfg.life}시간 동안 감시해요.`); }
  if (cmd[0] === '/자동승인') {   // 12/19 (동령 23:37 승인): 테스트넷 자동 승인 — 실계좌에선 못 켬
    if (/^(켜기|on)$/.test(cmd[1] || '')) {
      if (isLive(env)) return say(env, '실계좌(GATE_NET=live)에서는 자동 승인을 켤 수 없어요. 실계좌 자동 승인 조건(총괄 맞음 30개 연속)은 따로예요.');
      cfg.autoAp = 'on'; await putJ(env, 'cfg', cfg);
      return say(env, '🤖 자동 승인 켰어요 (테스트넷만) — Claude가 읽은 자리 중 ⚠ 없는 것만, 마감 방식으로. 관찰·손으로 넣은 자리는 대상 아님. 끄기: /자동승인 끄기');
    }
    if (/^(끄기|off)$/.test(cmd[1] || '')) { cfg.autoAp = 'off'; await putJ(env, 'cfg', cfg); return say(env, '자동 승인 껐어요 — 새 자리는 [대기]로만 들어와요 (이미 자동 승인된 자리는 그대로, 빼려면 /대기 번호)'); }
    return say(env, `자동 승인: ${autoApOn(env, cfg) ? '켜짐 (테스트넷)' : cfg.autoAp === 'on' ? '켜져 있지만 실계좌라 안 씀' : '꺼짐'}\n/자동승인 켜기 · /자동승인 끄기`);
  }
  if (/^\/(클자리|claudezones)$/.test(cmd[0])) {   // 12/19: 유저봇이 보낸 Claude 자리 등록 켜기·끄기 (기본 켜짐)
    if (/^(켜기|on)$/.test(cmd[1] || '')) cfg.claudeZones = 'on'; else if (/^(끄기|off)$/.test(cmd[1] || '')) cfg.claudeZones = 'off';
    else return say(env, `Claude가 읽은 자리 → [대기] 등록: ${cfg.claudeZones === 'off' ? '꺼짐' : '켜짐'}\n/클자리 켜기 · /클자리 끄기`);
    await putJ(env, 'cfg', cfg); return say(env, `Claude가 읽은 자리 등록 ${cfg.claudeZones === 'off' ? '껐어요' : '켰어요 — [대기]로만 등록, 승인은 동령 손'}`);
  }
  if (/^\/(글자리|postzones)$/.test(cmd[0])) {   // 12/19 (동령): 강사 글에서 봇 안 AI·낱말 규칙으로 자리 만들기 — 기본 꺼짐
    if (/^(켜기|on)$/.test(cmd[1] || '')) cfg.postZones = 'on'; else if (/^(끄기|off)$/.test(cmd[1] || '')) cfg.postZones = 'off';
    else return say(env, `강사 글 → 자리 만들기: ${cfg.postZones === 'on' ? '켜짐' : '꺼짐'}\n/글자리 켜기 · /글자리 끄기 (꺼져 있으면 강사 글은 받기만 하고 자리를 안 만들어요. /추가 자리·자동매매는 그대로)`);
    await putJ(env, 'cfg', cfg); return say(env, `강사 글 → 자리 만들기 ${cfg.postZones === 'on' ? '켰어요 ⚠ 봇 안 AI가 지난 일·조건 문장을 자리로 읽을 수 있어요' : '껐어요 — 강사 글은 받기만 해요'}`);
  }
  if (/^\/(설정|cfg)$/.test(cmd[0])) return say(env, `시드 ${cfg.seed} · 매매 1번 위험 ${r1Of(cfg).toFixed(2)} USD 정액 (초반 단계)${cfg._rs.half ? ' (3연패 → 절반)' : ''} · 하루 한도 −${dayCap(cfg).toFixed(2)} USD · 누적 멈춤 −${cumCap().toFixed(2)} USD · 반대 방향 ${cfg.ctr} · 근접 ${cfg.near}% · 자리 유효 ${cfg.life}시간 (승인 안 한 [대기]는 24시간) · 강사 글 → 자리 ${cfg.postZones === 'on' ? '켜짐' : '꺼짐'} · Claude 자리 ${cfg.claudeZones === 'off' ? '꺼짐' : '켜짐'} · 자동 승인 ${autoApOn(env, cfg) ? '켜짐(테스트넷)' : '꺼짐'} · 시험 신호 CPR 근사 거래량 ${cfg.cprR}배 이하 ${cfg.testR < 1 ? '½R' : '1R'} · ${cfg.c}`);
  if (cmd[0] === '/누적') {   // 원장: 누적 −277.5 USD(−15 × 18.5)면 멈춤 → 1개월 쉬고 복기 뒤 다시. 테스트넷→실계좌로 넘어갈 때도 씀
    if (cmd[1] === '초기화' && cmd[2] === '확인') { cfg.cumFrom = Date.now() / 1000; await putJ(env, 'cfg', cfg); return say(env, '누적 R을 지금부터 다시 셀게요. (지난 기록은 일지에 그대로 있어요)'); }
    return say(env, `${apSplit(await getJ(env, 'trades', []))}\n누적 ${usd(cfg._rs.cum)} (${cfg._rs.net === 'live' ? '실계좌' : '테스트넷'}) · −${cumCap().toFixed(2)} USD면 자동 진입 멈춤. 다시 세려면 '/누적 초기화 확인'`);
  }
  if (/^\/(자동|auto|정지|청산)$/.test(cmd[0])) return autoCmd(env, cfg, cmd);
  const Z = await getJ(env, 'zones', []);
  if (/^\/(자리|list)$/.test(cmd[0])) {
    const wk = Z.filter(z => z.watch).slice(0, 20).map(z => [{ text: `👀 #${z.id} ${z.sd} ${fmt(z.lo)} 관찰 → 승인`, callback_data: `wap:${z.id}` }]);   // 12/19: 관찰 자리 손 승인 버튼
    return say(env, Z.length ? Z.map(zLine).join('\n') : '등록된 자리가 없어요.', null, wk.length ? { inline_keyboard: wk } : null);
  }
  if (/^\/(삭제|del)$/.test(cmd[0])) {
    const ids = cmd.slice(1).map(Number); const left = cmd[1] === '전부' ? [] : Z.filter(z => !ids.includes(z.id));
    await putJ(env, 'zones', left);
    for (const z of Z) if (!left.includes(z)) await limitCancel(env, z.id, '자리 지움');
    return say(env, `${Z.length - left.length}개 지웠어요. 남은 자리 ${left.length}개`);
  }
  if (/^\/(승인|ok)$/.test(cmd[0])) {   // /승인 3 5 (마감 방식) · /승인 3 지정가
    const ids = cmd.slice(1).filter(x => +x > 0).map(Number), how = cmd.includes('지정가') ? 'limit' : 'close';
    if (!ids.length) return say(env, `형식: /승인 3 5 (1H 마감 시장가) · /승인 3 지정가 (자리 끝 지정가, 무효화선 있어야 함)\n대기 자리: ${Z.filter(z => apOf(z) === 'wait').map(z => '#' + z.id).join(' ') || '없음'}`);
    const out = [];
    for (const i of ids) { const z = Z.find(x => x.id === i); if (z && z.watch) { await watchAsk(env, z); continue; } out.push(z ? await approve(env, Z, z, how) : `#${i}는 없어요.`); }
    return out.length ? say(env, out.join('\n\n')) : null;
  }
  if (/^\/(대기|wait)$/.test(cmd[0])) {   // /대기 3 — 승인 취소 (자동 대상에서 뺌)
    const ids = cmd.slice(1).filter(x => +x > 0).map(Number), hit = Z.filter(z => ids.includes(z.id) && !z.own);
    if (!hit.length) return say(env, '형식: /대기 3 (승인 취소 — 알림은 오고 자동 주문만 안 함)');
    for (const z of hit) { z.ap = 'wait'; if (z.apBy === 'auto') z.apBy = 'back'; z.exp = Math.min(z.exp, Date.now() / 1000 + WAIT_LIFE); }
    await putJ(env, 'zones', Z);
    for (const z of hit) await limitCancel(env, z.id, '대기로 되돌림');
    return say(env, hit.map(zLine).join('\n') + '\n⏸ 대기로 돌렸어요 — 자동 주문 대상에서 빠짐.');
  }
  if (/^\/(방식|how)$/.test(cmd[0])) {   // /방식 3 지정가 · /방식 3 마감
    const z = Z.find(x => x.id === +cmd[1]), how = cmd[2] === '지정가' ? 'limit' : cmd[2] === '마감' ? 'close' : null;
    if (!z || !how) return say(env, '형식: /방식 3 지정가 · /방식 3 마감');
    if (z.own) return say(env, '내 자리는 자동 대상이 아니에요.');
    if (how === 'limit' && !z.inv) return say(env, `#${z.id}는 무효화선이 없어서 지정가 못 해요. 먼저 /무효 ${z.id} 가격`);
    if (how === 'limit' && cfg.stopFirst === 'no') return say(env, '지정가 방식은 막혀 있어요 — 거래소가 포지션 없을 때 손절 조건부를 거절했어요(/자동 연습 ⑧). /자동 연습 을 다시 돌려 \'받음\'이 나오면 풀려요.');   // F3
    const was = howOf(z); z.how = how; z.lpT = 0; await putJ(env, 'zones', Z);
    if (was === 'limit' && how !== 'limit') await limitCancel(env, z.id, '방식을 마감으로 바꿈');
    return say(env, `${zLine(z)}\n방식: ${how === 'limit' ? `지정가 (자리 끝 ${fmt(edgeOf(z))})` : '1H 마감 시장가'}${apOf(z) === 'ok' ? '' : '\n아직 [대기] — 자동 주문은 /승인 뒤부터'}`);
  }
  if (/^\/(추가|add)$/.test(cmd[0])) {   // /추가 숏 64500 65500
    const sd = cmd[1] === '롱' || cmd[1] === 'long' ? '롱' : '숏', lo = +cmd[2], hi = +(cmd[3] || cmd[2]);
    if (!(lo > 0)) return say(env, '형식: /추가 숏 64500 65500');
    return register(env, cfg, [{ sd, lo: Math.min(lo, hi), hi: Math.max(lo, hi), txt: '직접 추가' }], '직접 추가');
  }
  if (/^\/(내자리|mine)$/.test(cmd[0])) {   // /내자리 숏 64500 65500 피보 클러스터 + 4H OB
    const sd = cmd[1] === '롱' || cmd[1] === 'long' ? '롱' : '숏', lo = +cmd[2], hi = +(cmd[3] || cmd[2]);
    if (!(lo > 0)) return say(env, '형식: /내자리 숏 64500 65500 (뒤에 메모를 붙여도 돼요)');
    const memo = cmd.slice(+cmd[3] > 0 ? 4 : 3).join(' ') || '내가 그린 자리';
    return register(env, cfg, [{ sd, lo: Math.min(lo, hi), hi: Math.max(lo, hi), txt: memo, own: true }], '내 자리');
  }
  if (/^\/(무효|inv)$/.test(cmd[0])) {   // /무효 3 68400 — 그 자리의 판단 손절선(강사가 말한 무효화선)을 직접 지정
    const z = Z.find(x => x.id === +cmd[1]), v = +cmd[2];
    if (!z || !(v > 0)) return say(env, '형식: /무효 3 68400 (자리 번호, 그 아래·위로 1H 마감하면 틀린 가격)');
    const far = z.sd === '롱' ? z.lo : z.hi;
    if ((far - v) * (z.sd === '롱' ? 1 : -1) <= 0) return say(env, `#${z.id} ${z.sd} 자리의 무효화선은 자리 ${z.sd === '롱' ? '아래' : '위'}에 있어야 해요.`);
    z.inv = v; z.near = false; z.lpT = 0; await putJ(env, 'zones', Z);
    await limitCancel(env, z.id, '무효화선 바뀜 → 다음 1분 감시에서 새 손절로 다시 걸어요');
    let mk; try { mk = await market(cfg.c); } catch (e) { return say(env, `${zLine(z)}\n무효화선 ${fmt(v)}로 바꿨어요. (시세가 막혀 주문서만 못 만들었어요 — ${String(e.message).slice(0, 60)})`); }   // F7
    return say(env, `${zLine(z)}\n무효화선 ${fmt(v)}로 바꿨어요.\n\n${sheet(z, mk, cfg, Z, 'limit').text}`);
  }
  if (/^\/(녹색선|green)$/.test(cmd[0])) {   // /녹색선 → 값 보기 · /녹색선 숏 (1H·4H 둘 다) · /녹색선 숏 1H
    const mk = await market(cfg.c), L = mk.last;
    const sd = /롱|long/.test(cmd[1] || '') ? '롱' : /숏|short/.test(cmd[1] || '') ? '숏' : null;
    const tfs = cmd[2] ? [cmd[2].toUpperCase()].filter(t => t === '1H' || t === '4H') : ['1H', '4H'];
    if (!tfs.length) return say(env, '형식: /녹색선 숏 1H (또는 4H)');
    const view = ['1H', '4H', '날봉'].map(t => `${t} SAFE 녹색선 ${fmt(mk.safe[t])} (현재가보다 ${((mk.safe[t] / L - 1) * 100).toFixed(2)}%)`).join('\n');
    if (!sd) return say(env, `현재가 ${fmt(L)}\n${view}\n\n자리로 넣기: /녹색선 숏 (가격 위 선 = 저항) · /녹색선 롱 (가격 아래 선 = 지지) · /녹색선 숏 1H`);
    const add = [], skip = [];
    for (const t of tfs) {
      const v = mk.safe[t], ok = sd === '숏' ? v > L : v < L;
      if (!ok || Math.abs(v / L - 1) > 0.12) { skip.push(`${t} ${fmt(v)}`); continue; }
      const [lo, hi] = lineBand(v); add.push({ sd, lo, hi, ln: t, txt: `${t} SAFE 녹색선 (/녹색선으로 넣은 지표 선)` });
    }
    if (!add.length) return say(env, `${view}\n\n${sd} 자리로 넣을 선이 없어요 (${sd === '숏' ? '현재가 위' : '현재가 아래'}에 있는 선만 넣어요): ${skip.join(' · ')}`);
    return register(env, cfg, add, '녹색선', skip.length ? [`빠진 선 (방향이 안 맞거나 12% 넘게 멂): ${skip.join(' · ')}`] : []);
  }
  if (/^\/(일지|journal)$/.test(cmd[0])) {
    const T = await getJ(env, 'trades', []), open = T.filter(t => t.st !== 'done');
    if (cmd[1] === '자동승인') { const A2 = T.filter(t => t.apBy === 'auto'); return say(env, `자동 승인 건 ${A2.length}개\n${apSplit(T)}\n\n${A2.slice(-10).map(trLine).join('\n') || '아직 없어요'}`); }
    await say(env, `${summary(T)}\n\n${T.slice(-8).map(trLine).join('\n') || ''}`);
    for (const t of open) await say(env, `📒 ${trLine(t)}`, null, trKb(t));
    return;
  }
  if (/^\/(결과|res)$/.test(cmd[0])) {   // /결과 3 1.4 — 실제 체결 기준 R로 고치기
    const T = await getJ(env, 'trades', []), t = T.find(x => x.id === +cmd[1]), v = +cmd[2];
    if (!t || !isFinite(v)) return say(env, '형식: /결과 3 1.4 (일지 번호, 실제 결과 R)');
    t.R = v; t.usd = v * t.R1; t.st = 'done'; t.res = t.res || '직접 입력'; t.res += ' (고침)'; await putJ(env, 'trades', T);
    return say(env, `📒 ${trLine(t)}\n${summary(T)}`);
  }
  if (/^\/(기록|log)$/.test(cmd[0])) {   // /기록 3 — 3번 자리 공부방용 기록 초안 (지정가 기준)
    const z = Z.find(x => x.id === +cmd[1]);
    if (!z) return say(env, '형식: /기록 3 (자리 번호는 /자리 로 확인)');
    const mk = await market(cfg.c), sh = sheet(z, mk, cfg, Z, 'limit');
    return say(env, sh.pass ? sh.text : draft(z, mk, sh, '지정가'));
  }
  if (text.startsWith('/')) return say(env, HELP);
  // 12/15: 짧은 '도착 알림'("단기 지지구간 들어왔네요") = 이미 등록된 강사 자리에 지금 진입하라는 뜻 → 그 자리로 바로 진입(자동이면 주문)
  if (text.length <= 80 && /(구간|자리|지지|저항|OB|컨플)[^\n]{0,8}(들어왔|왔네|왔습|도착|닿았|진입)/.test(text)) {
    const mk = await market(cfg.c), L = mk.last;
    const want = /지지/.test(text) ? '롱' : /저항/.test(text) ? '숏' : null;
    const cand = Z.filter(z => !z.own && !z.watch && z.st !== 'done' && (!want || z.sd === want) && L >= z.lo * 0.997 && L <= z.hi * 1.003)
      .sort((a, b) => b.t - a.t);
    if (cand.length) {
      const z = cand[0], sh = sheet(z, mk, cfg, Z, 'market', L);
      const autoOn = autoZ(cfg, z) && howOf(z) === 'close';   // 12/17: 승인된 마감 방식 자리만 (지정가 자리는 이미 걸린 지정가로)
      await say(env, `📣 강사 도착 알림 → ${zLine(z)}
현재가 ${fmt(L)} (자리 안)${autoOn ? ' — 🤖 자동 주문' : cfg.auto === 'on' && apOf(z) === 'wait' ? ` — ⏸ 대기 자리라 자동 주문 안 함 (/승인 ${z.id})` : autoZ(cfg, z) ? ' — 지정가 방식 자리 (시장가 안 넣음)' : ''}

${sh.text}`);
      if (!sh.pass) { z.st = '진입 검토'; await putJ(env, 'zones', Z); if (autoOn) await autoEnter(env, cfg, z, sh, mk); }
      return;
    }
    // 자리 안이 아니면 아래 일반 해석으로 넘김 (새 자리일 수 있음)
  }
  // 그 밖의 글 = 강사 글로 보고 자리 해석
  const px = await lastPrice(cfg.c);
  const src = (m.forward_origin || m.forward_from_chat) ? '전달된 글' : '붙여넣은 글';
  if (cfg.postZones !== 'on') {   // 12/19 (동령): 기본 꺼짐 — 글만 보관하고 자리는 안 만듦 (/추가 자리·자동매매는 그대로)
    try { const SC = await getJ(env, 'scen', []); SC.push({ t: Math.floor(Date.now() / 1000), px, text: text.slice(0, 12000) }); await putJ(env, 'scen', SC.slice(-30)); } catch (e) { }
    return say(env, `📥 ${src} 받음 (${text.length}자) — 글에서 자리 만들기는 꺼져 있어요 (/글자리)`);
  }
  // 12/8 고침: 긴 글은 AI가 30초를 넘겨 Cloudflare가 뒤 작업을 말없이 끊었음(봇 먹통) → 먼저 받았다고 답하고, AI는 시간 제한
  await say(env, `📥 ${src} 받았어요 (${text.length}자). 자리 읽는 중…`);
  // 시나리오 탭용: 강사 글 원문을 최근 30개까지 보관 (사이트 /scen, SITE_KEY 필요)
  try { const SC = await getJ(env, 'scen', []); SC.push({ t: Math.floor(Date.now() / 1000), px, text: text.slice(0, 12000) }); await putJ(env, 'scen', SC.slice(-30)); } catch (e) { }
  let ai = null; try { ai = await aiZones(env, text, px); } catch (e) { ai = null; }
  const rule = parseZones(text, px);
  const useRule = !(ai && ai.zones.length);
  const found = useRule ? rule : ai.zones;
  const note = [];
  if (ai && !useRule) note.push(`🤖 AI가 글을 읽고 뽑은 자리예요 (${ai.model.split('/').pop()}).`);
  else if (ai && rule.length) note.push('⚠ AI가 자리를 못 뽑아서 단어 규칙으로 읽었어요. 경고·목표가가 섞였는지 꼭 확인하세요.');
  else if (ai) note.push(`🤖 AI가 글을 읽었어요 (${ai.model.split('/').pop()}).`);
  if (!ai) note.push(env.AI ? '⚠ AI 해석이 실패해서 단어 규칙으로 읽었어요. 꼭 확인하세요.' : '단어 규칙으로 읽었어요 (AI 연결 전).');
  if (ai && ai.named.length) note.push('가격 없이 이름만 있는 자리: ' + ai.named.map(n => `${n.side} ${n.name}`).join(' · '));
  if (ai && ai.dropped && ai.dropped.length) note.push(`🧹 지난 일로 보고 뺀 문장 ${ai.dropped.length}개: ` + ai.dropped.map(x => `${x.sd} ${fmt(x.lo)} 「${x.why}」`).join(' · '));
  // 이름만 있는 「1H·4H SAFE 녹색선」은 봇이 직접 계산해서 자리로 넣음 (매시 따라감)
  if (ai && ai.named.length) {
    const nm = ai.named.filter(n => /녹색선/.test(n.name) && /(1H|4H|1시간|4시간)/i.test(n.name) && !/위 전환|돌파|넘으면/.test(n.name));
    if (nm.length) {
      const mk = await market(cfg.c);
      for (const n of nm) {
        const t = /4H|4시간/i.test(n.name) ? '4H' : '1H', v = mk.safe[t];
        if (!isFinite(v) || (n.side === '숏' ? v <= mk.last : v >= mk.last) || Math.abs(v / mk.last - 1) > 0.12) continue;
        if (found.some(f => f.ln === t && f.sd === n.side)) continue;
        const [lo, hi] = lineBand(v); found.push({ sd: n.side, lo, hi, ln: t, txt: `${t} SAFE 녹색선 (강사 글: ${n.name})`.slice(0, 120) });
        note.push(`📈 ${t} SAFE 녹색선은 봇이 계산해서 넣었어요: ${fmt(v)} (매시 따라감)`);
      }
    }
  }
  if (!found.length) return say(env, `${note.join('\n')}\n\n진입할 가격 자리를 못 찾았어요 (현재가 ${fmt(px)} 기준 ±12% 안).\n빠진 자리는 /추가 숏 64500 65500 처럼 직접 넣어 주세요.`);
  return register(env, cfg, found, src, note);
}

/* 12/19 (동령 승인): Claude 읽기 결과만 자리로 — 봇 안 AI·낱말 규칙은 안 씀. 전부 [대기], 관찰 자리는 [대기·관찰](승인 불가, 자동 대상 영원히 아님) */
async function onClaude(env, b) {
  const cfg = await cfgOf(env), seen = await getJ(env, 'cposts', []), pid = +b.post;
  if (seen.includes(pid)) return;                                   // 같은 글은 한 번만
  await putJ(env, 'cposts', [...seen, pid].slice(-300));
  const tag = `#${pid}${b.kst ? ' ' + String(b.kst).slice(5, 16) : ''}`;
  if (b.fail) return say(env, `📄 Claude 읽기 실패 ${tag} (${String(b.fail).slice(0, 40)}) — 자리 안 만듦`);
  if (cfg.claudeZones === 'off') return say(env, `📄 Claude ${tag} 받음 — Claude 자리 등록은 꺼져 있어요 (/클자리)`);
  const one = (r, watch) => {
    const sd = r && r.side, lo = Math.min(+r.lo, +r.hi), hi = Math.max(+r.lo, +r.hi);
    if (!(sd === '롱' || sd === '숏') || !(lo > 0) || hi / lo > 1.2) return null;
    const d = sd === '롱' ? 1 : -1, far = d > 0 ? lo : hi; let inv = watch ? null : +r.inv || null;
    if (inv && ((far - inv) * d <= 0 || Math.abs(far - inv) / far > 0.06)) inv = null;   // 자리 반대쪽·6% 안만
    const q = String(r.quote || '').slice(0, 200), img = r.source === 'image';
    return { sd, lo, hi, ...(inv ? { inv } : {}), watch: !!watch, cz: pid, src: q || undefined,
      txt: (`Claude ${tag}${watch ? ' 관찰' + (r.why ? '·' + String(r.why).slice(0, 6) : '') : ''}: ${q.slice(0, 70) || '(문장 없음)'}`).slice(0, 110) + (img ? ' · 사진에서 읽음 — 가격이 원문 근거에 없음 ⚠' : '') };
  };
  const found = [...(b.zones || []).map(r => one(r, false)), ...(b.watch || []).map(r => one(r, true))].filter(Boolean);
  const nz = b.not_zones || [], cnt = {};
  for (const n of nz) cnt[n.why || '기타'] = (cnt[n.why || '기타'] || 0) + 1;
  const d = b.direction || {};
  const head = `📄 [Claude] ${tag} · 방향 ${d.side || '없음'}${d.quote ? ` 「${String(d.quote).slice(0, 60)}」` : ''} · 자리 ${(b.zones || []).length} · 관찰 ${(b.watch || []).length} · 자리 아님 ${nz.length}${nz.length ? ' (' + Object.entries(cnt).map(([k, v]) => `${k} ${v}`).join('·') + ')' : ''}`;
  const nzLines = nz.slice(0, 15).map(n => `· (${n.why}) 「${String(n.quote || '').slice(0, 60)}」`);
  if (!found.length) return say(env, [head, ...(nzLines.length ? ['자리 아님으로 본 문장:', ...nzLines] : [])].join('\n'));
  return register(env, cfg, found, `Claude ${tag}`, [head], nzLines, { autoAp: autoApOn(env, cfg) });
}

async function register(env, cfg, found, src, note = [], nzLines = [], opt = {}) {
  const Z = await getJ(env, 'zones', []);
  let id = Z.reduce((a, z) => Math.max(a, z.id), 0);
  const now = Date.now() / 1000, added = [];
  for (const f of found) {
    const dup = Z.find(z => z.sd === f.sd && !!z.own === !!f.own && !!z.watch === !!f.watch && (f.ln || z.ln ? z.ln === f.ln : z.lo <= f.hi * 1.001 && z.hi >= f.lo * 0.999));
    if (dup) { dup.exp = apOf(dup) === 'wait' ? Math.min(now + cfg.life * 3600, dup.t + WAIT_LIFE) : now + cfg.life * 3600; if (f.inv && !dup.inv) dup.inv = f.inv; continue; }
    const z = { id: ++id, sd: f.sd, lo: f.lo, hi: f.hi, txt: f.txt, t: now, exp: now + cfg.life * 3600, near: false, st: 'new', own: !!f.own, ...(f.inv ? { inv: f.inv } : {}), ...(f.ln ? { ln: f.ln } : {}), ...(f.src ? { src: f.src } : {}), ...(f.watch ? { watch: true } : {}), ...(f.cz ? { cz: f.cz } : {}) };
    if (!z.own) z.ap = (src === '직접 추가' || src === '녹색선') ? 'ok' : 'wait';   // 12/17 승인제: 강사 글에서 읽은 자리는 대기
    if (z.ap === 'wait') z.exp = Math.min(z.exp, now + WAIT_LIFE);                    // 12/19: 승인 안 한 대기 자리는 24시간 뒤 스스로 사라짐
    if (opt.autoAp && autoApOk(z)) { z.ap = 'ok'; z.how = 'close'; z.apBy = 'auto'; z.apT = now; z.exp = now + cfg.life * 3600; }   // 12/19: 테스트넷 자동 승인 — 무효화선 있어도 처음엔 마감 방식만
    Z.push(z); added.push(z);
  }
  await putJ(env, 'zones', Z);
  let mk;
  try { mk = await market(cfg.c); }
  catch (e) {   // F7 (12/18): 자리는 이미 저장됨 — 주문서만 못 만듦
    const kb0 = added.flatMap(z => apOf(z) === 'wait' ? apKb(z) : [[{ text: `❌ #${z.id} ${z.sd} ${fmt(z.lo)} 지우기`, callback_data: `del:${z.id}` }]]);
    return say(env, [`[자리 등록] ${src} · ${added.length}개 새로 저장됨 (전체 ${Z.length}개) — 시세가 막혀 주문서는 못 만들었어요 (${String(e.message).slice(0, 60)})`, ...added.map(zLine), '번호를 확인하고 이어서 명령을 보내도 돼요. 주문서는 /자리 → 다음 근처 알림에서 나와요.'].join('\n'), null, kb0.length ? { inline_keyboard: kb0 } : null);
  }
  const lines = [`[${src === '내 자리' ? '내 자리' : '강사 자리'} 등록] ${src} · ${added.length}개 새로 등록 (전체 ${Z.length}개)`, `현재가 ${fmt(mk.last)} · 날봉 ${mk.core.name} → ${mk.allow.join('·') || '쉼'}`, ...note, ''];
  const fromPost = !(src === '직접 추가' || src === '녹색선' || src === '내 자리');
  for (const z of added) lines.push(zLine(z), ...(fromPost ? [z.src ? `📄 근거 원문: 「${z.src}」` : '📄 근거 원문: 원문에서 이 문장을 못 찾음 ⚠ — 위 AI 문장만 있음, 강사 글과 꼭 대조'] : []), ...(z.watch ? ['👀 관찰 자리 — 지금 들어갈 자리 아님 · 승인·자동 주문 대상 아님'] : [sheet(z, mk, cfg, Z, 'limit').text]), '');
  if (nzLines.length) lines.push('자리 아님으로 본 문장:', ...nzLines, '');
  lines.push(added.length ? '강사 말과 다르게 읽은 자리(경고·지난 결과·목표가 등)는 아래 ❌ 버튼으로 지우세요. 빠진 자리는 /추가 숏 64500 65500' : '새로 등록된 자리는 없어요 (이미 있는 자리는 유효 시간만 늘렸어요).');
  if (added.some(z => apOf(z) === 'wait')) lines.push('⏸ 강사 글에서 읽은 자리는 [대기]예요 — 승인한 자리만 자동 주문 대상. ✅ 승인·마감 = 1H 마감 시장가 · 승인·지정가 = 자리 끝 지정가(무효화선 있을 때만) · ⚠ = 봇이 근거 확인 표시한 자리.');
  const kb = added.flatMap(z => apOf(z) === 'wait' ? apKb(z) : [[{ text: `❌ #${z.id} ${z.sd} ${fmt(z.lo)} 지우기`, callback_data: `del:${z.id}` }]]);
  await say(env, lines.join('\n'), null, kb.length ? { inline_keyboard: kb } : null);
  for (const z of added.filter(z => z.apBy === 'auto'))   // 승인 순간 알림 한 줄 (원문 줄 포함)
    await say(env, `🤖 자동승인 #${z.id} ${z.sd} ${fmt(z.lo)}${z.hi !== z.lo ? '~' + fmt(z.hi) : ''} · 마감 방식 · 근거 「${String(z.src || '').slice(0, 100)}」(Claude #${z.cz}) — 빼려면 /대기 ${z.id} · 지우려면 /삭제 ${z.id}`);
}
const zTag = z => z.own ? '[내]' : '[강사]';
const WAIT_LIFE = 24 * 3600;   // 12/19 (동령): [대기] 자리 수명
/* 12/17 자리 승인제 (동령 승인): ap = 'ok'(자동 대상) | 'wait'(대기). 예전에 저장된 자리(ap 없음)는 '직접 추가'·/녹색선 명령 자리만 승인, 나머지는 대기 */
const isFlag = z => /원문 근거에 없음|원문과 다른 문장/.test(z.txt || '');
const apOf = z => z.own ? 'own' : z.ap || ((z.txt === '직접 추가' || (z.ln && /\/녹색선으로/.test(z.txt || ''))) ? 'ok' : 'wait');
const howOf = z => z.how === 'limit' ? 'limit' : 'close';
const autoZ = (cfg, z) => cfg.auto === 'on' && !z.own && !z.watch && apOf(z) === 'ok';          // 자동 주문 대상인가
const edgeOf = z => z.sd === '롱' ? z.hi : z.lo;                                    // 자리 끝 (먼저 닿는 쪽)
const apTag = z => z.own ? '' : z.watch ? ' [대기·관찰]' : apOf(z) === 'ok' ? ` [${z.apBy === 'auto' ? '자동승인' : '승인'}·${howOf(z) === 'limit' ? '지정가' : '마감'}${z.fromWatch ? '·관찰에서' : ''}]` : ` [대기${isFlag(z) ? ' ⚠' : ''}]`;
const zLine = z => `${zTag(z)} #${z.id} ${z.sd} ${z.ln ? `${z.ln} SAFE 녹색선 ${fmt((z.lo + z.hi) / 2)} (매시 따라감)` : fmt(z.lo) + (z.hi !== z.lo ? '~' + fmt(z.hi) : '')}${z.st === 'new' ? '' : ' (' + z.st + ')'}${apTag(z)} — ${z.txt}`;
const apKb = z => {   // 대기 자리 버튼: 승인(마감) · 승인(지정가, 무효화선 있을 때만) · 지우기
  if (z.watch) return [[{ text: `👀 #${z.id} 관찰 → 승인`, callback_data: `wap:${z.id}` }], [{ text: `❌ #${z.id} ${z.sd} ${fmt(z.lo)} 지우기`, callback_data: `del:${z.id}` }]];   // 12/19: 관찰 자리도 손 승인(한 번 더 확인)
  const w = isFlag(z) ? '⚠' : '✅', row = [{ text: `${w} #${z.id} 승인·마감`, callback_data: `ap:${z.id}:c` }];
  if (z.inv) row.push({ text: `${w} #${z.id} 승인·지정가`, callback_data: `ap:${z.id}:l` });
  return [row, [{ text: `❌ #${z.id} ${z.sd} ${fmt(z.lo)} 지우기`, callback_data: `del:${z.id}` }]];
};
async function watchAsk(env, z) {   // 관찰 자리 → 진입 자리: 확인 한 번 더
  const row = [{ text: `✅ 진입 자리로 승인·마감`, callback_data: `ap:${z.id}:c:w` }];
  if (z.inv) row.push({ text: `✅ 진입 자리로 승인·지정가`, callback_data: `ap:${z.id}:l:w` });
  return say(env, [`⚠ 관찰 자리를 진입 자리로 승인합니다`, zLine(z), z.src ? `📄 근거 원문: 「${z.src}」` : '', `강사가 '지금 들어갈 자리'로 쓴 게 아니라 '준비한 곳'으로 읽은 자리예요. 승인하면 자동 주문 대상이 돼요(자동 승인 대상은 아님). 맞으면 아래 버튼을 한 번 더 눌러 주세요.`].filter(Boolean).join('\n'),
    null, { inline_keyboard: [row, [{ text: '취소 — 관찰로 둠', callback_data: `wno:${z.id}` }]] });
}
async function approve(env, Z, z, how, opt = {}) {   // /승인 · 버튼 공통
  if (z.own) return `#${z.id}는 내 자리라 자동 대상이 아니에요.`;
  if (z.watch && !opt.watchOk) return `#${z.id}는 관찰 자리예요 — [👀 관찰 → 승인] 버튼(또는 /승인 ${z.id})으로 한 번 더 확인해 주세요.`;
  if (z.watch && how === 'limit' && !z.inv) return `#${z.id}는 무효화선이 없어서 지정가로 승인 못 해요. 먼저 /무효 ${z.id} 가격`;
  if (how === 'limit' && !z.inv) return `#${z.id}는 무효화선이 없어서 지정가로 승인 못 해요. 먼저 /무효 ${z.id} 가격 → 다시 /승인 ${z.id} 지정가`;
  if (how === 'limit' && (await cfgOf(env)).stopFirst === 'no') return `지정가 방식은 막혀 있어요 — 거래소가 포지션 없을 때 손절 조건부를 거절했어요(/자동 연습 ⑧). 마감 방식으로: /승인 ${z.id}`;   // F3
  const was = apOf(z) === 'ok' ? howOf(z) : null;
  if (z.watch) { z.watch = false; z.fromWatch = true; z.noAuto = true; }   // 12/19: 관찰에서 손 승인 — 자동 승인(30개 '맞음') 대상에서는 영원히 뺌(noAuto)
  z.ap = 'ok'; z.how = how; z.apBy = 'hand'; z.lpT = 0; z.exp = Math.max(z.exp, (z.t || Date.now() / 1000) + (await cfgOf(env)).life * 3600); await putJ(env, 'zones', Z);
  if (was === 'limit' && how !== 'limit') await limitCancel(env, z.id, '방식을 마감으로 바꿈');
  return `${zLine(z)}\n✅ 승인 — 자동 주문 대상 (${how === 'limit' ? `지정가: 자리 끝 ${fmt(edgeOf(z))} · 하드 손절 = 무효화선 ${fmt(z.inv)}의 1% 바깥` : '1H 마감 확인 뒤 시장가'})${isFlag(z) ? '\n⚠ 봇이 근거 확인 표시를 한 자리예요 — 강사 원문을 다시 확인하세요.' : ''}`;
}

const HELP = `강사 글을 이 봇에게 전달하거나 붙여 넣으면 롱·숏 가격 자리를 등록해요.
/자리 — 등록된 자리 보기
/삭제 3 5 — 번호로 지우기 (/삭제 전부)
/추가 숏 64500 65500 — 빠진 강사 자리 직접 추가
/녹색선 — 1H·4H·날봉 SAFE 녹색선 값 · /녹색선 숏 → 자리로 넣기 (매시 따라감)
/내자리 롱 57500 58000 메모 — 내가 그린 자리 (강사 자리와 따로 표시)
/무효 3 68400 — 3번 자리의 무효화선(기준선 — 깨지면 새 진입 안 함, 손절은 그 1% 바깥 하드) 직접 지정
/시드 3685 — 증거금 계산용 · /1R 18.5 — 매매 1번 위험 정액(원장 초반 단계 최대 18.5 USD, 낮추기만)
/반대 ½ | 1 | 막기 — 날봉 반대 방향 자리 크기
/기록 3 — 3번 자리 공부방용 기록 초안 (2강 형식)
/유효 96 — 새 자리 감시 시간(시간)
/시험 반 · /시험 1 — CPR 근사 시험 신호 크기 (기본 1R)
/상태 — 봇이 매시간 점검을 제대로 하는지 · 마지막 오류
/점검 — 감시를 지금 한 번 직접 돌려보기 (오류가 있으면 그대로 보여줌)
/아침 8 — 매일 아침 생존 알림 시각 (기본 8시, 이 알림이 안 오면 봇이 멈춘 것)
/일지 — 성적 요약 · 진행 중인 매매 버튼 다시 받기
/결과 3 1.4 — 일지 3번 결과를 실제 R로 고치기
/설정 — 지금 설정 보기
/자동 — 자동매매 상태 · /자동 켜기 · /정지 · /청산(전부 정리+끄기) · /자동 점검 · /자동 연습
/승인 3 5 — 강사 자리를 자동 주문 대상으로 (1H 마감 시장가) · /승인 3 지정가 — 자리 끝 지정가(무효화선 필요)
/대기 3 — 승인 취소 · /방식 3 지정가|마감 — 진입 방식 바꾸기 (강사 글 자리는 처음엔 [대기], /추가 자리는 바로 승인)

시험 신호: 자리에서 CPR 근사 봉이 1H 마감하면 따로 알려요. 기본 1R, /시험 반 → ½R, /시험 1 → 1R.`;

/* ---------- 강사 글 해석 (백테스트에 쓴 방식과 같음) ---------- */
// 지난 매매 정리: 「인용」 → 결과 형식, 또는 체결·미체결·수익 이야기
// 12/17 (동령 승인): '노렸지만·오지 않았·하지 못하였·못했·체결되지 않았' 추가 — 지난 일 문장이 자리로 등록된 사례 2건(사례 문장은 비공개 dr-lab t/zone_cases.json)
const PAST = /미진입|미체결|놓쳤|놓친|못 ?잡|평단이|ROE|USDT|진입해서|진입했|익절했|손절했|에서 반등|에서 저항,|맞고 하락|가져갈 점|반등 후 하락|끝났다면|였다면|했다면|노렸지만|오지 않았|하지 못하였|못했|체결되지 않았/;
const NEG = /(진입|롱|숏)[^,.]{0,8}(안 ?함|하지 않|않는|않음)|금지|비추/;
const CHASE = /쫓아가는|추격|흔들릴/;   // "52K에서 쫓아가는 숏은 흔들릴 수 있다" = 하지 말라는 경고
function isRecap(line) {
  if (PAST.test(line)) return true;
  const q = line.lastIndexOf('」'), a = line.lastIndexOf('→');
  return q >= 0 && a > q && line.indexOf('「') < line.indexOf('→');           // 「어제 말한 자리」 → 그 뒤 결과
}
/* ---------- AI 해석 (Cloudflare Workers AI · 계정 안에서 처리, 무료 한도 안) ---------- */
const AI_MODELS = ['@cf/qwen/qwen3-30b-a3b-fp8', '@cf/openai/gpt-oss-120b', '@cf/meta/llama-3.3-70b-instruct-fp8-fast'];
const AI_SYS = `너는 코인 선물 강사의 시황 글에서 "지금 진입을 검토할 BTC 가격 자리"만 뽑는 도우미다.
규칙:
1) 롱(지지에서 매수) 또는 숏(저항에서 매도) 진입 자리만 뽑는다.
2) 빼야 할 것: "하지 말라·쫓아가지 말라·금지·흔들릴 수 있다" 같은 경고, 지난 매매 결과와 복기, 최종 목표가나 하락 목표, 장기 현물 매집 구간, BTC가 아닌 종목(ETH·나스닥·SOXL 등), 이미 깨져 무효라고 한 자리.
3) 가격 변환: "50K 초반"=50000~50330, "50K 중반"=50330~50660, "50K 후반"=50660~50990, "52K 부근"=51850~52150, "64.5~65.5K"=64500~65500, 숫자 하나 "56.5K"=56400~56600.
4) 가격 숫자 없이 이름만 있는 자리(예: "1H SAFE 녹색선", "날봉 빨간 영역 OB")는 named에 넣는다.
5) "현재 52K 부근"처럼 지금 가격 위치를 설명한 숫자, 이미 지나간 일을 말한 숫자는 자리가 아니다.
6) why에는 그 가격이 적힌 원문 문장을 가격 표현까지 포함해서 그대로 옮긴다 (60자 이내, 예: "「50K 초반」 = 4H 급락 후 큰 폭 횡보가 나온 자리").
7) inv: 글에서 그 자리에 대해 "여기까지 가면(마감하면) 무효·마지노선·시나리오 종료·반대로 스위치"라고 적은 가격. 롱이면 자리보다 아래, 숏이면 위. 글에 없으면 null. 무효화선은 자리로 따로 뽑지 않는다.
설명 없이 JSON 하나만 출력: {"zones":[{"side":"롱","lo":50000,"hi":50330,"inv":49200,"why":"..."}],"named":[{"side":"숏","name":"..."}]}`;
async function aiZones(env, text, px) {
  const plain = text.normalize('NFKC');
  if (!env.AI) return null;
  const messages = [{ role: 'system', content: AI_SYS }, { role: 'user', content: `현재 BTC 가격: ${Math.round(px)}\n\n글:\n${text.normalize('NFKC').slice(0, 9000)}` }];
  let empty = null;
  const t0 = Date.now(), BUDGET = 22000;                     // 뒤 작업 전체 30초 한도 안에서 끝내기 (남은 시간은 규칙 해석·등록·답장)
  for (const model of AI_MODELS) {
    const left = BUDGET - (Date.now() - t0);
    if (left < 5000) break;
    try {
      const r = await Promise.race([env.AI.run(model, { messages, max_tokens: 1500, temperature: 0.1 }),
        new Promise((_, rej) => setTimeout(() => rej(new Error('AI 시간 초과')), left))]);
      const raw = typeof r === 'string' ? r : r && (typeof r.response === 'string' ? r.response : r.response ? JSON.stringify(r.response)
        : r.choices && r.choices[0] && r.choices[0].message ? r.choices[0].message.content : r.output_text || '');
      const j = parseAiJson(raw);
      if (!j) continue;
      const c = { model, ...cleanAi(j, px, plain) };
      if (c.zones.length) return c;
      empty = empty || c;                                   // 자리를 하나도 못 뽑으면 다음 모델로 한 번 더
    } catch (e) { /* 다음 모델로 */ }
  }
  return empty;
}
function parseAiJson(raw) {
  const t = String(raw || '').replace(/<think>[\s\S]*?<\/think>/g, '').replace(/```(json)?/g, '');
  const a = t.indexOf('{'), b = t.lastIndexOf('}');
  if (a < 0 || b <= a) return null;
  try { const j = JSON.parse(t.slice(a, b + 1)); return Array.isArray(j.zones) ? j : null; } catch (e) { return null; }
}
function srcLineOf(plain, why) {   // AI가 옮긴 문장(why)이 들어 있는 원문 한 줄 (못 찾으면 null)
  const squash = x => String(x || '').normalize('NFKC').replace(/[\s「」"'·,]/g, '');
  const key = squash(why).slice(0, 12); if (key.length < 6) return null;
  const line = String(plain || '').normalize('NFKC').split('\n').find(l => squash(l).includes(key));
  return line ? line.trim() : null;
}
function cleanAi(j, px, plain = '') {
  const zones = [], dropped = [];
  const squash = x => String(x || '').normalize('NFKC').replace(/[\s「」"'·,]/g, '');
  const body = squash(plain);
  for (const z of j.zones || []) {
    const sd = /롱|long/i.test(z.side) ? '롱' : /숏|short/i.test(z.side) ? '숏' : null;
    let lo = +z.lo, hi = +(z.hi || z.lo); if (!sd || !(lo > 0) || !(hi > 0)) continue;
    if (lo > hi) [lo, hi] = [hi, lo];
    if (hi - lo < 1) { lo -= 100; hi += 100; }
    const mid = (lo + hi) / 2;
    if (mid < px * 0.88 || mid > px * 1.12) continue;
    if (sd === '롱' && lo > px * 1.002) continue;
    if (sd === '숏' && hi < px * 0.998) continue;
    // 근거 검사: AI가 옮긴 원문에 가격이 있으면 그 가격이 자리와 맞아야 함 (다른 줄 근거를 붙인 착각 방지)
    const why = String(z.why || ''), got = levelsIn(why.normalize('NFKC'));
    if (got.length && !got.some(([a, b]) => a <= hi * 1.005 && b >= lo * 0.995)) continue;
    // 12/17 (동령 승인): AI가 뽑은 자리에도 지난 일 걸러내기 — AI가 옮긴 문장과 그 문장이 든 원문 줄 둘 다 봄
    const src = srcLineOf(plain, why);
    if (isRecap(why.normalize('NFKC')) || (src && isRecap(src))) { dropped.push({ sd, lo, hi, why: why.slice(0, 80) }); continue; }
    const inText = body && squash(why).length >= 6 && body.includes(squash(why).slice(0, 12));
    const mark = !got.length ? ' (가격이 원문 근거에 없음 — 확인)' : !inText && body ? ' (원문과 다른 문장 — 확인)' : '';
    let inv = +z.inv || null; const far = sd === '롱' ? lo : hi;
    if (inv && ((far - inv) * (sd === '롱' ? 1 : -1) <= 0 || Math.abs(far - inv) / far > 0.06)) inv = null;   // 자리 반대쪽이거나 6% 넘게 멀면 버림
    zones.push({ sd, lo, hi, txt: ('AI: ' + why).slice(0, 120) + mark, ...(inv ? { inv } : {}), ...(src ? { src: src.slice(0, 200) } : {}) });
  }
  const m = [];
  for (const z of zones.sort((a, b) => a.lo - b.lo)) {
    const p = m.find(x => x.sd === z.sd && x.lo <= z.hi && x.hi >= z.lo);
    if (p) { p.lo = Math.min(p.lo, z.lo); p.hi = Math.max(p.hi, z.hi); if (!p.inv && z.inv) p.inv = z.inv; if (z.src && z.src !== p.src) p.src = p.src ? `${p.src} / ${z.src}`.slice(0, 300) : z.src; } else m.push({ ...z });
  }
  for (const z of m) if (z.inv && (z.sd === '롱' ? z.inv >= z.lo : z.inv <= z.hi)) delete z.inv;   // 합친 뒤 자리 안으로 들어온 무효화선은 버림
  const named = (j.named || []).map(n => ({ side: /롱|long/i.test(n.side) ? '롱' : '숏', name: String(n.name || '').slice(0, 40) })).filter(n => n.name).slice(0, 8);
  return { zones: m, named, dropped };
}

const PART = { '초반': [0, .33], '중반': [.33, .66], '후반': [.66, .99] };
function parseZones(raw, px) {
  const t = raw.normalize('NFKC'); let sec = null; const out = [];
  for (const line0 of t.split('\n')) {
    const line = line0.trim();
    if (line.includes('위쪽 자리')) sec = '숏'; else if (line.includes('아래쪽 자리')) sec = '롱';
    else if (line.includes('큰 그림') || line.includes('정리하면')) sec = null;
    if (/속슬|SOXL|하이닉스|이더|ETH|나스닥|솔라나/i.test(line)) continue;          // BTC 이외 종목 줄은 건너뜀
    if (isRecap(line)) continue;                                                   // 지난 매매 정리·결과 줄은 자리가 아님
    const hasL = line.includes('롱'), hasS = line.includes('숏'), res = line.includes('저항'), sup = line.includes('지지');
    const sd = hasL && !hasS ? '롱' : hasS && !hasL ? '숏' : sec || (res && !sup ? '숏' : sup && !res ? '롱' : null);
    if (!sd) continue;
    if ((hasL !== hasS && NEG.test(line)) || CHASE.test(line)) continue;                                 // "79K 초반 롱 진입 안 함" 같은 금지 줄
    const lineP = line.replace(/(손절|익절|목표가?|TP|SL)\s*[:：]?\s*[\d.,]+\s*[Kk]?(\s*[~\-–]\s*[\d.,]+\s*[Kk]?)?/g, ' ');
    for (const [lo, hi] of levelsIn(lineP)) {
      const mid = (lo + hi) / 2;
      if (mid < px * 0.88 || mid > px * 1.12) continue;
      if (sd === '롱' && lo > px * 1.002) continue;
      if (sd === '숏' && hi < px * 0.998) continue;
      out.push({ sd, lo, hi, txt: line.slice(0, 120), src: line.slice(0, 200) });
    }
  }
  // 같은 방향 겹치는 자리는 합침
  const m = [];
  for (const z of out.sort((a, b) => a.lo - b.lo)) {
    const p = m.find(x => x.sd === z.sd && x.lo <= z.hi && x.hi >= z.lo);
    if (p) { p.lo = Math.min(p.lo, z.lo); p.hi = Math.max(p.hi, z.hi); } else m.push({ ...z });
  }
  return m;
}
function levelsIn(line) {
  let s = line; const out = [];
  const RNG = /(\d{2,3}(?:\.\d{1,2})?)\s*[Kk]?\s*(초반|중반|후반)?\s*[~\-–]\s*(\d{2,3}(?:\.\d{1,2})?)\s*[Kk]\s*(초반|중반|후반)?/g;
  for (const m of [...s.matchAll(RNG)]) {
    const lo = +m[1] + (m[2] ? PART[m[2]][0] : 0), hi = +m[3] + (m[4] ? PART[m[4]][1] : 0);
    out.push([lo * 1000, hi * 1000]); s = s.replace(m[0], ' ');
  }
  for (const m of [...s.matchAll(/(\d{2,3}(?:\.\d{1,2})?)\s*[Kk]\s*(초반|중반|후반|부근|대)?/g)]) {
    const a = +m[1], pa = m[2];
    if (PART[pa]) out.push([(a + PART[pa][0]) * 1000, (a + PART[pa][1]) * 1000]);
    else if (a === Math.floor(a) && pa !== '부근') out.push([a * 1000, a * 1000 + 300]);
    else out.push([a * 1000 - 100, a * 1000 + 100]);
    s = s.replace(m[0], ' ');
  }
  for (const m of [...s.matchAll(/(?<![\d.,])(\d{2},\d{3}(?:\.\d)?|\d{5}(?:\.\d)?)(?![\d,])/g)]) {
    const v = +m[1].replace(',', ''); if (v >= 10000 && v <= 300000) out.push([v - 50, v + 50]);
  }
  return out;
}

/* ---------- 시세 ---------- */
let CUR_ENV = null;
// F6 (12/18): 429를 받으면 시각·주소·Gate가 준 남은 횟수 머리말을 KV 'g429'에 남김 → /상태 에서 봄 (원인이 우리 요청 수인지, 같은 IP의 다른 사람인지 가리려고)
function note429(r, path) {
  try {
    const h = k => r.headers.get(k) || '';
    const v = { t: Date.now() / 1000, path: String(path).split('?')[0].slice(0, 60), remain: h('x-gate-ratelimit-requests-remain'), limit: h('x-gate-ratelimit-limit'), reset: h('x-gate-ratelimit-reset-timestamp'), retry: h('retry-after') };
    if (CUR_ENV && CUR_ENV.DR) {
      CUR_ENV.DR.put('g429', JSON.stringify(v)).catch(() => {});
      const D = CUR_ENV.DR;   // 12/19 ⓒ: 마지막 20건 — 몇 분에 몰리는지 보려고
      D.get('g429log').then(x => { let L = []; try { L = JSON.parse(x || '[]'); } catch (e) {} L.push({ t: v.t, path: v.path, remain: v.remain, limit: v.limit }); return D.put('g429log', JSON.stringify(L.slice(-20))); }).catch(() => {});
    }
  } catch (e) {}
}
// F5 (12/18): 같은 봉·계약 정보는 30초 동안 다시 안 부름 (같은 분의 매분 감시와 명령이 나눠 씀). 같은 워커 인스턴스 안에서만 기억 — 없으면 그냥 다시 부름
const GCACHE = new Map();
async function gate(path) {   // Gate가 잠깐 막으면(429·5xx) 1.5초·4초 쉬고 다시 (Cloudflare는 여러 사람이 같은 IP를 써서 429가 가끔 남)
  const ttl = /^candlesticks|^contracts\//.test(path) ? 30 : 0, now = Date.now(), hit = ttl && GCACHE.get(path);
  if (hit && now - hit.t < ttl * 1000 && Math.floor(hit.t / 3600e3) === Math.floor(now / 3600e3)) return hit.j;   // 정각을 넘긴 기억은 안 씀 (마감 전 1H봉을 마감 확인에 쓰지 않게)
  for (let i = 0; ; i++) {
    const r = await fetch(GATE + path, { headers: { 'user-agent': 'dr-bot' } });
    if (r.ok) { const j = await r.json(); if (ttl) { GCACHE.set(path, { t: Date.now(), j }); if (GCACHE.size > 20) GCACHE.delete(GCACHE.keys().next().value); } return j; }
    if (r.status === 429) note429(r, path);
    if (i >= 2 || !(r.status === 429 || r.status >= 500)) throw new Error(r.status === 429 ? 'Gate 429 (거래소가 잠깐 요청을 막았어요. 1~2분 뒤 다시 보내 주세요)' : 'Gate ' + r.status);
    await new Promise(x => setTimeout(x, i ? 4000 : 1500));
  }
}
async function lastPrice(c) { const t = await gate(`tickers?contract=${c}`); return +t[0].last; }
const bars = j => j.map(k => ({ t: +k.t, o: +k.o, h: +k.h, l: +k.l, c: +k.c, v: +(k.v || k.sum || 0) })).sort((a, b) => a.t - b.t);
async function market(c) {
  const [h1, h4, d1, info, last] = await Promise.all([gate(`candlesticks?contract=${c}&interval=1h&limit=400`), gate(`candlesticks?contract=${c}&interval=4h&limit=600`), gate(`candlesticks?contract=${c}&interval=1d&limit=1000`), gate(`contracts/${c}`), lastPrice(c)]);
  const H = bars(h1), H4 = bars(h4), D = bars(d1), core = coreState(D);
  const allow = core.st === 'T' ? [core.d > 0 ? '롱' : '숏'] : core.st === 'R' ? boxSide(core.box, last) : [];
  const safe = { '1H': safeLine(H.slice(0, -1)), '4H': safeLine(H4.slice(0, -1)), '날봉': safeLine(D.slice(0, -1)) };   // 마감된 봉 기준
  return { c, H, H4, D, last, core, allow, safe, rest: core.st !== 'T' && !(core.st === 'R' && allow.length), qm: +info.quanto_multiplier || 0.0001, levMax: +info.leverage_max || 100, mmr: +info.maintenance_rate || 0.005, prec: decimals(info.order_price_round) };
}
/* SAFE TREND 녹색선 = 적응형 이동선 (사이트 tsaCalc의 선 부분과 같은 식 · 11/19 챌린지 일지 값과 대조: 1H 63,429 · 4H 65,036) */
function safeLine(B, maxLen = 40, accel = 2.5) {   // 200봉 최고값은 슬라이딩 덱으로 (계산량 1/100 — Cloudflare CPU 한도 대비)
  const n = B.length, C = B.map(b => b.c), isn = v => v !== v; let dyn = NaN;
  const absC = C.map(Math.abs), dl = C.map((c, i) => Math.abs(c - (i ? C[i - 1] : 0)));
  const qa = [], qd = []; let ha = 0, hd = 0;
  const push = (q, h, a, i) => { while (q.length > h && a[q[q.length - 1]] <= a[i]) q.pop(); q.push(i); while (q[h] <= i - 200) h++; return h; };
  for (let i = 0; i < n; i++) {
    ha = push(qa, ha, absC, i); hd = push(qd, hd, dl, i);
    const mx = i < 199 ? NaN : absC[qa[ha]], len = 5 + (C[i] + mx) / (2 * mx) * (maxLen - 5); let md = i < 199 ? NaN : dl[qd[hd]]; if (md === 0) md = 1;
    const al = Math.min(1, 2 / (len + 1) * (1 + dl[i] / md * accel));
    dyn = (i === 0 || isn(dyn)) ? C[i] : al * C[i] + (1 - al) * dyn;
  }
  return dyn;
}
const LINE_W = 0.0015;   // 선 자리 폭 = 선 ±0.15%
const lineBand = v => [v * (1 - LINE_W), v * (1 + LINE_W)];
function followLines(Z, mk) {   // 녹색선 자리는 매시 지금 값으로 옮김
  let ch = false;
  for (const z of Z) if (z.ln && isFinite(mk.safe[z.ln])) { const [a, b] = lineBand(mk.safe[z.ln]); if (Math.abs(a - z.lo) > 1) { z.lo = a; z.hi = b; ch = true; } }
  return ch;
}
const decimals = s => { s = String(s || '0.1'); return s.includes('.') ? s.split('.')[1].replace(/0+$/, '').length || 0 : 0; };
function boxSide(b, L) { const p = (L - b.bot) / (b.top - b.bot); return p >= .7 ? ['숏'] : p <= .3 ? ['롱'] : []; }

/* CORE 1탄 7선 판정 (사이트와 같은 규칙, 마감된 날봉만) */
function coreState(D) {
  const k = D.length - 2, C = D.map(b => b.c), s7 = C.map((_, i) => i >= 6 ? C.slice(i - 6, i + 1).reduce((a, b) => a + b, 0) / 7 : null);
  const side = x => C[x] > s7[x] ? 1 : -1, sl = x => s7[x] > s7[x - 1] ? 1 : -1;
  const hi = (a, b) => Math.max(...D.slice(a, b + 1).map(x => x.h)), lo = (a, b) => Math.min(...D.slice(a, b + 1).map(x => x.l));
  let st = null, d = 0, n = 0, t0 = 0, x0 = 0, box = null;
  for (let x = 8; x <= k; x++) {
    const sd = side(x);
    if (!st) { if (sd === sl(x) && sd === side(x - 1) && sd === sl(x - 1)) { st = 'T'; d = sd; t0 = x; } continue; }
    if (st === 'T') { if (sd === -d) { st = 'X'; n = 1; x0 = x; } }
    else if (st === 'X') { if (sd === -d) { n++; if (n >= 3) { st = 'R'; const a = Math.max(t0, x0 - 15); box = d < 0 ? { top: hi(x0, x), bot: lo(a, x) } : { top: hi(a, x), bot: lo(x0, x) }; } } else st = 'T'; }
    else if (st === 'R') { const c = C[x]; if (c > box.top || c < box.bot) { st = 'B'; d = c > box.top ? 1 : -1; n = 1; x0 = x; } }
    else { const c = C[x], out = d > 0 ? c > box.top : c < box.bot; if (out) { n++; if (n >= 3) { st = 'T'; t0 = x0; } } else if (d > 0 ? c < box.bot : c > box.top) { d = -d; n = 1; x0 = x; } else st = 'R'; }
  }
  const name = !st ? '판정 전' : st === 'T' ? (d > 0 ? '상승 추세' : '하락 추세') : st === 'X' ? `전환 판정 중 ${n}/3` : st === 'R' ? '횡보' : `박스 이탈 판정 중 ${n}/3`;
  return { st, d, n, box, name };
}

/* ---------- 손절·익절·주문서 ---------- */
function atr(H, n = 14) { const r = H.slice(-n - 2, -1); /* 진행 중인 마지막 봉은 빼고 */ let s = 0; for (let i = 1; i < r.length; i++) s += Math.max(r[i].h - r[i].l, Math.abs(r[i].h - r[i - 1].c), Math.abs(r[i].l - r[i - 1].c)); return s / Math.max(1, r.length - 1); }
/* 손절 = 그림이 틀리는 곳 (강의: 다음 구조 너머 + 1H 마감, 털림·틀림 두 겹)
   ① 강사가 글에 적은 무효화선 → ② 자리 너머 가장 가까운 4H 스윙(마감된 봉, 좌우 2봉) · 5% 안
   판단 손절(cl) = 그 선 너머로 1H 마감 · 하드 스탑(hard) = 그 선에서 1% 더 바깥 → 수량은 하드 기준(최대 손실 1R) */
function structStop(mk, z) {
  const d = z.sd === '롱' ? 1 : -1, far = d > 0 ? z.lo : z.hi;
  if (z.inv && (far - z.inv) * d > 0 && Math.abs(far - z.inv) / far <= 0.06)
    return { cl: z.inv, hard: z.inv * (1 - d * 0.01), why: '강사가 적은 무효화선' };
  const B = (mk.H4 || []).slice(-62, -1), k = 2; let best = null;          // 진행 중인 4H 봉은 뺌
  for (let m = B.length - 1 - k; m >= k; m--) {
    const p = d > 0 ? B[m].l : B[m].h; let piv = true;
    for (let q = -k; q <= k && piv; q++) if (q && (d > 0 ? B[m + q].l < p : B[m + q].h > p)) piv = false;
    if (!piv || (far - p) * d <= 0 || Math.abs(far - p) / far > 0.05) continue;
    if (best === null || (p - best) * d > 0) best = p;                     // 자리에 가장 가까운 스윙
  }
  if (best === null) return null;
  return { cl: best * (1 - d * 0.002), hard: best * (1 - d * 0.01), why: `4H 스윙 ${fmt(best, mk.prec)} 너머` };
}
function sheet(z, mk, cfg, Z, mode, entryPx, opt = {}) {
  const d = z.sd === '롱' ? 1 : -1, P = mk.prec, f = v => fmt(v, P);
  const st = structStop(mk, z);
  if (!st) return { pass: true, text: `손절 근거 없음 — 자리 너머 5% 안에 4H 스윙이 없어요. 패스하거나, 강사가 말한 무효화선이 있으면 /무효 ${z.id} 가격 으로 넣어 주세요.` };
  const SL = st.hard, CL = st.cl, near = d > 0 ? z.hi : z.lo, far = d > 0 ? z.lo : z.hi;
  // 익절 후보: 자리 앞쪽에 있는 반대편 강사 자리 (가까운 순)
  const opp = Z.filter(o => o.sd !== z.sd && o.id !== z.id).map(o => d > 0 ? o.lo : o.hi).filter(p => (p - near) * d > 0).sort((a, b) => (a - b) * d);
  let E = entryPx, deep = false;
  if (!E) {   // 지정가: 그 손절로 첫 반대 자리까지 손익비 1.5 이상 나오는 가장 얕은 가격 (자리 안에서만)
    E = near;
    if (opp[0]) { const need = (opp[0] + 1.5 * SL) / 2.5; if ((need - near) * d < 0) { E = need; deep = true; } }
    if ((E - far) * d < 0) return { pass: true, text: `손익비 부족 — 손절(${f(SL)}, ${st.why})로는 자리 먼 끝 ${f(far)}에서 들어가도 첫 반대 자리 ${f(opp[0])}까지 1.5R이 안 나와요. 패스.` };
  }
  const ctr = !mk.allow.includes(z.sd);                          // 날봉 반대 방향이거나 날봉 쉼(판정 중)이면 줄인 R
  const mult = Math.min(ctr ? (cfg.ctr === 'full' ? 1 : 0.5) : 1, opt.cap || 1), R1 = r1Of(cfg) * mult;
  const fe = mode === 'limit' ? FM : FT, lossU = (E - SL) * d + fe * E + FT * SL;
  if (!((E - SL) * d > 0) || !(lossU > 0)) return { pass: true, text: `(손절 ${f(SL)}이 진입가 ${f(E)}의 잘못된 쪽이에요 — 이미 구조가 깨진 자리일 수 있어요. 패스)` };
  const risk = Math.abs(E - SL);
  // 익절 = 2R에서 절반 → 본절 → 4R (백테스트 12/5: 강사 자리 22건 기준 건당 +0.49R. 예전 '반대 자리·1.5R/2R'은 +0.02R로 우위를 다 깎았음)
  const tp1 = E + d * 2 * risk, tp2 = E + d * 4 * risk, oppIn = opp.filter(p => (p - E) * d > 0 && (p - tp2) * d < 0)[0];
  const Q = R1 / lossU, cts = Math.floor(Q / mk.qm), notional = cts * mk.qm * E, stopPct = risk / E * 100, mmr = mk.mmr || 0.005;
  if (cts < 1) return { pass: true, text: `(1R ${R1.toFixed(2)} USDT로는 1계약도 안 돼요 — 손절이 너무 넓거나 1R이 너무 작아요)` };
  const minLev = notional / cfg.seed, lev = Math.min(mk.levMax, Math.max(Math.ceil(minLev), Math.min(10, Math.floor(1 / (2 * risk / E + mmr))), 1));
  const margin = notional / lev;
  const liq = d > 0 ? E * (1 - 1 / lev) / (1 - mmr - FT) : E * (1 + 1 / lev) / (1 + mmr + FT);
  const warn = minLev > mk.levMax || margin + notional * FT * 2 > cfg.seed * 0.9 ? '⚠️ 시드에 비해 포지션이 커요 — 증거금이 모자랄 수 있어요' : '';
  const g = p => ((p - E) * d - fe * E - FM * p) / lossU, r1 = g(tp1), r2 = g(tp2), half = cts >= 2 ? Math.floor(cts / 2) : cts;
  const buy = d > 0 ? '매수' : '매도', sell = d > 0 ? '매도' : '매수', clG = (CL - E) * d / lossU;
  const lines = [
    `${z.sd} ${mode === 'limit' ? '지정가' : '시장가(1H 마감 확인)'} · ${opt.cap ? '시험 신호 → ' + (mult < 1 ? '½R' : '1R') : ctr ? (mk.rest ? '날봉 쉼(판정 중) → ' : '날봉 반대 → ') + (mult < 1 ? '½R' : '1R') : '날봉 방향 → 1R'}`,
    `진입 ${f(E)}${deep ? ' (손익비 맞추려고 자리 안쪽으로)' : ''}`,
    `자리 기준선: 1H 종가가 ${f(CL)} ${d > 0 ? '아래' : '위'}에서 마감하면 자리 틀림 → 미체결 주문만 취소, 들어간 포지션은 하드 손절에 맡김 — ${st.why}`,
    `하드 손절 ${f(SL)} (${stopPct.toFixed(2)}%, 꼬리 대비) — 거래소에 걸어 둘 주문`,
    `1차 익절 ${f(tp1)} (${r1.toFixed(1)}R) 절반 · 완익 ${f(tp2)} (${r2.toFixed(1)}R)${oppIn ? ` — 참고: 가는 길에 반대 강사 자리 ${f(oppIn)} (${(Math.abs(oppIn - E) / risk).toFixed(1)}R)` : ''}`,
    `1R ${R1.toFixed(2)} USDT · ${cts}계약 · ${lev}x 격리 · 증거금 ${margin.toFixed(2)} (시드의 ${(margin / cfg.seed * 100).toFixed(1)}%)`,
    `① ${mode === 'limit' ? '지정가' : '시장가'} ${buy} ${f(E)} × ${cts}계약 (= ${(cts * mk.qm).toFixed(4)} ${mk.c.split('_')[0]} · 약 ${(cts * mk.qm * E).toFixed(0)} USDT)`,
    `② 하드 손절: 조건부 시장가 ${sell} · 트리거 ${f(SL)} · 감소 전용`,
    `③ 익절: 지정가 ${sell} ${f(tp1)} × ${half}계약 · 나머지 ${f(tp2)} · 감소 전용`,
    `④ 1차 체결되면 손절을 ${f(E)}(본절)로 · 그 전엔 기준선이 깨져도 하드 손절 그대로 둠`,
    `예상 청산 ${f(liq)}`,
  ];
  if (warn) lines.splice(5, 0, warn);
  return { text: lines.join('\n'), E, SL, CL, tp1, tp2, ctr, mult, lossU, R1, cts, qty: cts * mk.qm, lev, stopPct, P, r1, r2, clG };
}

/* ---------- 공부방 기록 초안 (초보자 클래스 2강 형식: 일봉→4H→1H · 피보 클러스터 · 매물대 · 정액매매) ----------
   피보·매물대 칸은 일부러 비워 둠 — 직접 작도해서 채우는 게 숙제 (롱 피보는 롱끼리, 숏 피보는 숏끼리) */
function draft(z, mk, sh, how) {
  const f = v => fmt(v, sh.P), d = z.sd === '롱' ? 1 : -1, coin = mk.c.split('_')[0];
  const day = new Date(Date.now() + 9 * 3600e3), md = `${day.getUTCMonth() + 1}/${day.getUTCDate()}`;
  const ref = z.own ? `내가 그린 자리 ${f(z.lo)}~${f(z.hi)} (${z.txt})` : `종합분석 ${z.sd} 자리 ${f(z.lo)}~${f(z.hi)} → 내 작도: 일치 / 불일치`;
  return [
    '📝 기록 초안 (공부방용 · 빈칸은 직접 작도해서 채우기)',
    `[매매 기록] ${coin} · 1시간봉 · ${z.sd} · ${md}`,
    `참고: ${ref}`,
    `흐름: 일봉 ${mk.core.name} → 4H (     ) → 1H ${z.sd} 자리 대기`,
    `자리: ${z.sd} 피보 클러스터 _____~_____ (${z.sd} 피보끼리)`,
    ' - 대파동(4H) 0.___ ≈ _____ / 소파동(1H) 0.___ ≈ _____',
    ' - 매물대: _____',
    `진입: ${f(sh.E)} (${how})`,
    `손절: ${f(sh.CL)} ${d > 0 ? '아래' : '위'} 1H 마감 → 손절폭 ${sh.stopPct.toFixed(2)}%`,
    `정액매매: 1회 손실 ${sh.R1.toFixed(2)} USDT 고정 → ${sh.qty.toFixed(4)} ${coin} (${sh.cts}계약), 레버리지 ${sh.lev}배`,
    `익절: 1차 ${f(sh.tp1)} 절반 → 본절 / 2차 ${f(sh.tp2)}`,
    '상태: 계획대로 / 서두름 / 복구심리',
    '결과·복기: ',
  ].join('\n');
}
/* CPR 근사 (강사 차트 스샷 7개로 맞춘 모양): 직전 봉과 색이 반대 · 몸통이 직전 봉 몸통 이상 · 거래량은 직전 봉의 r배 이하 */
function cprLike(p, b, sd, r) {
  if (!p || !b || !(p.v > 0) || !(b.v >= 0)) return false;
  const bp = Math.abs(p.c - p.o), bb = Math.abs(b.c - b.o);
  if (!(bp > 0) || !(bb > 0)) return false;
  const turn = sd === '롱' ? (p.c < p.o && b.c > b.o) : (p.c > p.o && b.c < b.o);
  return turn && bb >= bp && b.v <= r * p.v;
}

/* ---------- 버튼 일지: 알림 → [진입함] → [1차 익절]/[손절]/[판단 손절] → [2차 익절]/[본절] → R 자동 계산 ----------
   R은 주문서 계획 가격 기준(수수료 포함). 실제 체결가가 달랐으면 /결과 번호 R 로 고침 */
async function planButtons(env, z, sh, kind, how) {
  const P = await getJ(env, 'plans', []), pid = Date.now().toString(36).slice(-6);
  P.push({ pid, zid: z.id, kind, how, sd: z.sd, E: sh.E, SL: sh.SL, CL: sh.CL, tp1: sh.tp1, tp2: sh.tp2, R1: sh.R1, mult: sh.mult, r1: sh.r1, r2: sh.r2, clG: sh.clG, txt: z.txt, t: Date.now() / 1000 });
  await putJ(env, 'plans', P.slice(-40));
  return { inline_keyboard: [[{ text: '✋ 손으로 들어갔음 (일지에 적기)', callback_data: `pl:in:${pid}` }]] };   // 12/19: 자동 주문 허락 버튼으로 읽혀서 이름 바꿈 · '안 들어감'은 없앰(안 누르면 안 들어간 것)
}
const trKb = t => t.st === 'open' ? { inline_keyboard: [[{ text: `🎯 1차 익절 (${t.r1.toFixed(1)}R)`, callback_data: `tr:tp1:${t.id}` }], [{ text: '🛑 하드 손절 (−1R)', callback_data: `tr:sl:${t.id}` }, { text: `✂ 직접 정리 (약 ${t.clG.toFixed(1)}R)`, callback_data: `tr:cl:${t.id}` }]] }
  : t.st === 'tp1' ? { inline_keyboard: [[{ text: `🏁 2차 익절 (합계 ${(t.r1 / 2 + t.r2 / 2).toFixed(1)}R)`, callback_data: `tr:tp2:${t.id}` }, { text: `⚖ 본절 (합계 ${(t.r1 / 2).toFixed(1)}R)`, callback_data: `tr:be:${t.id}` }]] } : null;
const trLine = t => `일지 #${t.id} [${t.kind}]${t.apBy === 'auto' ? '(자동승인)' : ''} ${t.sd} ${fmt(t.E)} · ${t.st === 'done' ? `결과 ${t.R >= 0 ? '+' : ''}${t.R.toFixed(2)}R (${t.res})` : t.st === 'tp1' ? '1차 익절 후 본절 대기' : '진행 중'}`;
async function onTrade(env, q, act, key) {
  const ans = text => tg(env, 'answerCallbackQuery', { callback_query_id: q.id, text });
  const T = await getJ(env, 'trades', []);
  if (act === 'in' || act === 'no') {
    const P = await getJ(env, 'plans', []), p = P.find(x => x.pid === key);
    if (!p) return ans('오래된 알림이라 계획을 못 찾았어요');
    if (act === 'no') { await putJ(env, 'plans', P.filter(x => x.pid !== key)); return ans('패스로 기록했어요'); }
    if (T.some(t => t.pid === key)) return ans('이미 진입으로 기록됐어요');
    const id = T.reduce((a, t) => Math.max(a, t.id), 0) + 1;
    const t = { id, pid: key, zid: p.zid, kind: p.kind, how: p.how, sd: p.sd, E: p.E, SL: p.SL, CL: p.CL, tp1: p.tp1, tp2: p.tp2, R1: p.R1, mult: p.mult, r1: p.r1, r2: p.r2, clG: p.clG, txt: p.txt, tin: Date.now() / 1000, st: 'open' };
    T.push(t); await putJ(env, 'trades', T.slice(-500)); await ans('진입 기록');
    return say(env, `📒 ${trLine(t)}\n손절 ${fmt(t.SL)} · 1차 ${fmt(t.tp1)} · 2차 ${fmt(t.tp2)} · 1R ${t.R1.toFixed(2)} USDT\n끝나면 아래 버튼을 눌러 주세요.`, null, trKb(t));
  }
  const t = T.find(x => x.id === +key);
  if (!t) return ans('기록을 못 찾았어요');
  if (t.st === 'done') return ans('이미 끝난 매매예요');
  if (act === 'tp1' && t.st === 'open') { t.st = 'tp1'; await putJ(env, 'trades', T); await ans('1차 익절'); return say(env, `📒 ${trLine(t)}\n손절을 ${fmt(t.E)}(본절) 근처로 옮겼는지 확인!`, null, trKb(t)); }
  const R = { sl: -1, cl: t.clG, tp2: t.r1 / 2 + t.r2 / 2, be: t.r1 / 2 }[act];
  if (R === undefined || ((act === 'tp2' || act === 'be') && t.st !== 'tp1') || ((act === 'sl' || act === 'cl') && t.st !== 'open')) return ans('지금 상태에선 못 눌러요');
  t.R = R; t.res = { sl: '하드 손절', cl: '직접 정리', tp2: '2차 익절', be: '1차 후 본절' }[act]; t.st = 'done'; t.tout = Date.now() / 1000; t.usd = t.R * t.R1;
  await putJ(env, 'trades', T); await ans(t.res);
  return say(env, `📒 ${trLine(t)} · ${t.usd >= 0 ? '+' : ''}${t.usd.toFixed(2)} USDT\n${summary(T)}`);
}
function apSplit(T) {   // 12/19: 자동 매매를 자동 승인 / 손 승인으로 나눠 셈
  const D = T.filter(t => t.st === 'done' && t.auto), f = k => { const a = D.filter(t => (t.apBy === 'auto') === (k === 'auto')), R = a.reduce((x, t) => x + t.R, 0); return `${k === 'auto' ? '자동 승인' : '손 승인'} ${a.length}건 · 합 ${R.toFixed(2)}R · ${(a.reduce((x, t) => x + (t.usd != null ? t.usd : t.R * (t.R1 || 0)), 0)).toFixed(2)} USD`; };
  return `${f('auto')} / ${f('hand')}`;
}
function summary(T) {
  const D = T.filter(t => t.st === 'done'), out = [];
  for (const k of ['강사', '시험', '내']) {
    const a = D.filter(t => t.kind === k); if (!a.length) continue;
    const R = a.map(t => t.R), w = R.filter(r => r > 0).length;
    out.push(`[${k}] ${a.length}건 · 승률 ${(w / a.length * 100).toFixed(0)}% · 평균 ${(R.reduce((x, y) => x + y, 0) / a.length).toFixed(2)}R · 합 ${R.reduce((x, y) => x + y, 0).toFixed(1)}R${k !== '강사' ? ` · 판단 기준 30건까지 ${Math.max(0, 30 - a.length)}건` : ''}`);
  }
  const usd = D.reduce((x, t) => x + (t.usd || 0), 0);
  return out.length ? `누적 ${usd >= 0 ? '+' : ''}${usd.toFixed(2)} USDT\n` + out.join('\n') : '아직 끝난 매매가 없어요.';
}

/* ---------- 자동매매 (Gate 선물) ----------
   기본은 테스트넷. 실계좌는 Cloudflare 변수 GATE_NET=live + 텔레그램 /자동 실계좌 확인 둘 다 있어야 켜짐.
   비밀 값: GATE_KEY, GATE_SECRET — 선물 거래 권한만, 출금 권한 없는 키.
   규칙: 강사 자리 '진입 검토(1H 꼬리 거절 마감)' 신호에서만 시장가 진입 → 즉시 거래소에 하드 손절(조건부 주문)
         → 2R 절반 지정가 익절 → 체결되면 손절을 본절로 → 나머지 4R. 내 자리·시험 신호는 자동 주문 안 함.
   안전장치: 동시 포지션 1개 · 하루 cfg.autoMax건 · 하루 손실 −cfg.autoLoss R이면 그날 정지 · 손절 주문 실패 시 즉시 정리 */
const GATE_TEST = 'https://api-testnet.gateapi.io/api/v4', GATE_LIVE = 'https://api.gateio.ws/api/v4';
const isLive = env => env.GATE_NET === 'live';
const hexOf = buf => [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, '0')).join('');
async function gSign(secret, method, path, query, body, ts) {
  const enc = new TextEncoder();
  const hb = hexOf(await crypto.subtle.digest('SHA-512', enc.encode(body || '')));
  const s = [method, '/api/v4' + path, query || '', hb, ts].join('\n');
  const k = await crypto.subtle.importKey('raw', enc.encode(secret), { name: 'HMAC', hash: 'SHA-512' }, false, ['sign']);
  return hexOf(await crypto.subtle.sign('HMAC', k, enc.encode(s)));
}
async function gx(env, method, path, query = '', bodyObj = null) {   // 서명된 Gate 요청 (path는 /futures/usdt/... 형태)
  if (!env.GATE_KEY || !env.GATE_SECRET) throw new Error('GATE_KEY·GATE_SECRET 비밀 값이 없어요');
  const base = isLive(env) ? GATE_LIVE : GATE_TEST, body = bodyObj ? JSON.stringify(bodyObj) : '';
  // F2 (12/18): 주문을 '넣는' 요청(POST orders·price_orders)은 502·응답 끊김이면 거래소가 이미 받았을 수 있어 다시 보내지 않음 (같은 주문 두 번 → 포지션 2배였음). 429는 안 받은 것이라 다시 보냄
  const once = method === 'POST' && !/\/leverage$/.test(path);
  for (let i = 0; ; i++) {
    const ts = String(Math.floor(Date.now() / 1000));
    const sign = await gSign(env.GATE_SECRET, method, path, query, body, ts);
    let r;
    try {
      r = await fetch(base + path + (query ? '?' + query : ''), { method, body: body || undefined,
        headers: { KEY: env.GATE_KEY, Timestamp: ts, SIGN: sign, Accept: 'application/json', 'Content-Type': 'application/json', 'user-agent': 'dr-bot' } });
    } catch (e) {
      if (!once && i < 2) { await new Promise(x => setTimeout(x, i ? 4000 : 1500)); continue; }
      const er = new Error(`Gate ${method} ${path} 응답 없음 (${String(e.message || e).slice(0, 80)})`); er.unknown = once; throw er;
    }
    const txt = await r.text();
    if (r.ok) return txt ? JSON.parse(txt) : {};
    if (r.status === 429) note429(r, path);
    if (i < 2 && (r.status === 429 || (r.status >= 500 && !once))) { await new Promise(x => setTimeout(x, i ? 4000 : 1500)); continue; }
    let lab = ''; try { const j = JSON.parse(txt); lab = `${j.label || ''} ${j.message || ''}`.trim(); } catch (e) { lab = txt.slice(0, 120); }
    const er = new Error(`Gate ${method} ${path} ${r.status} ${lab}`); er.status = r.status; er.unknown = once && r.status >= 500; throw er;
  }
}
const FU = '/futures/usdt/';
const pStr = (v, P) => Number(v).toFixed(P);
const kstDay = (t = Date.now() / 1000) => new Date((t + 9 * 3600) * 1000).toISOString().slice(0, 10);
async function gPos(env, c) {   // 포지션이 한 번도 없던 계정은 Gate가 400 POSITION_NOT_FOUND를 줌 → '포지션 0'으로 봄 (12/15 테스트넷에서 확인)
  let p; try { p = await gx(env, 'GET', `${FU}positions/${c}`); } catch (e) { if (/POSITION_NOT_FOUND/.test(e.message)) return { size: 0, entry: 0, lev: 0 }; throw e; }
  return { size: +p.size || 0, entry: +p.entry_price || 0, lev: +p.leverage || 0 }; }
async function gCancelAll(env, c) {
  const r = [];
  try { await gx(env, 'DELETE', `${FU}orders`, `contract=${c}`); } catch (e) { r.push('지정가 취소 실패: ' + e.message); }
  try { await gx(env, 'DELETE', `${FU}price_orders`, `contract=${c}`); } catch (e) { r.push('조건부 취소 실패: ' + e.message); }
  return r;
}
async function gCloseNow(env, c) {   // 포지션 전체 시장가 정리
  return gx(env, 'POST', `${FU}orders`, '', { contract: c, size: 0, price: '0', tif: 'ioc', close: true, text: 't-dr-close' });
}
async function gStop(env, c, d, trig, P, tag) {   // 하드 손절: 마지막 체결가가 trig에 닿으면 포지션 전체 시장가 정리
  const r = await gx(env, 'POST', `${FU}price_orders`, '', {
    initial: { contract: c, size: 0, price: '0', tif: 'ioc', close: true, text: `t-dr-${tag}` },
    trigger: { strategy_type: 0, price_type: 0, price: pStr(trig, P), rule: d > 0 ? 2 : 1 },
  });
  return r.id;
}
async function gLimit(env, c, size, px, P, tag) {   // 감소 전용 지정가
  const r = await gx(env, 'POST', `${FU}orders`, '', { contract: c, size, price: pStr(px, P), tif: 'gtc', reduce_only: true, text: `t-dr-${tag}` });
  return r.id;
}

async function autoDay(env) { const a = await getJ(env, 'autoDay', {}); const D = a.d === kstDay() ? a : { d: kstDay(), n: 0, R: 0, usd: 0 }; if (!isFinite(D.usd)) D.usd = 0; return D; }
async function autoStatus(env, cfg) {
  const A = await getJ(env, 'auto', null), D = await autoDay(env);
  const net = isLive(env) ? (cfg.autoLive ? '실계좌' : '실계좌 (아직 /자동 실계좌 확인 안 함 → 주문 안 넣음)') : '테스트넷';
  return [`자동매매: ${cfg.auto === 'on' ? '켜짐 ✅' : '꺼짐 ⏸'} · ${net}`,
    `키: ${env.GATE_KEY && env.GATE_SECRET ? '있음' : '없음 ⚠ (GATE_KEY·GATE_SECRET)'}`,
    `오늘 ${D.n}/${cfg.autoMax}건 · ${usd(D.usd)} (−${dayCap(cfg).toFixed(2)} USD면 그날 정지)`,
    `자동 승인: ${autoApOn(env, cfg) ? '켜짐 (테스트넷 · Claude 자리 ⚠ 없음만 · 마감)' : cfg.autoAp === 'on' ? '켜져 있지만 실계좌라 안 씀' : '꺼짐 (/자동승인 켜기)'}`,
    `매매 1번 위험 ${r1Of(cfg).toFixed(2)} USD 정액 (초반 단계)${cfg._rs.half ? ' — 3연패라 절반 (2연승이면 복귀)' : ''} · 누적 ${usd(cfg._rs.cum)} (${cfg._rs.net === 'live' ? '실계좌' : '테스트넷'} 끝난 매매, −${cumCap().toFixed(2)} USD면 멈춤)`,
    A ? (A.ph === 'naked' ? `🚨 손절 없는 포지션 처리 중: #${A.zid} ${A.sd} ${A.cts || '?'}계약 · 손절 ${fmt(A.SL)} 다시 거는 중` : A.ph === 'pending' || A.ph === 'placing' ? `지정가 대기: #${A.zid} ${A.sd} ${A.cts}계약 @ ${fmt(A.edge)} · 손절 ${fmt(A.SL)}${A.slId ? '' : ' (체결 뒤 걸 예정)'}`
      : `진행 중: ${A.sd} ${A.cts}계약 · 진입 ${fmt(A.E)} · 손절 ${fmt(A.SL)} · 1차 ${fmt(A.tp1)} · 2차 ${fmt(A.tp2)} · ${A.ph === 'tp1' ? '1차 익절 후 본절 대기' : A.ph}`) : '진행 중인 자동 매매 없음',
  ].join('\n');
}

// 1H 마감 '진입 검토' 신호에서 호출. 주문 결과를 텔레그램으로 보고. 실패는 예외 대신 보고로 끝냄.
async function autoEnter(env, cfg, z, sh, mk) {
  const c = cfg.c, d = z.sd === '롱' ? 1 : -1, P = mk.prec, rep = m => say(env, `🤖 자동매매 #${z.id} ${z.sd}\n${m}`);
  if (cfg.auto !== 'on') return;
  if (isLive(env) && !cfg.autoLive) return rep('실계좌 모드인데 /자동 실계좌 확인 을 안 해서 주문 안 넣었어요.');
  if (!env.GATE_KEY || !env.GATE_SECRET) return rep('키가 없어서 주문 안 넣었어요 (GATE_KEY·GATE_SECRET).');
  if (await getJ(env, 'auto', null)) return rep('이미 자동 매매가 진행 중이라 패스 (동시 1개).');
  const D = await autoDay(env);
  if (D.n >= cfg.autoMax) return rep(`오늘 ${D.n}건 다 써서 패스 (하루 ${cfg.autoMax}건).`);
  if (D.usd <= -dayCap(cfg)) return rep(`오늘 ${usd(D.usd)} — 하루 손실 한도(−${dayCap(cfg).toFixed(2)} USD)라 그날 정지.`);
  if (cfg._rs.cum <= -cumCap()) return rep(`누적 ${usd(cfg._rs.cum)} — 원장의 멈춤선(−${cumCap().toFixed(2)} USD)이라 자동 진입 안 해요. 1개월 쉬고 복기 뒤 '/누적 초기화 확인'.`);
  try {
    const pos = await gPos(env, c);
    if (pos.size !== 0) return rep(`거래소에 이미 포지션(${pos.size}계약)이 있어서 패스. 손으로 연 포지션은 봇이 안 건드려요.`);
    const acc = await gx(env, 'GET', `${FU}accounts`), avail = +acc.available || 0;
    const need = sh.cts * mk.qm * sh.E / sh.lev * 1.05 + sh.cts * mk.qm * sh.E * FT * 2;
    if (avail < need) return rep(`사용 가능 증거금 ${avail.toFixed(2)} < 필요 ${need.toFixed(2)} USDT라 패스.`);
    await gx(env, 'POST', `${FU}positions/${c}/leverage`, `leverage=${sh.lev}`);   // 0이 아닌 값 = 격리
  } catch (e) { return rep(`주문 전 점검 실패 — 주문 안 넣었어요.\n${e.message}`); }

  const A = { zid: z.id, sd: z.sd, d, P, ph: 'entering', t: Date.now() / 1000, R1: sh.R1, SL: sh.SL, CL: sh.CL, cts: sh.cts, qm: mk.qm, how: '자동', edge: edgeOf(z), mult: sh.mult, plan: sh.E };
  await putJ(env, 'auto', A);
  let o;
  try { o = await gx(env, 'POST', `${FU}orders`, '', { contract: c, size: d * sh.cts, price: '0', tif: 'ioc', text: `t-dr-in${z.id}` }); }
  catch (e) {
    if (!e.unknown) { await env.DR.delete('auto'); return rep(`진입 주문 실패 — 들어간 것 없음.\n${e.message}`); }
    // F2: 거래소가 받았는지 모름 → 기록은 남기고 바로 포지션을 확인. 있으면 손절부터
    A.unk = true; await putJ(env, 'auto', A);
    await rep(`⚠ 진입 주문 결과를 모름 (${e.message}) — 다시 보내지 않고 포지션으로 확인해요.`);
    return autoWatch(env, cfg);
  }
  const filled = Math.abs(+o.size || 0) - Math.abs(+o.left || 0), E = +o.fill_price || 0;
  if (!(filled > 0) || !(E > 0)) { await env.DR.delete('auto'); return rep(`진입 주문이 체결 안 됐어요 (${o.finish_as || o.status}). 들어간 것 없음.`); }
  const risk = (E - sh.SL) * d;
  if (!(risk > 0)) {   // 체결가가 이미 손절 너머
    try { await gCloseNow(env, c); } catch (e) { A.E = E; A.cts = filled; return goNaked(env, A, `체결가 ${fmt(E, P)}가 손절 너머인데 정리 주문도 실패 (${e.message})`); }
    await env.DR.delete('auto');
    return rep(`체결가 ${fmt(E, P)}가 손절 ${fmt(sh.SL, P)} 너머라 바로 정리했어요.`);
  }
  A.E = E; A.cts = filled; A.tp1 = E + d * 2 * risk; A.tp2 = E + d * 4 * risk;
  A.half = filled >= 2 ? Math.floor(filled / 2) : filled; A.rest = filled - A.half;
  A.lossU = risk + FT * E + FT * sh.SL;   // 실계좌 수수료 기준 계약 1개당... (수량 곱 전) 1R 손실 폭
  try { A.slId = await gStop(env, c, d, sh.SL, P, `sl${z.id}`); }
  catch (e) {   // 손절을 못 걸면 포지션을 들고 있지 않음
    try { await gCloseNow(env, c); } catch (e2) { return goNaked(env, A, `손절 주문 실패 (${e.message}) + 정리 주문도 실패 (${e2.message})`); }   // F1: 기록을 지우지 않음
    await env.DR.delete('auto');
    return rep(`⚠ 손절 주문을 못 걸었어요 → 포지션은 바로 정리했어요.\n${e.message}`);
  }
  const warn = [];
  try { A.tp1Id = await gLimit(env, c, -d * A.half, A.tp1, P, `t1${z.id}`); } catch (e) { warn.push('1차 익절 주문 실패: ' + e.message); }
  if (A.rest > 0) { try { A.tp2Id = await gLimit(env, c, -d * A.rest, A.tp2, P, `t2${z.id}`); } catch (e) { warn.push('2차 익절 주문 실패: ' + e.message); } }
  A.ph = 'open'; await putJ(env, 'auto', A);
  D.n += 1; await putJ(env, 'autoDay', D);
  // 일지에 자동 기록 (버튼 일지와 같은 형식)
  const T = await getJ(env, 'trades', []), id = T.reduce((a, t) => Math.max(a, t.id), 0) + 1;
  const g = p => ((p - E) * d - FT * E - FM * p) / A.lossU;
  T.push({ id, zid: z.id, kind: '강사', how: '자동', auto: true, apBy: z.apBy === 'auto' ? 'auto' : 'hand', sd: z.sd, E, SL: sh.SL, CL: sh.CL, tp1: A.tp1, tp2: A.tp2, R1: sh.R1, mult: sh.mult, r1: g(A.tp1), r2: g(A.tp2), clG: 0, txt: z.txt, tin: Date.now() / 1000, st: 'open', net: isLive(env) ? 'live' : 'test', plan: sh.E, edge: edgeOf(z) });
  await putJ(env, 'trades', T.slice(-500));
  A.tid = id; await putJ(env, 'auto', A);
  return rep([`${isLive(env) ? '실계좌' : '테스트넷'} 진입 ✅ 시장가 ${filled}계약 @ ${fmt(E, P)} (신호 종가 ${fmt(sh.E, P)}, 차이 ${((E - sh.E) * d / sh.E * 100).toFixed(3)}%)`,
    `하드 손절 ${fmt(sh.SL, P)} 걸림 (조건부 #${A.slId})`,
    `1차 익절 ${fmt(A.tp1, P)} × ${A.half} · 2차 ${fmt(A.tp2, P)} × ${A.rest}`,
    `레버리지 ${sh.lev}x 격리 · 1R ${sh.R1.toFixed(2)} USDT · 일지 #${id}`, edgeLine(E, edgeOf(z), d, sh.SL, P), ...warn].join('\n'));
}
/* F1 (12/18): 손절 없는 포지션을 봇이 놓지 않음. 기록(auto)을 ph 'naked'로 남기고 매분 감시가
   ① 포지션 0이면 기록 정리 ② 아니면 손절 조건부 다시 걸기 → 되면 익절·일지까지 정상 진행 ③ 안 되면 바로 정리 시도 ④ 그것도 안 되면 매분 ⚠ 알림 */
async function goNaked(env, A, why) {
  A.ph = 'naked'; A.slId = null; A.nakedT = A.nakedT || Date.now() / 1000; await putJ(env, 'auto', A);
  await push(env, `🚨 손절 없는 포지션 — #${A.zid} ${A.sd}`, `${why}\n봇이 기록을 지우지 않고 매분 손절을 다시 걸거나 정리해요. 급하면 Gate에서 직접 닫아 주세요.`, 5);
}
async function fixNaked(env, cfg, A, pos) {   // 포지션이 있고 손절이 없음 → 손절 → (안 되면) 정리
  const c = cfg.c, d = A.d, P = A.P, rep = m => say(env, `🤖 자동매매 #${A.zid} ${A.sd}\n${m}`);
  A.E = A.E || pos.entry; A.cts = Math.abs(pos.size);
  if (Math.sign(pos.size) !== d) { await push(env, `🚨 포지션 방향이 예상과 반대 — #${A.zid}`, `${pos.size}계약. 봇이 손대지 않아요 — Gate에서 확인해 주세요.`, 5); return; }
  try { A.slId = await gStop(env, c, d, A.SL, P, `sl${A.zid}`); }
  catch (e) {
    try { await gCloseNow(env, c); await putJ(env, 'auto', A); return rep(`손절을 다시 못 걸어서 포지션을 정리했어요 (${e.message}). 다음 감시에서 기록을 마무리해요.`); }
    catch (e2) { A.nakedN = (A.nakedN || 0) + 1; await putJ(env, 'auto', A); return push(env, `🚨 손절 없는 포지션 ${Math.abs(pos.size)}계약 — #${A.zid} (${A.nakedN}분째)`, `손절: ${e.message}\n정리: ${e2.message}\n매분 다시 시도 중. 급하면 Gate에서 직접 닫아 주세요.`, 5); }
  }
  // 손절이 걸림 → 지정가 체결과 같은 마무리 (익절·일지·하루 건수)
  return adoptOpen(env, cfg, A, pos, A.unk ? '진입 확인 (주문 결과를 몰랐음) · 손절 걸림' : '손절 다시 걸림');
}
async function adoptOpen(env, cfg, A, pos, head) {
  const c = cfg.c, d = A.d, P = A.P, rep = m => say(env, `🤖 자동매매 #${A.zid} ${A.sd}\n${m}`);
  const E = +pos.entry || A.E, filled = Math.abs(pos.size), risk = (E - A.SL) * d;
  A.E = E; A.cts = filled; A.tp1 = E + d * 2 * Math.max(risk, 0); A.tp2 = E + d * 4 * Math.max(risk, 0);
  A.half = filled >= 2 ? Math.floor(filled / 2) : filled; A.rest = filled - A.half;
  A.lossU = Math.max(risk, 1e-9) + FT * E + FT * A.SL;
  const warn = [];
  if (risk > 0) {
    try { A.tp1Id = await gLimit(env, c, -d * A.half, A.tp1, P, `t1${A.zid}`); } catch (e) { warn.push('1차 익절 주문 실패: ' + e.message); }
    if (A.rest > 0) { try { A.tp2Id = await gLimit(env, c, -d * A.rest, A.tp2, P, `t2${A.zid}`); } catch (e) { warn.push('2차 익절 주문 실패: ' + e.message); } }
  } else warn.push('평단이 이미 손절 너머 — 익절은 안 걸고 손절에 맡김');
  A.ph = 'open'; A.t = Date.now() / 1000; A.unk = false; await putJ(env, 'auto', A);
  if (!A.counted) { const D = await autoDay(env); D.n += 1; await putJ(env, 'autoDay', D); A.counted = true; }
  if (!A.tid) {
    const T = await getJ(env, 'trades', []), id = T.reduce((a, t) => Math.max(a, t.id), 0) + 1, g = p => ((p - E) * d - FT * E - FM * p) / A.lossU;
    const Zs = await getJ(env, 'zones', []), zz = Zs.find(x => x.id === A.zid);
    T.push({ id, zid: A.zid, kind: '강사', how: A.how || '자동', auto: true, apBy: zz && zz.apBy === 'auto' ? 'auto' : 'hand', sd: A.sd, E, SL: A.SL, CL: A.CL, tp1: A.tp1, tp2: A.tp2, R1: A.R1, mult: A.mult, r1: g(A.tp1), r2: g(A.tp2), clG: 0, txt: zz ? zz.txt : '', tin: Date.now() / 1000, st: 'open', net: isLive(env) ? 'live' : 'test', plan: A.plan || A.edge, edge: A.edge, note: head });
    await putJ(env, 'trades', T.slice(-500)); A.tid = id;
  }
  await putJ(env, 'auto', A);
  return rep([`${head} ✅ ${filled}계약 @ ${fmt(E, P)} · 하드 손절 ${fmt(A.SL, P)} (조건부 #${A.slId})`, risk > 0 ? `1차 익절 ${fmt(A.tp1, P)} × ${A.half} · 2차 ${fmt(A.tp2, P)} × ${A.rest}` : '',
    `1R ${(+A.R1 || 0).toFixed(2)} USDT · 일지 #${A.tid}`, A.edge ? edgeLine(E, A.edge, d, A.SL, P) : '', ...warn].filter(Boolean).join('\n'));
}
// 점검표 8번 줄 (숫자만, 고치지 않음): 진입가가 자리 끝에서 얼마나 떨어졌나 · 같은 손절로 자리 끝에서 샀을 때와 R 차이
function edgeLine(E, edge, d, SL, P) {
  const diff = (E - edge) * d, rE = (E - SL) * d, rEdge = (edge - SL) * d;
  return `자리 끝 ${fmt(edge, P)} · 진입가 − 자리 끝 ${diff >= 0 ? '+' : ''}${fmt(diff, P)} (${(diff / edge * 100).toFixed(2)}%) · 손절폭 ${fmt(rE, P)} (자리 끝이었으면 ${fmt(rEdge, P)})`;
}

/* ---------- 12/17 지정가 진입 (동령 승인): 승인 + 무효화선 있는 '지정가' 자리 ----------
   근접(cfg.near %) 안에 오면 ① 하드 손절 조건부 먼저 ② 자리 끝 지정가. 체결되면(매분 확인) 남은 지정가 취소 → 1차 2R 절반·2차 4R.
   Gate가 포지션 없을 때 손절 조건부를 안 받으면 지정가만 걸고 체결을 본 그 분에 손절을 검(빈틈 최대 약 1분) — 테스트넷에서 확인할 것.
   실계좌 검사(isLive·autoLive)는 시장가 진입과 똑같이 거침. */
async function autoLimit(env, cfg, z, mk, Z) {
  const c = cfg.c, d = z.sd === '롱' ? 1 : -1, P = mk.prec, edge = edgeOf(z), rep = m => say(env, `🤖 자동매매 #${z.id} ${z.sd} · 지정가\n${m}`);
  if (cfg.auto !== 'on' || !autoZ(cfg, z) || howOf(z) !== 'limit' || !z.inv) return false;
  if (isLive(env) && !cfg.autoLive) { await rep('실계좌 모드인데 /자동 실계좌 확인 을 안 해서 주문 안 넣었어요.'); return false; }
  if (!env.GATE_KEY || !env.GATE_SECRET) { await rep('키가 없어서 주문 안 넣었어요 (GATE_KEY·GATE_SECRET).'); return false; }
  if (await getJ(env, 'auto', null)) return false;
  const D = await autoDay(env);
  if (D.n >= cfg.autoMax) { await rep(`오늘 ${D.n}건 다 써서 지정가 안 걸어요 (하루 ${cfg.autoMax}건).`); return false; }
  if (D.usd <= -dayCap(cfg)) { await rep(`오늘 ${usd(D.usd)} — 하루 손실 한도라 지정가 안 걸어요.`); return false; }
  if (cfg._rs.cum <= -cumCap()) { await rep(`누적 ${usd(cfg._rs.cum)} — 원장의 멈춤선이라 자동 진입 안 해요.`); return false; }
  if (cfg.ctr === 'block' && !mk.allow.includes(z.sd)) { await rep('날봉 반대 방향 막기(/반대 막기)라 지정가 안 걸어요.'); return false; }
  if (z.sd === '롱' ? mk.last < z.lo : mk.last > z.hi) { await rep(`현재가 ${fmt(mk.last, P)}가 이미 자리 먼 끝 너머라 지정가 안 걸어요 (걸면 바로 체결돼 자리 밖에서 삼).`); return false; }   // 12/19 버그 고침
  const sh = sheet(z, mk, cfg, Z, 'limit', edge);
  if (sh.pass) { await rep(`지정가 안 걸었어요 — ${sh.text}`); return false; }
  if ((mk.last - sh.SL) * d <= 0) { await rep(`현재가 ${fmt(mk.last, P)}가 이미 손절 ${fmt(sh.SL, P)} 너머라 안 걸어요.`); return false; }
  try {
    const pos = await gPos(env, c);
    if (pos.size !== 0) { await rep(`거래소에 이미 포지션(${pos.size}계약)이 있어서 패스. 손으로 연 포지션은 봇이 안 건드려요.`); return false; }
    const acc = await gx(env, 'GET', `${FU}accounts`), avail = +acc.available || 0;
    const need = sh.cts * mk.qm * edge / sh.lev * 1.05 + sh.cts * mk.qm * edge * FT * 2;
    if (avail < need) { await rep(`사용 가능 증거금 ${avail.toFixed(2)} < 필요 ${need.toFixed(2)} USDT라 패스.`); return false; }
    await gx(env, 'POST', `${FU}positions/${c}/leverage`, `leverage=${sh.lev}`);
  } catch (e) { await rep(`주문 전 점검 실패 — 주문 안 넣었어요.\n${e.message}`); return false; }
  const A = { zid: z.id, sd: z.sd, d, P, ph: 'placing', how: 'limit', t: Date.now() / 1000, R1: sh.R1, SL: sh.SL, CL: sh.CL, cts: sh.cts, ordered: sh.cts, qm: mk.qm, edge, mult: sh.mult, lev: sh.lev };
  await putJ(env, 'auto', A);
  // F3 (12/18): 손절 조건부를 먼저 못 걸면 지정가를 걸지 않음 (체결 뒤 손절 없는 시간을 만들지 않으려고)
  try { A.slId = await gStop(env, c, d, sh.SL, P, `sl${z.id}`); }
  catch (e) {
    await env.DR.delete('auto');
    if (!e.status || e.status === 429 || e.status >= 500) { await rep(`손절 조건부가 일시 오류로 안 걸려서 지정가도 안 걸었어요 — 1시간 뒤 다시 시도.\n${e.message}`); return false; }
    cfg.stopFirst = 'no'; await putJ(env, 'cfg', cfg);
    await rep(`⚠ 거래소가 포지션 없을 때 손절 조건부를 거절해요 → 지정가 방식은 쓸 수 없어요 (손절 없는 시간이 생김). /방식 ${z.id} 마감 으로 바꿔 주세요.\n${e.message}`); return false;
  }
  const slNote = '';
  try { const o = await gx(env, 'POST', `${FU}orders`, '', { contract: c, size: d * sh.cts, price: pStr(edge, P), tif: 'gtc', text: `t-dr-lm${z.id}` }); A.oid = o.id; }
  catch (e) {
    if (A.slId) { try { await gx(env, 'DELETE', `${FU}price_orders/${A.slId}`); } catch (e2) {} }
    await env.DR.delete('auto'); await rep(`지정가 주문 실패 — 걸린 것 없음.\n${e.message}`); return false;
  }
  A.ph = 'pending'; await putJ(env, 'auto', A);
  await rep([`${isLive(env) ? '실계좌' : '테스트넷'} 지정가 ${d > 0 ? '매수' : '매도'} ${fmt(edge, P)} × ${sh.cts}계약 걸었어요 (자리 끝 · 현재가 ${fmt(mk.last, P)})`,
    A.slId ? `하드 손절 ${fmt(sh.SL, P)} 먼저 걸림 (조건부 #${A.slId}) — 무효화선 ${fmt(z.inv, P)}의 1% 바깥` : slNote,
    `1R ${sh.R1.toFixed(2)} USDT${sh.mult < 1 ? ' (날봉 반대 → 절반)' : ''} · ${sh.lev}x 격리 · 체결되면 1차 2R 절반 · 2차 4R`,
    '취소되는 때: 자리 틀림·만료·지움 · /대기 · /방식 마감 · /무효 바꿈 · /정지 · /청산 · 하루 한도'].join('\n'));
  return true;
}
// 지정가 대기 취소 (zid가 주어지면 그 자리의 대기만). 그 사이 체결됐으면 취소하지 않고 다음 감시에서 손절·익절을 걸게 둠
async function limitCancel(env, zid, why) {
  const A = await getJ(env, 'auto', null);
  if (!A || !(A.ph === 'pending' || A.ph === 'placing') || (zid != null && A.zid !== zid)) return false;
  const cfg = await cfgOf(env), c = cfg.c, rep = m => say(env, `🤖 자동매매 #${A.zid} ${A.sd} · 지정가\n${m}`), out = [];
  if (A.oid) { try { await gx(env, 'DELETE', `${FU}orders/${A.oid}`); } catch (e) { out.push('지정가 취소: ' + String(e.message).slice(0, 100)); } }
  let pos = { size: 0 }; try { pos = await gPos(env, c); } catch (e) { out.push('포지션 확인 실패: ' + String(e.message).slice(0, 100)); }
  if (pos.size !== 0) { await rep(`취소하려는 사이 체결됐어요 (${pos.size}계약) — 다음 1분 감시에서 손절·익절을 걸어요.`); return false; }
  if (A.slId) { try { await gx(env, 'DELETE', `${FU}price_orders/${A.slId}`); } catch (e) { out.push('손절 조건부 취소: ' + String(e.message).slice(0, 100)); } }
  await env.DR.delete('auto');
  await rep([`지정가 취소 — ${why}. 들어간 것 없음.`, ...out].join('\n'));
  return true;
}

// 매분: 진행 중인 자동 매매 따라가기 (1차 체결 → 손절 본절로 · 포지션 0 → 결과 기록)
async function autoWatch(env, cfg) {
  const A = await getJ(env, 'auto', null);
  if (!A || !env.GATE_KEY) return;
  const c = cfg.c, d = A.d, P = A.P, rep = m => say(env, `🤖 자동매매 #${A.zid} ${A.sd}\n${m}`);
  const pos = await gPos(env, c);
  if (A.ph === 'naked') {   // F1
    if (pos.size === 0) { await gCancelAll(env, c); await env.DR.delete('auto'); return rep('손절 없던 포지션이 이제 0계약 — 기록 정리했어요. (어떻게 닫혔는지는 Gate 기록에서 확인)'); }
    return fixNaked(env, cfg, A, pos);
  }
  if (A.ph === 'placing' && pos.size === 0) {   // 지정가 거는 도중 멈췄던 경우 (2분 지나면 정리)
    if (Date.now() / 1000 - A.t < 120) return;
    A.ph = 'pending'; await putJ(env, 'auto', A);
    if (!A.oid) return limitCancel(env, null, '거는 도중 멈췄던 기록 정리');
  }
  if (A.ph === 'pending' || A.ph === 'placing') {
    if (pos.size === 0) {   // 아직 안 닿음 → 자리·승인·한도가 그대로인지 확인, 아니면 취소
      let o = null; try { o = await gx(env, 'GET', `${FU}orders/${A.oid}`); } catch (e) {}
      if (o && o.status === 'finished' && o.finish_as !== 'filled') return limitCancel(env, null, `거래소에서 지정가가 끝남 (${o.finish_as})`);
      const Z = await getJ(env, 'zones', []), z = Z.find(x => x.id === A.zid), now = Date.now() / 1000, D = await autoDay(env);
      const why = !z ? '자리 없음 (지움·만료·틀림)' : z.st === 'done' ? '자리 틀림' : z.exp <= now ? '자리 만료' : apOf(z) !== 'ok' ? '대기로 되돌림'
        : howOf(z) !== 'limit' ? '방식 바뀜' : cfg.auto !== 'on' ? '자동 꺼짐' : D.n >= cfg.autoMax ? `오늘 ${D.n}건 다 씀` : D.usd <= -dayCap(cfg) ? '하루 손실 한도'
        : cfg._rs.cum <= -cumCap() ? '누적 멈춤선' : (isLive(env) && !cfg.autoLive) ? '실계좌 확인 없음' : null;
      if (why) return limitCancel(env, null, why);
      return;
    }
    // 체결 (전부 또는 일부): 남은 지정가 취소 → 실제 수량·평단으로 손절·익절
    if (Math.sign(pos.size) !== d) return rep(`⚠ 지정가 대기 중인데 포지션 방향이 반대예요 (${pos.size}계약). 손으로 연 것 같아요 — 확인해 주세요.`);
    try { await gx(env, 'DELETE', `${FU}orders/${A.oid}`); } catch (e) {}
    const p2 = await gPos(env, c), filled = Math.abs(p2.size || pos.size), E = +(p2.entry || pos.entry) || A.edge;
    const risk = (E - A.SL) * d;
    if (!(risk > 0)) {
      try { await gCancelAll(env, c); await gCloseNow(env, c); } catch (e) { A.E = E; A.cts = filled; return goNaked(env, A, `체결가 ${fmt(E, P)}가 손절 너머인데 정리 실패 (${e.message})`); }   // F1
      await env.DR.delete('auto'); return rep(`체결가 ${fmt(E, P)}가 손절 ${fmt(A.SL, P)} 너머 → 바로 정리했어요.`);
    }
    const late = !A.slId;
    if (late) {
      try { A.slId = await gStop(env, c, d, A.SL, P, `sl${A.zid}`); }
      catch (e) {
        try { await gCloseNow(env, c); } catch (e2) { A.E = E; A.cts = filled; return goNaked(env, A, `지정가 체결 뒤 손절 실패 (${e.message}) + 정리 실패 (${e2.message})`); }   // F1
        await env.DR.delete('auto'); return rep(`⚠ 체결 뒤 손절 주문을 못 걸었어요 → 포지션은 바로 정리했어요.\n${e.message}`);
      }
    }
    A.E = E; A.cts = filled; A.tp1 = E + d * 2 * risk; A.tp2 = E + d * 4 * risk;
    A.half = filled >= 2 ? Math.floor(filled / 2) : filled; A.rest = filled - A.half;
    A.lossU = risk + FM * E + FT * A.SL;
    const warn = [];
    try { A.tp1Id = await gLimit(env, c, -d * A.half, A.tp1, P, `t1${A.zid}`); } catch (e) { warn.push('1차 익절 주문 실패: ' + e.message); }
    if (A.rest > 0) { try { A.tp2Id = await gLimit(env, c, -d * A.rest, A.tp2, P, `t2${A.zid}`); } catch (e) { warn.push('2차 익절 주문 실패: ' + e.message); } }
    A.ph = 'open'; A.t = Date.now() / 1000; await putJ(env, 'auto', A);
    const D = await autoDay(env); D.n += 1; await putJ(env, 'autoDay', D);
    const T = await getJ(env, 'trades', []), id = T.reduce((a, t) => Math.max(a, t.id), 0) + 1;
    const g = p => ((p - E) * d - FM * E - FM * p) / A.lossU;
    const Zs = await getJ(env, 'zones', []), zz = Zs.find(x => x.id === A.zid);
    T.push({ id, zid: A.zid, kind: '강사', how: '자동·지정가', auto: true, sd: A.sd, E, SL: A.SL, CL: A.CL, tp1: A.tp1, tp2: A.tp2, R1: A.R1, mult: A.mult, r1: g(A.tp1), r2: g(A.tp2), clG: 0, txt: zz ? zz.txt : '', tin: Date.now() / 1000, st: 'open', net: isLive(env) ? 'live' : 'test', plan: A.edge, edge: A.edge });
    await putJ(env, 'trades', T.slice(-500));
    A.tid = id; await putJ(env, 'auto', A);
    return rep([`${isLive(env) ? '실계좌' : '테스트넷'} 지정가 체결 ✅ ${filled}계약 @ ${fmt(E, P)}${filled < (A.ordered || filled) ? ' (일부)' : ''} — 남은 지정가 취소`,
      late ? `하드 손절 ${fmt(A.SL, P)} 체결 뒤에 걸림 (조건부 #${A.slId})` : `하드 손절 ${fmt(A.SL, P)} 그대로 (조건부 #${A.slId})`,
      `1차 익절 ${fmt(A.tp1, P)} × ${A.half} · 2차 ${fmt(A.tp2, P)} × ${A.rest}`,
      `1R ${A.R1.toFixed(2)} USDT · 일지 #${id}`, edgeLine(E, A.edge, d, A.SL, P), ...warn].join('\n'));
  }
  if (A.ph === 'entering') {   // 진입 도중 멈췄던 경우 · F2: 진입 결과를 모르는 경우
    if (pos.size !== 0) { A.ph = 'naked'; await putJ(env, 'auto', A); return fixNaked(env, cfg, A, pos); }   // 포지션이 있으면 정리가 아니라 손절부터 걸고 이어감
    if (Date.now() / 1000 - A.t < 120 && !A.unk) return;
    if (A.unk && Date.now() / 1000 - A.t < 180) return;   // 결과 모름: 거래소 반영이 늦을 수 있어 3분까지는 기다림
    await env.DR.delete('auto'); return rep(A.unk ? '진입 주문 결과를 3분 동안 확인했는데 포지션이 없어요 — 안 들어간 것으로 정리.' : '진입 도중 멈췄던 기록을 지웠어요 (포지션 없음).');
  }
  if (A.ph === 'open' && A.tp1Id && pos.size !== 0) {
    const o = await gx(env, 'GET', `${FU}orders/${A.tp1Id}`);
    if (o.status === 'finished' && o.finish_as === 'filled') {
      A.ph = 'tp1';
      try { await gx(env, 'DELETE', `${FU}price_orders/${A.slId}`); } catch (e) {}
      try { A.slId = await gStop(env, c, d, A.E, P, `be${A.zid}`); A.beOk = true; }
      catch (e) { A.beOk = false; await rep(`⚠ 본절 손절을 못 걸었어요 — 원래 손절 ${fmt(A.SL, P)}로 다시 거는 중. ${e.message}`); try { A.slId = await gStop(env, c, d, A.SL, P, `sl${A.zid}`); } catch (e2) {} }
      await putJ(env, 'auto', A);
      const T = await getJ(env, 'trades', []), t = T.find(x => x.id === A.tid); if (t) { t.st = 'tp1'; await putJ(env, 'trades', T); }
      return rep(`1차 익절 체결 🎯 ${A.half}계약 @ ${fmt(A.tp1, P)}${A.beOk ? `\n손절을 본절 ${fmt(A.E, P)}로 옮겼어요.` : ''}`);
    }
  }
  if (pos.size !== 0) {
    if (Math.sign(pos.size) !== d) await rep(`⚠ 포지션 방향이 예상과 달라요 (${pos.size}계약). 확인해 주세요.`);
    return;
  }
  // 포지션 0 → 끝. 남은 주문 정리 + 결과
  const left = await gCancelAll(env, c);
  let how = A.ph === 'tp1' ? '1차 후 본절' : '하드 손절', R;
  const T = await getJ(env, 'trades', []), t = T.find(x => x.id === A.tid);
  const r1 = t ? t.r1 : 2, r2 = t ? t.r2 : 4, hr = A.cts ? A.half / A.cts : 0.5;
  if (A.ph === 'tp1') {
    let full = false; if (A.tp2Id) { try { const o2 = await gx(env, 'GET', `${FU}orders/${A.tp2Id}`); full = o2.finish_as === 'filled'; } catch (e) {} } else full = true;
    R = full ? hr * r1 + (1 - hr) * r2 : hr * r1; if (full) how = A.tp2Id ? '2차 익절' : '1차 익절(전량)';
  } else {
    let tp1 = false; if (A.tp1Id) { try { const o1 = await gx(env, 'GET', `${FU}orders/${A.tp1Id}`); tp1 = o1.finish_as === 'filled'; } catch (e) {} }
    if (tp1 && !A.tp2Id) { R = r1; how = '1차 익절(전량)'; } else R = -1;
  }
  let pnl = null, Ract = null;
  try {
    const pc = await gx(env, 'GET', `${FU}position_close`, `contract=${c}&limit=1`);
    if (pc[0] && +pc[0].time >= A.t - 60) { pnl = +pc[0].pnl; Ract = (+pc[0].pnl_pnl - A.cts * A.qm * A.E * FT * 2) / A.R1; }   // 실계좌 수수료(시장가 기준, 보수적)로 다시 계산
  } catch (e) {}
  if (t) { t.st = 'done'; t.R = R; t.res = how + ' (자동)'; t.tout = Date.now() / 1000; t.usd = R * t.R1; t.pnl = pnl; t.Ract = Ract; await putJ(env, 'trades', T); }
  const D = await autoDay(env); D.R += R; D.usd += R * A.R1; await putJ(env, 'autoDay', D);
  if (R < 0) { try { const Z = await getJ(env, 'zones', []), z = Z.find(x => x.id === A.zid); if (z) { z.st = 'done'; await putJ(env, 'zones', Z); } } catch (e) {} }   // 12/19: 손절로 끝난 자리는 끝냄 — 같은 자리에 다시 들어가지 않음(일지 #2)
  await env.DR.delete('auto');
  return rep([`끝 — ${how} · 계획 기준 ${R >= 0 ? '+' : ''}${R.toFixed(2)}R`,
    Ract !== null ? `실제 체결 기준 ${Ract >= 0 ? '+' : ''}${Ract.toFixed(2)}R (실계좌 수수료로 환산) · 거래소 손익 ${pnl.toFixed(2)} USDT` : '실제 체결 손익은 못 받아왔어요',
    `오늘 ${D.n}건 · ${usd(D.usd)}${D.usd <= -dayCap(cfg) ? ' → 손실 한도, 오늘은 더 안 들어가요' : ''}`, ...left,
    t ? summary(T) : ''].join('\n'));
}

// 텔레그램 명령: /자동 · /자동 켜기 · /자동 끄기 · /정지 · /청산 · /자동 점검 · /자동 연습 · /자동 실계좌 확인 · /자동 건수 3 · /자동 손실 2
async function autoCmd(env, cfg, cmd) {
  const a = cmd[0] === '/정지' ? '끄기' : cmd[0] === '/청산' ? '청산' : (cmd[1] || '');
  if (a === '켜기' || a === 'on') { cfg.auto = 'on'; await putJ(env, 'cfg', cfg); return say(env, `자동매매 켰어요.\n${await autoStatus(env, cfg)}`); }
  if (a === '끄기' || a === 'off') { cfg.auto = 'off'; await putJ(env, 'cfg', cfg); await say(env, `자동매매 껐어요 — 새 주문은 안 넣어요. 진행 중인 포지션의 손절·익절 주문은 거래소에 그대로 있어요 (/청산 으로 전부 정리).`); await limitCancel(env, null, '자동 끔'); return; }
  if (a === '건수' && +cmd[2] > RULE.max) return say(env, `하루 최대는 원장상 ${RULE.max}건이에요 (줄이기만 돼요).`);
  if (a === '손실' && +cmd[2] > RULE.loss) return say(env, `하루 손실 한도는 원장상 −${RULE.loss}R이에요 (줄이기만 돼요).`);
  if (a === '건수' && +cmd[2] > 0) { cfg.autoMax = +cmd[2]; await putJ(env, 'cfg', cfg); return say(env, `하루 최대 ${cfg.autoMax}건`); }
  if (a === '손실' && +cmd[2] > 0) { cfg.autoLoss = +cmd[2]; await putJ(env, 'cfg', cfg); return say(env, `하루 손실 −${cfg.autoLoss}R이면 그날 정지`); }
  if (a === '실계좌') {
    if (!isLive(env)) return say(env, '지금은 테스트넷이에요. 실계좌로 바꾸려면 Cloudflare 변수 GATE_NET=live 와 실계좌 키를 먼저 넣어야 해요.');
    if (cmd[2] !== '확인') return say(env, '실계좌 자동 주문을 켜려면 /자동 실계좌 확인 이라고 보내 주세요. 1R 설정을 먼저 확인하세요 (/설정).');
    cfg.autoLive = true; await putJ(env, 'cfg', cfg); return say(env, `실계좌 자동 주문 허용.\n${await autoStatus(env, cfg)}`);
  }
  if (a === '청산') {
    const r = await gCancelAll(env, cfg.c); let m = '';
    try { const p = await gPos(env, cfg.c); if (p.size !== 0) { await gCloseNow(env, cfg.c); m = `포지션 ${p.size}계약 시장가 정리 요청.`; } else m = '열린 포지션 없음.'; } catch (e) { m = `⚠ 정리 실패 — Gate에서 직접 닫아 주세요! ${e.message}`; }
    cfg.auto = 'off'; await putJ(env, 'cfg', cfg);
    { const A0 = await getJ(env, 'auto', null); if (A0 && (A0.ph === 'pending' || A0.ph === 'placing')) await env.DR.delete('auto'); }   // 체결 안 된 지정가 기록은 바로 지움 (주문은 위에서 취소됨)
    return say(env, `🧯 청산: 미체결·조건부 주문 취소 · ${m}\n자동매매도 껐어요. 결과 기록은 다음 1분 감시 때 남겨요.${r.length ? '\n' + r.join('\n') : ''}`);
  }
  if (a === '점검') {
    try {
      const acc = await gx(env, 'GET', `${FU}accounts`), p = await gPos(env, cfg.c);
      return say(env, `🔑 ${isLive(env) ? '실계좌' : '테스트넷'} 연결 OK\n잔고 ${(+acc.total).toFixed(2)} · 사용 가능 ${(+acc.available).toFixed(2)} ${acc.currency || 'USDT'}\n${cfg.c} 포지션 ${p.size}계약${p.size ? ` @ ${fmt(p.entry)} · ${p.lev}x` : ''}`);
    } catch (e) { return say(env, `🔑 연결 실패 ❌\n${e.message}\n(키를 Secret으로 넣었는지, 선물 권한이 켜졌는지, 테스트넷 키인지 확인)`); }
  }
  if (a === '연습') {   // 테스트넷 전용: 1계약 롱 → 손절 조건부 → 익절 지정가 → 전부 취소·정리. 주문 경로가 다 되는지 확인
    if (isLive(env)) return say(env, '연습은 테스트넷에서만 돼요.');
    if (await getJ(env, 'auto', null)) return say(env, '자동 매매가 진행 중이라 연습 안 해요.');
    const out = [], c = cfg.c;
    try {
      const p0 = await gPos(env, c); if (p0.size !== 0) return say(env, `테스트넷에 포지션(${p0.size})이 있어서 연습 안 해요.`);
      const info = await gate(`contracts/${c}`), P = decimals(info.order_price_round), L = await lastPrice(c);
      await gx(env, 'POST', `${FU}positions/${c}/leverage`, 'leverage=5'); out.push('① 레버리지 5x 격리 ✅');
      const o = await gx(env, 'POST', `${FU}orders`, '', { contract: c, size: 1, price: '0', tif: 'ioc', text: 't-dr-drill' });
      out.push(`② 시장가 롱 1계약 → ${o.finish_as || o.status} @ ${o.fill_price}`);
      const sl = await gStop(env, c, 1, L * 0.97, P, 'drsl'); out.push(`③ 하드 손절 조건부 ${fmt(L * 0.97, P)} ✅ #${sl}`);
      const tp = await gLimit(env, c, -1, L * 1.03, P, 'drtp'); out.push(`④ 감소 전용 익절 지정가 ${fmt(L * 1.03, P)} ✅ #${tp}`);
      const so = await gx(env, 'GET', `${FU}price_orders/${sl}`); out.push(`⑤ 손절 상태 조회: ${so.status || so.finish_as || (so.trigger && so.trigger.price ? '걸려 있음 · 발동가 ' + so.trigger.price : '응답 필드 ' + Object.keys(so).slice(0, 8).join(','))} ✅`);   // 12/15 테스트넷: status가 비어 있었음 → 다른 필드로 표시
    } catch (e) { out.push(`❌ ${e.message}`); }
    out.push(...(await gCancelAll(env, c)));
    try { const p = await gPos(env, c); if (p.size !== 0) await gCloseNow(env, c); out.push('⑥ 주문 취소·포지션 정리 ✅'); } catch (e) { out.push(`⚠ 정리 실패 — 테스트넷에서 직접 닫아 주세요 ${e.message}`); }
    try { const p = await gPos(env, c); out.push(`⑦ 남은 포지션 ${p.size}계약`); } catch (e) {}
    // ⑧ 12/17 지정가 설계 확인: 포지션이 없을 때 손절 조건부를 Gate가 받는지 (받으면 바로 취소)
    try {
      const L2 = await lastPrice(c), P2 = decimals((await gate(`contracts/${c}`)).order_price_round), id8 = await gStop(env, c, 1, L2 * 0.95, P2, 'dr8');
      try { await gx(env, 'DELETE', `${FU}price_orders/${id8}`); } catch (e) {}
      out.push(`⑧ 포지션 없이 손절 조건부: 받음 ✅ (#${id8}, 바로 취소) → 지정가 방식은 손절을 먼저 걸 수 있어요`);
      cfg.stopFirst = 'yes'; await putJ(env, 'cfg', cfg);
    } catch (e) {
      const tmp = !e.status || e.status === 429 || e.status >= 500;
      if (!tmp) { cfg.stopFirst = 'no'; await putJ(env, 'cfg', cfg); }
      out.push(`⑧ 포지션 없이 손절 조건부: ${tmp ? '확인 못 함(일시 오류)' : '안 받음'} — ${String(e.message).slice(0, 120)}${tmp ? '' : ' → 지정가 방식은 막아요 (손절 없는 시간이 생기므로)'}`);
    }
    return say(env, `🧪 테스트넷 주문 연습\n${out.join('\n')}`);
  }
  return say(env, `${await autoStatus(env, cfg)}\n\n/자동 켜기 · /자동 끄기(=/정지) · /청산 (전부 정리+끄기)\n/자동 점검 (키·잔고 확인) · /자동 연습 (테스트넷 주문 경로 시험)\n/자동 건수 3 · /자동 손실 2`);
}

/* ---------- 매분 실행 ---------- */
async function tick(env) {
  if (!env.TG_CHAT) return;
  const cfg = await cfgOf(env); let Z = await getJ(env, 'zones', []);
  const now = Date.now() / 1000; let dirty = false;
  try { await morning(env, cfg, Z, now); } catch (e) {}
  try { await autoWatch(env, cfg); if (await env.DR.get('autoErr')) await env.DR.delete('autoErr'); } catch (e) {
    const m = String(e.message || e).slice(0, 300), old = await env.DR.get('autoErr');
    if (old !== m) { await env.DR.put('autoErr', m); await say(env, `🤖 자동매매 감시 오류 (같은 오류는 한 번만 알려요)\n${m}`); }
  }
  for (const z of Z) if (apOf(z) === 'wait' && z.t && z.exp > z.t + WAIT_LIFE) { z.exp = z.t + WAIT_LIFE; dirty = true; }   // 12/19: 예전에 저장된 대기 자리도 24시간
  const live = Z.filter(z => z.exp > now && z.st !== 'done');
  if (live.length !== Z.length) { Z = live; dirty = true; }
  if (!Z.length) { if (dirty) await putJ(env, 'zones', Z); return; }
  const st = await getJ(env, 'st', { lastBar: 0 });
  const last = await lastPrice(cfg.c);
  // 근접 알림
  let mk = null;
  for (const z of Z) {
    const edge = z.sd === '롱' ? z.hi : z.lo, dist = Math.abs(last - edge) / last * 100;
    const inside = last >= z.lo && last <= z.hi;
    if (!z.near && z.watch && (dist <= cfg.near || inside)) {   // 12/19: 관찰 자리는 짧은 알림만 (주문서·버튼 없음)
      await push(env, `👀 관찰 자리 #${z.id} 근처 (${dist.toFixed(2)}%)`, `${zLine(z)}\n현재가 ${fmt(last)} — 자동 주문 안 나감 (강사가 매매를 준비한 곳). 들어갈 자리면 아래 [관찰 → 승인]`, 3, { inline_keyboard: apKb(z) });
      z.near = true; dirty = true; continue;
    }
    if (!z.near && (dist <= cfg.near || inside)) {
      if (!mk) { try { mk = await market(cfg.c); } catch (e) { break; } }   // F4: 시세가 막히면 근처 알림은 다음 분으로 (z.near 안 바꿈)
      if (cfg.ctr === 'block' && !mk.allow.includes(z.sd)) { z.near = true; dirty = true; continue; }
      const sh = sheet(z, mk, cfg, Z, 'limit'), autoOn = autoZ(cfg, z);   // 12/17: 승인된 자리만 자동
      if (isWaitZ(z)) { await waitAlert(env, z, sh, `${zTag(z)} ${z.sd} 자리 #${z.id} 근처 (${dist.toFixed(2)}%)${sh.pass ? ' — 패스' : ''}`, `현재가 ${fmt(last)}`, '강사', '지정가', sh.pass ? 3 : 4); if (sh.CL) z.cl = sh.CL; z.near = true; dirty = true; continue; }
      const kb = sh.pass || autoOn ? null : await planButtons(env, z, sh, z.own ? '내' : '강사', '지정가');
      const tail = autoOn ? (howOf(z) === 'limit' ? '\n\n🤖 자동매매 켜짐 · 지정가 방식 — 봇이 자리 끝 지정가를 걸어요 (따로 알림). 손으로 넣지 마세요.' : '\n\n🤖 자동매매 켜짐 — 손으로 넣지 마세요. 1H 마감으로 확인되면 봇이 주문을 넣어요.')
        : `${cfg.auto === 'on' && apOf(z) === 'wait' ? `\n\n⏸ [대기] 자리라 자동 주문 안 해요 — 맞으면 /승인 ${z.id}` : ''}\n\n손으로 지정가를 걸었으면 체결된 뒤 [✋ 손으로 들어갔음]을 눌러 주세요 (일지에 기록 — 자동 주문 버튼 아님).`;
      await push(env, `${zTag(z)} ${z.sd} 자리 #${z.id} 근처 (${dist.toFixed(2)}%)${sh.pass ? ' — 패스' : ''}`, `${zLine(z)}\n현재가 ${fmt(last)}\n\n${sh.text}${sh.pass ? '' : tail}`, sh.pass ? 3 : 4, kb);
      if (sh.CL) z.cl = sh.CL;
      z.near = true; dirty = true;
    }
  }
  // 12/17 지정가 걸기: 승인·지정가·무효화선 있는 자리, 진행 중 자동 매매 없음, 자리 끝이 근접 거리 안(또는 자리 안). 같은 자리는 1시간에 한 번만 시도
  if (cfg.auto === 'on') {
    const LZ = Z.filter(z => autoZ(cfg, z) && howOf(z) === 'limit' && z.inv && z.st !== 'done' && z.exp > now);
    if (LZ.length && !(await getJ(env, 'auto', null))) {
      for (const z of LZ) {
        const e = edgeOf(z), dist = Math.abs(last - e) / last * 100, inside = last >= z.lo && last <= z.hi;
        if (z.sd === '롱' ? last < z.lo : last > z.hi) continue;   // 12/19 버그 고침(일지 #2): 값이 이미 자리 먼 끝 너머면 안 검 — 걸면 그 자리에서 바로 시장가처럼 체결됐음
        if (!(dist <= cfg.near || inside) || (z.lpT && now - z.lpT < 3600)) continue;
        if (!mk) { try { mk = await market(cfg.c); } catch (e) { break; } }
        z.lpT = now; dirty = true;
        if (await autoLimit(env, cfg, z, mk, Z)) break;
      }
    }
  }
  // 1H 마감 확인 (새 1시간봉이 마감됐을 때 한 번)
  const hourStart = Math.floor(now / 3600) * 3600, closedBar = hourStart - 3600;
  if (closedBar > st.lastBar && now - hourStart >= 60) {   // 12/19 ⓐ: 정각 그 분(:00)엔 Gate에 요청이 몰려 429 → 다음 분(:01) 감시에서 확인
   st.err = null;
   try {
    try { mk = mk || await market(cfg.c); }
    catch (e) {   // F4 (12/18): 시세를 못 받으면 이 시간 확인을 미루고 다음 분에 다시 (10분까지). 그 뒤엔 건너뛰고 알림
      if (now - hourStart < 600) { if (!st.retry) await say(env, `⏳ 정각 1H 확인용 시세를 못 받았어요 (${String(e.message).slice(0, 60)}) — 10분까지 매분 다시 시도해요.`); st.retry = (st.retry || 0) + 1; await putJ(env, 'st', st); if (dirty) await putJ(env, 'zones', Z.filter(z => z.st !== 'done')); return; }
      st.lastBar = closedBar; st.retry = 0; throw e;
    }
    if (st.retry) { await say(env, `✅ 정각 1H 확인 다시 됨 (${st.retry}분 늦게)`); st.retry = 0; }
    st.lastBar = closedBar;
    const bi = mk.H.findIndex(x => x.t === closedBar), b = bi >= 0 ? mk.H[bi] : null, pb = bi > 0 ? mk.H[bi - 1] : null;
    if (b) {
      if (followLines(Z, mk)) { dirty = true; await putJ(env, 'zones', Z); }   // 녹색선 자리는 뒤에서 오류가 나도 옮긴 값이 남게 먼저 저장
      // 시험 신호: 이 봉이나 직전 봉이 자리에 닿고, 종가는 자리 반대편으로 안 빠졌고, CPR 근사 모양 → cfg.testR
      const testSig = async z => {
        if (z.watch || !(z.st === 'new' || z.st === '근처') || !pb) return false;
        const d = z.sd === '롱' ? 1 : -1, lo2 = Math.min(b.l, pb.l), hi2 = Math.max(b.h, pb.h);
        const at = d > 0 ? (lo2 <= z.hi && b.c >= z.lo) : (hi2 >= z.lo && b.c <= z.hi);
        if (!at || !cprLike(pb, b, z.sd, cfg.cprR)) return false;
        if (cfg.ctr === 'block' && !mk.allow.includes(z.sd)) return false;
        const sh = sheet(z, mk, cfg, Z, 'market', b.c, { cap: cfg.testR });
        z.st = '진입 검토';
        if (sh.pass) return true;
        const vr = (b.v / pb.v).toFixed(2), br = (Math.abs(b.c - b.o) / Math.abs(pb.c - pb.o)).toFixed(2);
        await push(env, `🧪 ${zTag(z)} ${z.sd} 자리 #${z.id} 시험 신호 ${sh.mult < 1 ? '½R' : '1R'} (CPR 근사)`, `${zLine(z)}\n직전 봉을 반대로 덮은 1H 마감 · 몸통 ${br}배 · 거래량 ${vr}배 (종가 ${fmt(b.c)})\n날봉 ${mk.core.name}\n진짜 CPR이 아니라 근사 신호예요 (확인된 진짜 CPR 12개 중 10개 일치). 멤버방에 강사 CPR이 같이 떴는지 확인.\n\n${sh.text}\n\n${draft(z, mk, sh, '1H 마감 · CPR 근사 시험 신호')}`, 4, await planButtons(env, z, sh, '시험', '1H 마감'));
        z.test = true; return true;
      };
      for (const z of Z) {
        if (z.t > b.t + 3600 || z.watch) continue;   // 등록 전 봉은 안 봄 · 관찰 자리는 진입 신호 없음
        const d = z.sd === '롱' ? 1 : -1, rng = b.h - b.l || 1;
        const touched = d > 0 ? b.l <= z.hi : b.h >= z.lo;
        if (!touched) { if (await testSig(z)) dirty = true; continue; }
        const ss = structStop(mk, z), clv = z.cl || (ss ? ss.cl : (d > 0 ? z.lo : z.hi));
        const broke = d > 0 ? b.c < clv : b.c > clv;                  // 자리를 찌른 것만으로는 안 깨짐 — 판단 손절선 너머 마감이어야 깨짐
        const inZone = d > 0 ? b.c >= z.lo : b.c <= z.hi;
        const okShape = inZone && (d > 0 ? (b.c - b.l) >= 0.5 * rng : (b.h - b.c) >= 0.5 * rng);
        if (broke) {
          await push(env, `${zTag(z)} ${z.sd} 자리 #${z.id} 틀림 — 미체결 주문 취소`, `${zLine(z)}\n1H 종가 ${fmt(b.c)}가 기준선 ${fmt(clv)} 너머에서 마감했어요.\n새로 들어가진 마세요. 이미 들어간 포지션은 하드 손절에 맡겨요 (백테스트 4경우 모두 마감 정리보다 하드에 맡기는 쪽이 건당 +0.15~0.24R 나음).`, 5);
          z.st = 'done'; dirty = true;
        } else if (okShape && (z.st === 'new' || z.st === '근처')) {
          if (cfg.ctr === 'block' && !mk.allow.includes(z.sd)) continue;
          const sh = sheet(z, mk, cfg, Z, 'market', b.c);
          if (sh.pass) { z.st = '진입 검토'; dirty = true; continue; }
          const autoAny = autoZ(cfg, z), autoOn = autoAny && howOf(z) === 'close';   // 12/17: 승인된 '마감' 방식 자리만 시장가 자동
          const why = autoOn ? '자동매매가 켜져 있어서 봇이 바로 주문을 넣어요. 손으로 따로 넣지 마세요.'
            : autoAny ? '🤖 지정가 방식 자리 — 1H 마감 시장가는 안 넣어요 (봇이 건 지정가로만 들어감).'
            : cfg.auto === 'on' && apOf(z) === 'wait' ? `⏸ [대기] 자리라 자동 주문 안 해요 — 맞으면 /승인 ${z.id}. 지정가가 이미 체결됐으면 이 알림은 무시하세요.` : '지정가가 이미 체결됐으면 이 알림은 무시하세요.';
          if (isWaitZ(z)) { await waitAlert(env, z, sh, `${zTag(z)} ${z.sd} 자리 #${z.id} 진입 검토 (1H 마감 확인)`, `1H 종가 ${fmt(b.c)} · 꼬리는 자리에 닿고 몸통은 자리 안 · 날봉 ${mk.core.name}`, '강사', '1H 마감', 5); z.st = '진입 검토'; dirty = true; continue; }
          await push(env, `${zTag(z)} ${z.sd} 자리 #${z.id} 진입 검토 (1H 마감 확인)${autoOn ? ' — 🤖 자동 주문' : ''}`, `${zLine(z)}\n꼬리는 자리에 닿고 몸통은 자리 안에서 마감 (종가 ${fmt(b.c)})\n날봉 ${mk.core.name}\n${why}\n\n${sh.text}\n\n${autoAny ? '' : '체크: 근거 한 문장 · 뇌동 아님 · 손절 주문 먼저\n\n'}${draft(z, mk, sh, '1H 마감 확인')}`, 5, autoAny ? null : await planButtons(env, z, sh, z.own ? '내' : '강사', '1H 마감'));
          z.st = '진입 검토'; dirty = true;
          if (autoOn) { await putJ(env, 'zones', Z); await autoEnter(env, cfg, z, sh, mk); }
        } else if (await testSig(z)) dirty = true;
      }
    }
   } catch (e) { st.err = `${new Date((now + 9 * 3600) * 1000).toISOString().slice(5, 16).replace('T', ' ')} ${String(e.message || e).slice(0, 200)}`; if (st.lastBar === closedBar && /시세|429/.test(st.err)) await say(env, `⚠ 이번 시간 1H 확인을 못 했어요 (10분 동안 시세를 못 받음). ${st.err}`); }
    st.done = now; await putJ(env, 'st', st);
  }
  if (dirty) await putJ(env, 'zones', Z.filter(z => z.st !== 'done'));
}

const fmt = (v, p = 1) => isFinite(v) ? Number(v).toLocaleString('en-US', { minimumFractionDigits: p, maximumFractionDigits: p }) : '–';
export { parseZones, levelsIn, coreState, structStop, sheet, parseAiJson, cleanAi, autoEnter, autoWatch, autoCmd, gSign, autoLimit, limitCancel, apOf, isRecap, srcLineOf, GCACHE };
