// 고친 봇(구조 손절 + 손익비 진입)을 과거 글에 그대로 돌림. 자리: LABELS(수작업 정답지) 또는 정규식
import { parseZones, coreState, structStop, sheet } from './worker.mjs';
import fs from 'fs';
const FM = 0.0002, FT = 0.0005;
const H = JSON.parse(fs.readFileSync(process.env.DATA || '/tmp/bt/bt_data/BTC_USDT.json')).iv['1h'].map(x => ({ t: x[0], o: x[1], h: x[2], l: x[3], c: x[4] }));
const LAB = process.env.LABELS ? JSON.parse(fs.readFileSync(process.env.LABELS)) : null;
const posts = JSON.parse(fs.readFileSync(process.env.POSTS)).map((p, idx) => ({ idx, ana: p.ana, T: p.T || Date.parse(p.date + '+09:00') / 1000, text: p.text }))
  .filter(p => p.ana).sort((a, b) => a.T - b.T).filter(p => p.T > H[40 * 24].t);
const day = t => Math.floor(t / 86400) * 86400;
const D = [], H4 = []; // 미리 만든 날봉·4H (마감 시각 기준으로 잘라 씀)
for (const b of H) {
  const d0 = day(b.t); let x = D[D.length - 1];
  if (!x || x.t !== d0) D.push({ t: d0, o: b.o, h: b.h, l: b.l, c: b.c }); else { x.h = Math.max(x.h, b.h); x.l = Math.min(x.l, b.l); x.c = b.c; }
  const f0 = Math.floor(b.t / 14400) * 14400; x = H4[H4.length - 1];
  if (!x || x.t !== f0) H4.push({ t: f0, o: b.o, h: b.h, l: b.l, c: b.c }); else { x.h = Math.max(x.h, b.h); x.l = Math.min(x.l, b.l); x.c = b.c; }
}
const boxSide = (b, L) => { const p = (L - b.bot) / (b.top - b.bot); return p >= .7 ? ['숏'] : p <= .3 ? ['롱'] : []; };
const cache = new Map();
function mkAt(i) {
  if (cache.has(i)) return cache.get(i);
  const now = H[i].t + 3600, last = H[i].c, ph = { t: now, o: last, h: last, l: last, c: last };
  const Hs = H.slice(Math.max(0, i - 400), i + 1).concat([ph]);
  const Dc = D.filter(x => x.t + 86400 <= now).slice(-1000).concat([ph]);        // 마감된 날 + 자리표시
  const H4c = H4.filter(x => x.t + 14400 <= now).slice(-200).concat([ph]);       // 마감된 4H + 자리표시
  const core = coreState(Dc);
  const allow = core.st === 'T' ? [core.d > 0 ? '롱' : '숏'] : core.st === 'R' ? boxSide(core.box, last) : [];
  const mk = { c: process.env.C || 'BTC_USDT', H: Hs, H4: H4c, D: Dc, last, core, allow, rest: core.st !== 'T' && !(core.st === 'R' && allow.length), qm: +(process.env.QM || 0.0001), levMax: 125, prec: 1, mmr: 0.004 };
  cache.set(i, mk); return mk;
}
let _s = +(process.env.SHIFT || 1); const rnd = () => (_s = (_s * 16807) % 2147483647) / 2147483647;
const CFG = { seed: 3685, risk: 1, ctr: process.env.CTR || 'half', near: 1.5, life: 72 };
function run({ entry, closeExit }) {
  let Z = [], id = 0, pi = 0; const trades = [], orders = [], pos = []; let pass = 0;
  const i0 = H.findIndex(b => b.t >= posts[0].T - 3600);
  for (let i = i0; i < H.length; i++) {
    const b = H[i], d = x => x.sd === '롱' ? 1 : -1;
    for (const p of pos.filter(p => !p.done)) {
      if (p.eI >= i) continue;
      const s = d(p);
      const close = (X, fx, w, why) => { p.R += w * ((X - p.E) * s - p.fe * p.E - fx * X) / p.lossU; p.left -= w; if (p.left <= 1e-9) { p.done = true; p.xT = b.t + 3600; p.why = why; trades.push(p); } };
      if (s > 0 ? b.l <= p.SL : b.h >= p.SL) { close(p.SL, FT, p.left, p.tp1 ? '본절' : '하드 손절'); continue; }
      if (!p.tp1 && (s > 0 ? b.h >= p.T1 : b.l <= p.T1)) {
        close(p.T1, FM, 0.5, '1차'); p.tp1 = true; p.SL = p.E;
        if (s > 0 ? b.l <= p.E : b.h >= p.E) close(p.E, FT, p.left, '본절(같은 봉)');
        continue;
      }
      if (p.tp1 && (s > 0 ? b.h >= p.T2 : b.l <= p.T2)) { close(p.T2, FM, p.left, '완익'); continue; }
      if (closeExit && !p.tp1 && (s > 0 ? b.c < p.CL : b.c > p.CL)) close(b.c, FT, p.left, '판단 손절(1H 마감)');
    }
    for (const o of orders.filter(o => !o.done)) {
      if (o.pI >= i) continue;
      const s = d(o);
      if (o.z.st === 'done' || o.z.exp <= b.t) { o.done = true; continue; }
      if (s > 0 ? b.l <= o.E : b.h >= o.E) {
        o.done = true; const p = { ...o, eI: i, R: 0, left: 1, tp1: false, done: false };
        if (s > 0 ? b.l <= p.SL : b.h >= p.SL) { p.R = -((p.E - p.SL) * s + p.fe * p.E + FT * p.SL) / p.lossU; p.done = true; p.xT = b.t + 3600; p.why = '체결 봉 하드 손절'; trades.push(p); }
        else if (closeExit && (s > 0 ? b.c < p.CL : b.c > p.CL)) { p.R = ((b.c - p.E) * s - p.fe * p.E - FT * b.c) / p.lossU; p.done = true; p.xT = b.t + 3600; p.why = '체결 봉 판단 손절'; trades.push(p); }
        else pos.push(p);
      }
    }
    for (const z of Z) {
      if (z.st === 'done' || z.exp <= b.t + 3600 || z.t > b.t) continue;
      const s = d(z), touched = s > 0 ? b.l <= z.hi : b.h >= z.lo;
      const edge = s > 0 ? z.hi : z.lo, dist = Math.abs(b.c - edge) / b.c * 100;
      const live = Z.filter(x => x.st !== 'done' && x.exp > b.t + 3600);
      if (entry === 'limit' && !z.near && (dist <= CFG.near || touched)) {
        z.near = true; const m = mkAt(i);
        if (CFG.ctr === 'block' && !m.allow.includes(z.sd)) continue;
        const sh = sheet(z, m, CFG, live, 'limit');
        if (sh.pass) { pass++; } else { z.cl = sh.CL; orders.push({ z, sd: z.sd, pI: i, E: sh.E, SL: sh.SL, CL: sh.CL, T1: sh.tp1, T2: sh.tp2, fe: FM, lossU: sh.lossU / sh.E * sh.E, mult: sh.mult, ctr: sh.ctr, stopPct: Math.abs(sh.E - sh.SL) / sh.E * 100, done: false }); }
      }
      if (!touched) continue;
      const m = mkAt(i), ss = structStop(m, z), clv = z.cl || (ss ? ss.cl : (s > 0 ? z.lo : z.hi));
      if (s > 0 ? b.c < clv : b.c > clv) { if (!process.env.NOKILL) z.st = 'done'; else z.broke = 1; continue; }
      const rng = b.h - b.l || 1, inZone = s > 0 ? b.c >= z.lo : b.c <= z.hi;
      const okShape = inZone && (s > 0 ? (b.c - b.l) >= .5 * rng : (b.h - b.c) >= .5 * rng);
      if (entry === 'confirm' && okShape && z.st === 'new') {
        z.st = '진입 검토';
        if (CFG.ctr === 'block' && !m.allow.includes(z.sd)) continue;
        const sh = sheet(z, m, CFG, live, 'market', b.c);
        if (sh.pass) { pass++; continue; }
        pos.push({ z, sd: z.sd, eI: i, E: sh.E, SL: sh.SL, CL: sh.CL, T1: sh.tp1, T2: sh.tp2, fe: FT, lossU: sh.lossU, mult: sh.mult, ctr: sh.ctr, stopPct: Math.abs(sh.E - sh.SL) / sh.E * 100, R: 0, left: 1, tp1: false, done: false });
      }
    }
    while (pi < posts.length && posts[pi].T < b.t + 3600) {
      const P = posts[pi++]; let found = LAB ? (LAB[P.idx] || []) : parseZones(P.text, b.c);
      if (process.env.SHIFT) found = found.map(f => { const r = rnd(), g = (r < .5 ? -1 : 1) * (0.008 + 0.012 * rnd()); return { ...f, lo: f.lo * (1 + g), hi: f.hi * (1 + g), inv: f.inv ? f.inv * (1 + g) : f.inv }; });
      for (const f of found) {
        const dup = Z.find(z => z.sd === f.sd && z.st !== 'done' && z.exp > b.t + 3600 && z.lo <= f.hi * 1.001 && z.hi >= f.lo * 0.999);
        if (dup) { dup.exp = P.T + CFG.life * 3600; continue; }
        Z.push({ id: ++id, sd: f.sd, lo: f.lo, hi: f.hi, inv: f.inv, t: b.t + 3600, exp: P.T + CFG.life * 3600, st: 'new', near: false });
      }
    }
  }
  { const lastB = H[H.length - 1];
    for (const p of pos.filter(p => !p.done)) { const s = p.sd === '롱' ? 1 : -1;
      p.R += p.left * ((lastB.c - p.E) * s - p.fe * p.E - FT * lastB.c) / p.lossU; p.left = 0; p.done = true; p.xT = lastB.t + 3600; p.why = '미청산(MTM)'; trades.push(p); } }
  return { trades, zones: id, pass };
}
function stats(T) {
  if (!T.length) return { n: 0 };
  T.sort((a, b) => a.xT - b.xT); let eq = 0, pk = 0, dd = 0, acct = 0;
  for (const t of T) { eq += t.R; pk = Math.max(pk, eq); dd = Math.min(dd, eq - pk); acct += t.R * t.mult; }
  const w = T.filter(t => t.R > 0), l = T.filter(t => t.R <= 0), by = k => { const o = {}; for (const t of T) { const g = k(t); o[g] = +((o[g] || 0) + t.R).toFixed(1); } return o; };
  return { n: T.length, win: Math.round(w.length / T.length * 100), sum: +eq.toFixed(1), avg: +(eq / T.length).toFixed(2), acct: +acct.toFixed(1), worst: +Math.min(...T.map(t => t.R)).toFixed(2),
    pf: l.length ? +(w.reduce((a, t) => a + t.R, 0) / -l.reduce((a, t) => a + t.R, 0)).toFixed(2) : null, dd: +dd.toFixed(1), stop: +(T.reduce((a, t) => a + t.stopPct, 0) / T.length).toFixed(2),
    side: by(t => t.sd), ctr: by(t => t.ctr ? '반대' : '방향'), why: by(t => t.why) };
}
for (const entry of (process.env.ENTRIES || 'limit,confirm').split(',')) for (const closeExit of [true, false]) {
  const r = run({ entry, closeExit }), s = stats(r.trades); if (process.env.DUMP) fs.writeFileSync(`${process.env.OUT || '.'}/tr_${entry}_${closeExit}_${process.env.DUMP}.json`, JSON.stringify(r.trades.map(t => ({ R: t.R, mult: t.mult, sp: t.stopPct, E: t.E, SL: t.SL, zid: t.z && t.z.id, zlo: t.z && t.z.lo, zhi: t.z && t.z.hi, zt: t.z && t.z.t, sd: t.sd, xT: t.xT, eI: t.eI, why: t.why }))));
  console.log(`${entry === 'limit' ? '지정가' : '1H 확인'} · ${closeExit ? '판단손절 지킴' : '하드만'} | 자리 ${r.zones} 패스 ${r.pass} | ${s.n}건 승률 ${s.win}% 합 ${s.sum}R 평균 ${s.avg}R (½R 반영 ${s.acct}R) PF ${s.pf} 낙폭 ${s.dd} 최악 ${s.worst} 하드손절폭 ${s.stop}% | ${JSON.stringify(s.side)} ${JSON.stringify(s.ctr)} ${JSON.stringify(s.why)}`);
}
