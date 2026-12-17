// Cleanroom demo: every frame is a pure function of time t (seconds). render(t) draws it.
'use strict';
const T = window.TL;
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const lerp = (a, b, t) => a + (b - a) * t;
const eio = t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
const eout = t => 1 - Math.pow(1 - t, 3);
const expo = t => t >= 1 ? 1 : 1 - Math.pow(2, -10 * t);
const back = t => { const c1 = 1.5, c3 = c1 + 1; return 1 + c3 * Math.pow(t - 1, 3) + c1 * Math.pow(t - 1, 2); };
const lin = t => t;
const P = (t, a, b, e = eio) => e(clamp((t - a) / Math.max(1e-6, b - a)));
const win = (t, a, b, fi = .35, fo = .35) => P(t, a, a + fi, eout) * (1 - P(t, b - fo, b, eio));
const $ = s => document.querySelector(s);
function el(tag, cls, parent, html, css) {
  const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html;
  if (css) e.style.cssText = css; (parent || document.body).appendChild(e); return e;
}
const st = (e, o) => { for (const k in o) e.style[k] = o[k]; };
function show(e, a, tf = '') { e.style.opacity = a.toFixed(4); e.style.visibility = a <= 0.001 ? 'hidden' : 'visible'; if (tf !== null) e.style.transform = tf; }
function rng(seed) { let s = seed >>> 0; return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }; }

// ---- timeline anchors --------------------------------------------------------
const LN = {}; T.lines.forEach(l => { l.end = l.start + l.dur; LN[l.id] = l; });
const SC = {}; T.scenes.forEach(s => SC[s.name] = s);
function W(id, phrase, off = 0) {           // when the narrator reaches `phrase` in line `id`
  const l = LN[id], i = l.text.indexOf(phrase);
  if (i < 0) throw new Error(`phrase "${phrase}" not in ${id}`);
  return l.start + l.dur * (i / l.text.length) + off;
}
const CUES = [];
const cue = (t, type, o = {}) => CUES.push(Object.assign({ t: +t.toFixed(3), type }, o));

// ---- brand ---------------------------------------------------------------------
const LOGO = (size, id = 'g') => `<svg width="${size}" height="${size}" viewBox="0 0 120 120" style="overflow:visible">
 <defs><filter id="${id}f" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="3.2" result="b"/>
 <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>
 <rect class="lg-box" x="6" y="6" width="108" height="108" rx="28" fill="none" stroke="#e8eef7" stroke-width="4.5"/>
 <rect class="lg-wall" x="57" y="16" width="6" height="88" rx="3" fill="#5bf0c8" filter="url(#${id}f)"/>
 <circle class="lg-b" cx="33" cy="60" r="10" fill="#6ea8ff"/>
 <circle class="lg-e" cx="87" cy="60" r="9" fill="none" stroke="#ffb547" stroke-width="4.5"/></svg>`;
const SEAT = { Foreman: '#c3a6ff', Builder: '#6ea8ff', Examiner: '#ffb547', human: '#e8eef7' };
const ICON = {
  foreman: c => `<svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="5" r="2.5"/><circle cx="5" cy="18" r="2.5"/><circle cx="19" cy="18" r="2.5"/><path d="M12 7.5v4M12 11.5 6.5 16M12 11.5l5.5 4.5"/></svg>`,
  builder: c => `<svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="m8 7-5 5 5 5M16 7l5 5-5 5M13.5 4l-3 16"/></svg>`,
  examiner: c => `<svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5.5 5.5M8 10.5l2 2 3.5-4"/></svg>`,
  human: c => `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/></svg>`,
  lock: c => `<svg width="100%" height="100%" viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><rect x="4.5" y="10.5" width="15" height="10" rx="2.5"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/><circle cx="12" cy="15.5" r="1.4"/></svg>`,
  eyeoff: c => `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="1.8" stroke-linecap="round"><path d="M3 3l18 18M10.6 6.1A9.8 9.8 0 0 1 12 6c5 0 9 6 9 6a17 17 0 0 1-2.6 3.2M6.6 6.6A17 17 0 0 0 3 12s4 6 9 6a9 9 0 0 0 4.4-1.1"/></svg>`,
  box: c => `<svg width="60" height="60" viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="1.3" stroke-linejoin="round"><path d="M12 2.8 20.5 7.5v9L12 21.2 3.5 16.5v-9z"/><path d="M3.5 7.5 12 12.2l8.5-4.7M12 12.2v9"/></svg>`,
  nonet: c => `<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 3 2.5 15 0 18M12 3c-2.5 3-2.5 15 0 18"/><path d="M4 4l16 16" stroke="#ff4d5e" stroke-width="2.2"/></svg>`,
  folder: c => `<svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="1.5" stroke-linejoin="round"><path d="M3 6.5A1.5 1.5 0 0 1 4.5 5h4.2l2 2.2h8.8A1.5 1.5 0 0 1 21 8.7v9.8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5z"/></svg>`,
  doc: c => `<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="1.6" stroke-linejoin="round"><path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/></svg>`,
};

// ---- global layers ----------------------------------------------------------------
const bg = $('#bg').getContext('2d');
const PART = (() => { const r = rng(7), a = []; for (let i = 0; i < 110; i++) a.push({ x: r() * 1920, y: r() * 1080, s: .4 + r() * 1.6, v: 4 + r() * 14, ph: r() * 6.28, h: r() < .7 ? 0 : 1 }); return a; })();
const G = { tint: 0, red: 0, bright: 0, gridA: 1 };
function drawBg(t) {
  bg.globalCompositeOperation = 'source-over';
  bg.fillStyle = '#04060c'; bg.fillRect(0, 0, 1920, 1080);
  const glow = (x, y, r, col, a) => { const g = bg.createRadialGradient(x, y, 0, x, y, r); g.addColorStop(0, col.replace('A', a)); g.addColorStop(1, col.replace('A', 0)); bg.fillStyle = g; bg.fillRect(0, 0, 1920, 1080); };
  glow(560 + Math.sin(t * .11) * 180, 300 + Math.cos(t * .09) * 90, 900, 'rgba(91,240,200,A)', .055 + G.tint * .05);
  glow(1450 + Math.cos(t * .07) * 200, 760 + Math.sin(t * .1) * 110, 950, 'rgba(110,168,255,A)', .06);
  if (G.red > 0) glow(960, 540, 1100, 'rgba(255,77,94,A)', .16 * G.red);
  if (G.bright > 0) glow(960, 480, 1400, 'rgba(232,238,247,A)', .12 * G.bright);
  // dot grid with slow drift
  const sp = 48, ox = (t * 6) % sp, oy = (t * 3) % sp;
  bg.fillStyle = `rgba(150,170,210,${.07 * G.gridA})`;
  for (let x = -sp + ox; x < 1920 + sp; x += sp) for (let y = -sp + oy; y < 1080 + sp; y += sp) bg.fillRect(x, y, 1.6, 1.6);
  // particles
  for (const p of PART) {
    const y = ((p.y - t * p.v) % 1120 + 1120) % 1120 - 20, a = (.25 + .35 * Math.sin(t * .8 + p.ph)) * .5;
    bg.fillStyle = p.h ? `rgba(91,240,200,${a})` : `rgba(200,215,240,${a * .8})`;
    bg.beginPath(); bg.arc(p.x + Math.sin(t * .3 + p.ph) * 12, y, p.s, 0, 6.283); bg.fill();
  }
}
const grainCtx = $('#grain').getContext('2d');
const GRAIN = (() => { const r = rng(99), a = []; for (let k = 0; k < 8; k++) { const im = grainCtx.createImageData(640, 360); for (let i = 0; i < im.data.length; i += 4) { const v = r() * 255; im.data[i] = im.data[i + 1] = im.data[i + 2] = v; im.data[i + 3] = 255; } a.push(im); } return a; })();

// ---- HUD and captions ----------------------------------------------------------------
$('#mark').innerHTML = LOGO(30, 'hm') + '<span>CLEANROOM</span>';
const CHAP = { problem: ['01', 'THE PROBLEM'], band: ['02', 'THE BAND'], wall: ['03', 'THE WALL'], ticket: ['04', 'TICKETS & THE WARDEN'],
  sealed: ['05', 'THE SEALED SET'], room: ['06', 'THE ROOM'], audit: ['07', 'THE AUDIT'], proof: ['08', 'CLEAN BUILDS'] };
const CAPS = [];
T.lines.forEach(l => {
  const parts = l.text.split(/(?<=[.!?])\s+/), out = [];
  parts.forEach(s => { if (s.length <= 72) { out.push(s); return; } let cur = ''; s.split(/(?<=,)\s+/).forEach(w => { if ((cur + ' ' + w).trim().length > 72 && cur) { out.push(cur.trim()); cur = w; } else cur = (cur + ' ' + w).trim(); }); if (cur) out.push(cur); });
  let off = 0; out.forEach((c, i) => { const s = l.start + l.dur * (l.text.indexOf(c, off) / l.text.length); off = l.text.indexOf(c, off) + c.length; CAPS.push({ s, text: c, line: l, last: i === out.length - 1 }); });
});
CAPS.forEach((c, i) => { const n = CAPS[i + 1]; c.e = c.last ? c.line.end + .25 : n.s; });
const capEl = $('#cap div');
function drawCaps(t) {
  const c = CAPS.find(c => t >= c.s - .04 && t < c.e);
  if (!c || c.line.id === 'L22' || c.line.id === 'L23') { capEl.parentElement.style.opacity = 0; return; }
  if (capEl.textContent !== c.text) capEl.textContent = c.text;
  capEl.parentElement.style.opacity = (P(t, c.s - .04, c.s + .12, lin) * (1 - P(t, c.e - .12, c.e, lin))).toFixed(3);
}

// ---- scenes ---------------------------------------------------------------------------
const scenesRoot = $('#scenes');
const SCENES = [];
function scene(name, build, draw) { const root = el('div', 'scene', scenesRoot); const s = { name, root, d: build(root), draw }; SCENES.push(s); return s; }

// typewriter helper: returns visible text for chars-per-second
const typed = (full, t, t0, cps = 38) => full.slice(0, Math.floor(clamp((t - t0) * cps, 0, full.length)));
const caret = (t, on = true) => on && Math.floor(t * 2.2) % 2 === 0 ? '<span class="caret"></span>' : '<span class="caret" style="opacity:0"></span>';
const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');

// 1. OPEN -------------------------------------------------------------------------------
scene('open', r => {
  const d = {};
  d.line = el('div', 'a', r, '', 'left:958px;top:0;width:4px;height:1080px;transform-origin:50% 0;background:linear-gradient(180deg,rgba(91,240,200,0),#5bf0c8 30%,#5bf0c8 70%,rgba(91,240,200,0));box-shadow:0 0 24px #5bf0c8,0 0 60px rgba(91,240,200,.5)');
  const w1 = 'Our builder never saw a single test.'.split(' ');
  d.l1 = el('div', 'a g', r, w1.map(w => `<span style="display:inline-block;margin:0 .14em">${w}</span>`).join(''), 'left:0;right:0;top:400px;text-align:center;font-weight:600;font-size:82px;letter-spacing:-.02em;text-shadow:0 8px 50px rgba(0,0,0,.9)');
  d.l2 = el('div', 'a g', r, 'Not one. <span style="color:#5bf0c8">And we can prove it.</span>', 'left:0;right:0;top:530px;text-align:center;font-weight:500;font-size:54px;color:#c9d4e6;text-shadow:0 8px 50px rgba(0,0,0,.9)');
  d.logo = el('div', 'a', r, LOGO(176, 'ol'), 'left:872px;top:268px;width:176px;height:176px');
  d.word = el('div', 'a g', r, 'CLEANROOM'.split('').map(c => `<span style="display:inline-block">${c}</span>`).join(''), 'left:0;right:0;top:500px;text-align:center;font-weight:600;font-size:118px;letter-spacing:.24em;padding-left:.24em');
  d.tag = el('div', 'a', r, 'A DARK FACTORY &nbsp;·&nbsp; BY MIRROR LABS', 'left:0;right:0;top:680px;text-align:center;font:600 24px/1 I;letter-spacing:.42em;color:#9aa7bf');
  d.R = LN.L02.end + .5;
  cue(.25, 'riser_soft', { dur: 1.3 }); cue(1.45, 'tick', { gain: .5 });
  cue(d.R - 1.4, 'riser', { dur: 1.4 }); cue(d.R, 'impact_big'); cue(d.R + .05, 'shimmer');
  cue(LN.L02.start + .05, 'swell_soft');
  return d;
}, (t, d) => {
  const R = d.R;
  const lineIn = P(t, .25, 1.5, expo), lineDim = 1 - .9 * P(t, LN.L01.start - .3, LN.L01.start + .3), lineOut = P(t, R - .5, R);
  show(d.line, (1 - lineOut) * lineDim, `scaleY(${lineIn})`);
  const w = d.l1.children, l1 = LN.L01;
  for (let i = 0; i < w.length; i++) { const tw = l1.start + l1.dur * (i / w.length) * .92 - .05, a = P(t, tw, tw + .28, eout); show(w[i], a, `translateY(${(1 - a) * 26}px)`); w[i].style.filter = `blur(${(1 - a) * 8}px)`; }
  const up = P(t, LN.L02.start - .2, LN.L02.start + .4), out = P(t, R - .45, R - .05);
  show(d.l1, 1 - out, `translateY(${-50 * up}px) scale(${1 - .06 * up})`); d.l1.style.opacity = ((1 - out) * (1 - .45 * up)).toFixed(3);
  const a2 = P(t, LN.L02.start - .05, LN.L02.start + .45, eout);
  show(d.l2, a2 * (1 - out), `translateY(${(1 - a2) * 24 - 50 * up}px)`);
  // reveal
  const lr = P(t, R, R + .9, back), lo = P(t, 11.2, 12, eio);
  show(d.logo, P(t, R, R + .25) * (1 - lo), `translateY(${-30 * lo}px) scale(${.55 + .45 * lr})`);
  d.logo.querySelector('.lg-wall').style.transform = `scaleY(${P(t, R + .15, R + .8, back)})`; d.logo.querySelector('.lg-wall').style.transformOrigin = '60px 60px';
  const ch = d.word.children;
  for (let i = 0; i < ch.length; i++) { const a = P(t, R + .2 + i * .055, R + .75 + i * .055, eout); show(ch[i], a, `translateY(${(1 - a) * 40}px)`); ch[i].style.filter = `blur(${(1 - a) * 10}px)`; }
  d.word.style.opacity = (1 - lo).toFixed(3); d.word.style.letterSpacing = `${.24 + .06 * (1 - P(t, R + .2, R + 2.5, eout))}em`;
  show(d.tag, P(t, R + 1.0, R + 1.8, eout) * (1 - lo), `translateY(${(1 - P(t, R + 1, R + 1.8, eout)) * 14}px)`);
  $('#flash').style.opacity = (Math.max(0, 1 - Math.abs(t - R) / .45) * .75).toFixed(3);
});

// 2. PROBLEM -----------------------------------------------------------------------------
scene('problem', r => {
  const d = {};
  d.lp = el('div', 'a panel', r, '', 'left:130px;top:190px;width:800px;height:640px;padding:34px 40px');
  el('div', 'kicker', d.lp, '<span class="dot" style="background:#ff4d5e;margin-right:12px"></span>The builder can see the tests');
  d.code = el('div', 'a m', d.lp, '', 'left:40px;top:86px;right:40px;font:500 21px/1.62 M;color:#9fb0cc');
  d.codeLines = ['<span class="mut">tests/test_service.py</span>', '<span class="warn">def</span> test_create():', '    r = client.post(item)', '    <span class="warn">assert</span> r.status == <span class="ice">201</span>', '<span class="warn">def</span> test_rejects_empty():', '    <span class="warn">assert</span> client.post(empty).status == <span class="ice">400</span>'];
  d.code.innerHTML = d.codeLines.map(l => `<div>${l}</div>`).join('');
  d.learn = el('div', 'a', d.lp, '<span style="font:600 18px/1 I;letter-spacing:.22em;color:#ff8b96">LEARNS THE TESTS ↓</span>', 'left:40px;top:362px');
  d.checks = el('div', 'a', d.lp, '', 'left:40px;top:410px;display:flex;gap:10px');
  for (let i = 0; i < 12; i++) el('div', '', d.checks, '', 'width:44px;height:44px;border-radius:11px;border:1.5px solid #243049;background:#0b1323');
  d.pass = el('div', 'a g', d.lp, '12 / 12 checks pass', 'left:40px;top:480px;font-weight:600;font-size:44px;color:#5bf0c8');
  d.prod = el('div', 'a', d.lp, `<div style="display:flex;align-items:center;gap:12px;font:600 18px/1 I;letter-spacing:.2em;color:#ff4d5e"><span class="dot" style="background:#ff4d5e"></span>THE PRODUCT, IN USE</div>
    <div class="g" style="font-weight:600;font-size:40px;margin-top:14px;color:#ffd0d5">Fails where nobody checked</div>`, 'left:40px;top:470px;right:40px;padding:22px 26px;border-radius:16px;border:1.5px solid rgba(255,77,94,.55);background:rgba(255,77,94,.09)');
  d.rp = el('div', 'a panel', r, '', 'left:990px;top:190px;width:800px;height:640px;padding:34px 40px');
  el('div', 'kicker', d.rp, '<span class="dot" style="background:#5bf0c8;margin-right:12px"></span>Hidden tests');
  d.blurfile = el('div', 'a m', d.rp, d.codeLines.slice(1).map(l => `<div>${l}</div>`).join(''), 'left:60px;top:120px;right:60px;font:500 21px/1.62 M;color:#9fb0cc;filter:blur(7px);opacity:.55');
  d.lock = el('div', 'a', d.rp, ICON.lock('#5bf0c8'), 'left:300px;top:110px;width:200px;height:200px;filter:drop-shadow(0 0 30px rgba(91,240,200,.45))');
  d.hid = el('div', 'a g', d.rp, 'Only if they stay hidden.', 'left:40px;right:40px;top:350px;text-align:center;font-weight:600;font-size:40px');
  d.leak = el('div', 'a m', d.rp, '“…same retry key, expect identical receipts”', 'left:70px;top:440px;padding:14px 22px;border-radius:12px;background:rgba(255,77,94,.14);border:1.5px solid #ff4d5e;color:#ffb1b9;font:500 22px/1.2 M;white-space:nowrap');
  d.leakLbl = el('div', 'a', d.rp, '<span style="font:700 18px/1 I;letter-spacing:.22em;color:#ff4d5e">ONE LEAKED SENTENCE</span><div class="g" style="font-size:34px;font-weight:600;margin-top:10px">= teaching to the test</div>', 'left:40px;right:40px;top:520px;text-align:center');
  const l3 = 'L03', l4 = 'L04';
  d.tLearn = W(l3, 'it learns'); d.tPass = W(l3, 'The checks pass'); d.tFail = W(l3, "The product doesn't");
  d.tHid = W(l4, 'only if'); d.tLeak = W(l4, 'One leaked');
  cue(SC.problem.start, 'whoosh'); cue(LN.L03.start + .1, 'ui_in');
  cue(d.tLearn, 'swoosh_small');
  for (let i = 0; i < 12; i++) cue(d.tPass - .35 + i * .07, 'tick', { gain: .35 });
  cue(d.tPass + .5, 'chime_small'); cue(d.tFail, 'glitch'); cue(d.tFail + .02, 'error');
  cue(LN.L04.start, 'ui_in'); cue(d.tHid, 'lock'); cue(d.tLeak, 'glitch_small'); cue(d.tLeak + .1, 'swoosh_small');
  return d;
}, (t, d) => {
  const s = SC.problem;
  show(d.lp, P(t, s.start + .2, s.start + .9, eout), `translateY(${(1 - P(t, s.start + .2, s.start + .9, eout)) * 40}px)`);
  const cl = d.code.children; for (let i = 0; i < cl.length; i++) show(cl[i], P(t, LN.L03.start + i * .18, LN.L03.start + .3 + i * .18), `translateX(${(1 - P(t, LN.L03.start + i * .18, LN.L03.start + .3 + i * .18)) * -20}px)`);
  show(d.learn, P(t, d.tLearn, d.tLearn + .4), `translateY(${(1 - P(t, d.tLearn, d.tLearn + .4)) * -10}px)`);
  show(d.checks, P(t, d.tLearn + .2, d.tLearn + .6));
  const ck = d.checks.children; for (let i = 0; i < 12; i++) { const on = t >= d.tPass - .35 + i * .07; ck[i].style.background = on ? 'rgba(91,240,200,.2)' : '#0b1323'; ck[i].style.borderColor = on ? '#5bf0c8' : '#243049'; ck[i].innerHTML = on ? '<svg width="41" height="41" viewBox="0 0 24 24"><path d="m6.5 12.5 3.6 3.4 7.4-8" fill="none" stroke="#5bf0c8" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>' : ''; }
  const pa = P(t, d.tPass + .4, d.tPass + .8, eout) * (1 - P(t, d.tFail - .25, d.tFail));
  show(d.pass, pa, `scale(${.9 + .1 * pa})`); d.pass.style.transformOrigin = '0 50%';
  const fa = P(t, d.tFail, d.tFail + .25, eout), gl = t > d.tFail && t < d.tFail + .5 ? Math.sin(t * 90) * 10 * (1 - (t - d.tFail) / .5) : 0;
  show(d.prod, fa, `translateX(${gl}px)`); d.prod.style.filter = gl ? `hue-rotate(${gl * 6}deg) saturate(1.6)` : 'none';
  show(d.rp, P(t, LN.L04.start - .3, LN.L04.start + .4, eout), `translateY(${(1 - P(t, LN.L04.start - .3, LN.L04.start + .4, eout)) * 40}px)`);
  const lg = P(t, d.tHid, d.tHid + .6); d.lock.style.filter = `drop-shadow(0 0 ${20 + 40 * lg}px rgba(91,240,200,${.3 + .5 * lg}))`; d.lock.style.transform = `scale(${1 + .06 * Math.sin(clamp((t - d.tHid) / .6) * Math.PI)})`;
  show(d.hid, P(t, d.tHid, d.tHid + .5, eout));
  const lk = P(t, d.tLeak, d.tLeak + 1.1, eout); show(d.leak, P(t, d.tLeak, d.tLeak + .2), `translate(${-lk * 120}px,${lk * 10}px) rotate(${-lk * 2}deg)`);
  d.leak.style.boxShadow = `0 0 ${30 * lk}px rgba(255,77,94,.55)`;
  show(d.leakLbl, P(t, d.tLeak + .6, d.tLeak + 1.1, eout));
  G.red = Math.max(G.red, .6 * Math.max(0, 1 - Math.abs(t - d.tFail - .2) / .7));
});

// 3. BAND ----------------------------------------------------------------------------------
function seatCard(parent, name, role, icon, x, y) {
  const c = SEAT[name];
  const e = el('div', 'a panel', parent, `<div style="display:flex;align-items:center;gap:20px"><div style="width:66px;height:66px;border-radius:18px;display:grid;place-items:center;background:${c}1f;border:1.5px solid ${c}66">${ICON[icon](c)}</div>
   <div><div class="g" style="font-weight:600;font-size:38px;letter-spacing:-.01em">${name}</div><div style="font:500 21px/1.3 I;color:#9aa7bf;margin-top:4px">${role}</div></div></div>`,
    `left:${x}px;top:${y}px;width:430px;padding:26px 30px`);
  e._c = c; return e;
}
scene('band', r => {
  const d = {};
  d.room = el('div', 'a', r, '<div style="position:absolute;left:28px;top:20px;display:flex;gap:9px"><i style="width:12px;height:12px;border-radius:50%;background:#26324a"></i><i style="width:12px;height:12px;border-radius:50%;background:#26324a"></i><i style="width:12px;height:12px;border-radius:50%;background:#26324a"></i></div><div class="kicker" style="position:absolute;left:0;right:0;top:20px;text-align:center;font-size:15px">BAND · ROOM</div>',
    'left:250px;top:190px;width:1420px;height:690px;border-radius:28px;border:1px solid #243049;background:rgba(8,13,24,.55)');
  d.links = el('div', 'a', r, `<svg width="1920" height="1080"><path id="lk1" d="M960 420 C 960 500, 600 480, 600 560" fill="none" stroke="#2c3a56" stroke-width="2.5" stroke-dasharray="600" /><path id="lk2" d="M960 420 C 960 500, 1320 480, 1320 560" fill="none" stroke="#2c3a56" stroke-width="2.5" stroke-dasharray="600"/></svg>`, 'left:0;top:0');
  d.fore = seatCard(r, 'Foreman', 'Coordinates the run', 'foreman', 745, 270);
  d.build = seatCard(r, 'Builder', 'Writes the product', 'builder', 385, 580);
  d.exam = seatCard(r, 'Examiner', 'Writes and runs the checks', 'examiner', 1105, 580);
  d.human = el('div', 'a chip', r, `${ICON.human('#e8eef7')}<span>1 human message</span><span style="color:#5bf0c8;font:600 16px/1 M;letter-spacing:.1em">DISPATCH</span>`, 'left:0;top:96px');
  d.hands = el('div', 'a chip', r, '<span class="dot" style="background:#5bf0c8"></span><span>0 human edits after this</span>', 'left:0;top:96px;border-color:rgba(91,240,200,.4)');
  d.drop = el('div', 'a', r, '', 'left:955px;top:160px;width:10px;height:10px;border-radius:50%;background:#e8eef7;box-shadow:0 0 18px #e8eef7');
  d.wall = el('div', 'a', r, '', 'left:955px;top:520px;width:10px;height:330px;border-radius:6px;transform-origin:50% 0;background:linear-gradient(180deg,#9dfbe0,#5bf0c8);box-shadow:0 0 26px #5bf0c8,0 0 80px rgba(91,240,200,.55)');
  d.wallLbl = el('div', 'a', r, 'THE WALL', 'left:900px;top:866px;width:120px;text-align:center;font:700 16px/1 I;letter-spacing:.3em;color:#5bf0c8');
  d.pkt = el('div', 'a m', r, 'probe ▪▪▪', 'left:0;top:660px;padding:9px 16px;border-radius:10px;background:rgba(255,181,71,.16);border:1.5px solid #ffb547;color:#ffd58f;font-size:18px');
  d.spark = el('div', 'a', r, '', 'left:930px;top:640px;width:70px;height:70px;border-radius:50%;background:radial-gradient(circle,rgba(255,255,255,.95),rgba(91,240,200,.6) 35%,transparent 70%)');
  d.x = el('div', 'a', r, '✕ blocked', 'left:1010px;top:720px;font:700 18px/1 I;letter-spacing:.12em;color:#ff4d5e');
  d.tHum = W('L05', 'one human'); d.tSeats = W('L05', 'Three AI');
  d.tF = W('L06', 'The Foreman'); d.tB = W('L06', 'The Builder'); d.tE = W('L06', 'The Examiner');
  d.tHands = W('L07', 'no person'); d.tWall = W('L07', 'nothing the Examiner', -.1); d.tPkt = W('L07', 'ever reaches', -.3);
  cue(SC.band.start, 'whoosh'); cue(d.tSeats, 'ui_in'); cue(d.tSeats + .25, 'pop'); cue(d.tSeats + .5, 'pop'); cue(d.tSeats + .75, 'pop');
  cue(d.tHum - .1, 'ui_in'); cue(d.tHum + .55, 'drop');
  cue(d.tF, 'tick'); cue(d.tB, 'tick'); cue(d.tE, 'tick'); cue(d.tHands, 'ui_out');
  cue(d.tWall - .45, 'riser', { dur: .45 }); cue(d.tWall, 'impact'); cue(d.tPkt + .55, 'zap');
  return d;
}, (t, d) => {
  const s = SC.band;
  show(d.room, P(t, s.start + .1, s.start + .8, eout), `scale(${.97 + .03 * P(t, s.start + .1, s.start + .8, eout)})`);
  const cards = [[d.fore, 0], [d.build, 1], [d.exam, 2]];
  for (const [c, i] of cards) { const a = P(t, d.tSeats + i * .25, d.tSeats + .45 + i * .25, eout); show(c, a, `translateY(${(1 - a) * 30}px) scale(${.96 + .04 * a})`); }
  const hl = [[d.fore, d.tF, d.tB], [d.build, d.tB, d.tE], [d.exam, d.tE, LN.L06.end + .3]];
  for (const [c, a, b] of hl) { const h = win(t, a - .05, b, .25, .3); c.style.borderColor = h > .01 ? c._c : '#243049'; c.style.boxShadow = `0 30px 80px rgba(0,0,0,.45),0 0 ${50 * h}px ${c._c}55`; }
  for (const id of ['lk1', 'lk2']) { const p = d.links.querySelector('#' + id); p.style.strokeDashoffset = 600 * (1 - P(t, d.tSeats + .5, d.tSeats + 1.4)); p.style.stroke = t > d.tHum + .6 ? '#3b5a7a' : '#2c3a56'; }
  const hx = 960 - 175, ha = P(t, d.tHum - .1, d.tHum + .35, eout), hout = P(t, d.tHands - .1, d.tHands + .3);
  show(d.human, ha * (1 - hout), `translate(${hx}px,${(1 - ha) * -20}px)`);
  show(d.hands, hout, `translate(${960 - 190}px,${(1 - hout) * 16}px)`);
  const dp = P(t, d.tHum + .2, d.tHum + .6, eio); show(d.drop, win(t, d.tHum + .2, d.tHum + .75, .05, .15), `translateY(${dp * 110}px)`);
  const wl = P(t, d.tWall - .05, d.tWall + .3, back); show(d.wall, P(t, d.tWall - .1, d.tWall), `scaleY(${wl})`);
  show(d.wallLbl, P(t, d.tWall + .3, d.tWall + .7));
  const pk = P(t, d.tPkt, d.tPkt + .55, eio), bounce = P(t, d.tPkt + .55, d.tPkt + 1.2, eout);
  show(d.pkt, win(t, d.tPkt, d.tPkt + 1.4, .15, .3), `translateX(${1150 - pk * 160 + bounce * 60}px) rotate(${bounce * 8}deg)`);
  const sp = P(t, d.tPkt + .5, d.tPkt + .85, eout); show(d.spark, win(t, d.tPkt + .5, d.tPkt + .9, .05, .3), `scale(${.4 + sp * 1.3})`);
  show(d.x, win(t, d.tPkt + .6, s.end, .2, .4));
  $('#flash').style.opacity = Math.max(+$('#flash').style.opacity || 0, Math.max(0, 1 - Math.abs(t - d.tWall - .1) / .3) * .35).toFixed(3);
});

// 4. WALL --------------------------------------------------------------------------------------
scene('wall', r => {
  const d = {};
  d.h = el('div', 'a g', r, 'Five layers.', 'left:300px;top:150px;font-weight:600;font-size:76px;letter-spacing:-.02em');
  d.sub = el('div', 'a', r, 'No single control is trusted on its own.', 'left:300px;top:250px;font:500 30px/1 I;color:#9aa7bf');
  const rows = [['Workspaces & tool rules', 'Every path across the wall is denied', 'Separate'], ['The warden', 'Checks every ticket before the Builder sees it', 'A warden'],
    ['The sealed set', 'Probes held back and hash-committed', 'A sealed'], ['Served by address', 'The Examiner gets a URL, never source', 'A product'], ['The barrier audit', 'Replays every message and tool call', 'And an audit']];
  d.rows = rows.map(([a, b, ph], i) => { const e = el('div', 'a panel', r, `<div class="m" style="font-size:26px;font-weight:700;color:#5bf0c8;width:70px">0${i + 1}</div><div class="g" style="font-weight:600;font-size:36px;width:520px">${a}</div><div style="font:500 24px/1.3 I;color:#9aa7bf">${b}</div>`,
    `left:300px;top:${330 + i * 112}px;width:1320px;height:94px;display:flex;align-items:center;padding:0 36px;border-radius:18px`); e._t = W('L09', ph, -.1); return e; });
  d.rail = el('div', 'a', r, '', 'left:268px;top:330px;width:5px;height:542px;border-radius:4px;transform-origin:50% 0;background:linear-gradient(180deg,#5bf0c8,#6ea8ff);box-shadow:0 0 22px rgba(91,240,200,.7)');
  d.tAll = LN.L09.end + .2;
  cue(SC.wall.start, 'whoosh'); cue(LN.L08.start, 'ui_in');
  d.rows.forEach(e => { cue(e._t, 'slab'); });
  cue(d.tAll, 'chime_big');
  return d;
}, (t, d) => {
  const a = P(t, LN.L08.start - .2, LN.L08.start + .5, eout);
  show(d.h, a, `translateY(${(1 - a) * 24}px)`); show(d.sub, P(t, W('L08', 'no single') - .1, W('L08', 'no single') + .4, eout));
  d.rows.forEach((e, i) => {
    const ta = e._t, nb = i < 4 ? d.rows[i + 1]._t : d.tAll, ap = P(t, ta, ta + .45, eout);
    show(e, ap, `translateX(${(1 - ap) * -60}px)`);
    const act = win(t, ta, nb, .15, .2), all = Math.max(0, 1 - Math.abs(t - d.tAll - .3) / .6);
    const h = Math.max(act, all);
    e.style.borderColor = h > .02 ? `rgba(91,240,200,${.3 + .6 * h})` : '#243049';
    e.style.background = `linear-gradient(90deg,rgba(91,240,200,${.1 * h}),rgba(9,15,28,.92) 60%)`;
    e.style.boxShadow = `0 20px 60px rgba(0,0,0,.4),0 0 ${45 * h}px rgba(91,240,200,${.25 * h})`;
  });
  show(d.rail, P(t, d.rows[0]._t, d.tAll, lin) > 0 ? 1 : 0, `scaleY(${P(t, d.rows[0]._t, d.tAll + .1, eio)})`);
  G.tint = Math.max(G.tint, Math.max(0, 1 - Math.abs(t - d.tAll - .3) / .8));
});

// 5. TICKET ---------------------------------------------------------------------------------------
scene('ticket', r => {
  const d = {};
  const field = (k, v, id) => `<div style="display:flex;gap:18px;margin:7px 0"><div style="width:170px;color:#6b7893;flex:none">${k}</div><div id="${id}" style="color:#dbe4f2">${v}</div></div>`;
  d.card = el('div', 'a panel', r, `<div style="display:flex;justify-content:space-between;align-items:center"><div class="kicker" style="color:#ffb547"><span class="dot" style="background:#ffb547;margin-right:12px"></span>Ticket draft · T-1-1</div><div class="m" style="font-size:16px;color:#6b7893">from Examiner</div></div>
    <div class="m" style="font-size:20px;line-height:1.45;margin-top:22px">${field('clause_ref', 'R-1.1', 'f1')}${field('clause_quote', '', 'f2')}${field('behavior', 'idempotency', 'f3')}${field('observed', '', 'f4')}${field('severity', 'blocker', 'f5')}</div>`,
    'left:120px;top:190px;width:760px;height:450px;padding:28px 32px');
  d.f2 = d.card.querySelector('#f2'); d.f4 = d.card.querySelector('#f4');
  d.Q = 'A repeated write with the same retry key must be applied once';
  d.LEAK = ['Sent twice with retry key ', 'zebra-tango', '; ', 'receipt hashes were not identical', '.'];
  d.CLEAN = 'A repeated write with the same retry key was applied twice.';
  d.block = el('div', 'a', r, '<div class="g" style="font-weight:700;font-size:54px;letter-spacing:.06em">BLOCKED</div><div class="m" style="font-size:20px;margin-top:6px">rule 5 · 3 fingerprint hits</div>',
    'left:330px;top:340px;padding:18px 34px;border:4px solid #ff4d5e;border-radius:16px;color:#ff4d5e;background:rgba(40,6,12,.82);text-align:center;transform-origin:50% 50%');
  d.stamp = el('div', 'a', r, '<div class="g" style="font-weight:700;font-size:34px;letter-spacing:.08em">WARDEN-OK v1</div><div class="m" style="font-size:16px;margin-top:6px;opacity:.85">98b6d0f7db73…72932b32</div>',
    'left:560px;top:470px;padding:14px 26px;border:3px solid #5bf0c8;border-radius:14px;color:#5bf0c8;background:rgba(4,30,24,.85);text-align:center');
  d.gate = el('div', 'a', r, `<div style="position:absolute;inset:0;border-radius:20px;border:2px solid #2c3a56;background:linear-gradient(180deg,rgba(91,240,200,.08),rgba(9,15,28,.9))"></div>
    <div id="fpg" class="m" style="position:absolute;left:16px;right:16px;top:24px;font-size:13px;line-height:1.5;color:#3d5170;word-break:break-all"></div>
    <div class="g" style="position:absolute;left:0;right:0;bottom:24px;text-align:center;font-weight:700;font-size:24px;letter-spacing:.24em;color:#5bf0c8">WARDEN</div>`, 'left:920px;top:190px;width:180px;height:450px');
  d.fpg = d.gate.querySelector('#fpg'); d.gateBox = d.gate.firstElementChild;
  d.builder = el('div', 'a panel', r, `<div class="kicker" style="color:#6ea8ff"><span class="dot" style="background:#6ea8ff;margin-right:12px"></span>Builder</div>
    <div class="g" style="font-weight:600;font-size:32px;margin-top:20px;line-height:1.25">Acts only on<br>stamped tickets</div><div id="inbox" style="margin-top:34px"></div>`, 'left:1140px;top:190px;width:660px;height:450px;padding:28px 32px');
  d.inbox = d.builder.querySelector('#inbox');
  d.inbox.innerHTML = `<div style="display:flex;align-items:center;gap:16px;padding:16px 20px;border-radius:14px;border:1.5px solid #5bf0c8;background:rgba(91,240,200,.08)"><span class="m" style="font-size:20px">T-1-1</span><span style="font:500 20px/1 I;color:#9aa7bf;flex:1">retry key applied twice</span><span class="m" style="color:#5bf0c8;font-size:17px">✓ stamped</span></div>`;
  d.term = el('div', 'a term', r, '<div class="bar"><i></i><i></i><i></i><span>foreman — bin/fx</span></div><pre></pre>', 'left:120px;top:675px;width:1680px;height:250px');
  d.pre = d.term.querySelector('pre');
  d.tFind = W('L10', 'files a ticket'); d.tQuote = W('L10', 'quotes the requirement');
  d.tCheck = W('L11', 'checks every draft', -.2); d.tScan = W('L11', 'salted fingerprints'); d.tSecret = W('L11', 'secret retry key', -.1); d.tBlock = W('L11', 'Blocked', -.05);
  d.tRew = LN.L12.start + .1; d.tPass = W('L12', 'it passes', -.1); d.tStamp = W('L12', 'signed stamp', -.05); d.tSend = W('L12', 'The Builder acts', -.1);
  d.C1 = '$ fx warden.py check --ticket leaky.json'; d.C2 = '$ fx warden.py check --ticket clean.json';
  d.tC2 = d.tRew + 1.2;
  cue(SC.ticket.start, 'whoosh'); cue(LN.L10.start + .1, 'ui_in');
  cue(d.tFind, 'type', { dur: 1.6 }); cue(d.tQuote - .1, 'tick');
  cue(d.tCheck, 'swoosh_small'); cue(d.tCheck + .1, 'type', { dur: d.C1.length / 34 }); cue(d.tScan, 'scan', { dur: d.tBlock - d.tScan });
  cue(d.tSecret, 'glitch_small'); cue(d.tBlock - .5, 'riser', { dur: .5 }); cue(d.tBlock, 'impact'); cue(d.tBlock + .02, 'error');
  cue(d.tRew, 'type', { dur: 1.4 }); cue(d.tC2, 'type', { dur: d.C2.length / 34 }); cue(d.tPass, 'chime');
  cue(d.tStamp, 'stamp'); cue(d.tSend, 'whoosh_fast'); cue(d.tSend + .55, 'pop');
  return d;
}, (t, d) => {
  const s = SC.ticket;
  const a0 = P(t, s.start + .2, s.start + .9, eout);
  show(d.card, a0, `translateY(${(1 - a0) * 30}px)`);
  show(d.gate, P(t, s.start + .5, s.start + 1.2, eout)); show(d.builder, P(t, s.start + .8, s.start + 1.5, eout), `translateY(${(1 - P(t, s.start + .8, s.start + 1.5, eout)) * 30}px)`);
  show(d.term, P(t, LN.L11.start - .6, LN.L11.start, eout), `translateY(${(1 - P(t, LN.L11.start - .6, LN.L11.start, eout)) * 30}px)`);
  // fields
  const q = typed(d.Q, t, d.tFind, 40), qHL = P(t, d.tQuote, d.tQuote + .4);
  d.f2.innerHTML = `<span style="color:#5bf0c8;background:rgba(91,240,200,${.12 * qHL});border-radius:4px">“${esc(q)}${q.length === d.Q.length ? '”' : ''}</span>`;
  const rew = P(t, d.tRew, d.tRew + .35);
  if (t < d.tRew + .35) {
    const full = d.LEAK.join(''), n = Math.floor(clamp((t - d.tFind - 1.1) * 40, 0, full.length)); let out = '', c = 0;
    const hot = P(t, d.tSecret, d.tSecret + .35);
    d.LEAK.forEach((seg, i) => { const take = seg.slice(0, Math.max(0, n - c)); c += seg.length; const isHot = i === 1 || i === 3;
      out += isHot && hot > 0 ? `<span style="color:#ff6b79;background:rgba(255,77,94,${.18 * hot});text-decoration:underline ${hot > .5 ? 'wavy' : ''} #ff4d5e;text-underline-offset:5px">${esc(take)}</span>` : esc(take); });
    d.f4.innerHTML = `<span style="opacity:${1 - rew};${rew > 0 ? 'text-decoration:line-through #ff4d5e' : ''}">“${out}${n >= full.length ? '”' : ''}</span>`;
  } else {
    const c = typed(d.CLEAN, t, d.tRew + .35, 44);
    d.f4.innerHTML = `<span style="color:#e8eef7">“${esc(c)}${c.length === d.CLEAN.length ? '”' : ''}</span>`;
  }
  // ticket motion
  const toGate = P(t, d.tCheck, d.tCheck + .6, eio), recoil = P(t, d.tBlock, d.tBlock + .35, eout) * (1 - P(t, d.tRew, d.tRew + .6));
  const send = P(t, d.tSend, d.tSend + .7, eio);
  const shake = t > d.tBlock && t < d.tBlock + .4 ? Math.sin(t * 120) * 9 * (1 - (t - d.tBlock) / .4) : 0;
  d.card.style.transform = `translate(${toGate * 30 - recoil * 30 + shake + send * 1020}px,${a0 < 1 ? (1 - a0) * 30 : 0}px) scale(${1 - send * .55})`;
  d.card.style.transformOrigin = '100% 50%';
  d.card.style.opacity = (a0 * (1 - P(t, d.tSend + .45, d.tSend + .75))).toFixed(3);
  // gate fingerprint scan
  const scanning = t > d.tScan - .3 && t < d.tPass + .4;
  if (t > s.start + .5) { const rr = rng(Math.floor(t * 14) + 3); let h = ''; for (let i = 0; i < 22; i++) h += ('0000' + Math.floor(rr() * 65535).toString(16)).slice(-4) + ' '; d.fpg.textContent = h; }
  d.fpg.style.color = scanning ? '#5bf0c8' : '#33465f'; d.fpg.style.opacity = scanning ? (.55 + .45 * Math.abs(Math.sin(t * 9))).toFixed(2) : '.5';
  const red = win(t, d.tBlock, d.tRew + .2, .05, .4), grn = win(t, d.tPass, d.tSend + 1, .1, .4);
  d.gateBox.style.borderColor = red > .05 ? `rgba(255,77,94,${red})` : grn > .05 ? `rgba(91,240,200,${grn})` : '#2c3a56';
  d.gateBox.style.boxShadow = `0 0 ${60 * Math.max(red, grn)}px ${red > grn ? 'rgba(255,77,94,.5)' : 'rgba(91,240,200,.45)'}`;
  // stamps
  const bk = P(t, d.tBlock, d.tBlock + .3, back);
  show(d.block, win(t, d.tBlock, d.tRew + .3, .05, .35), `rotate(-7deg) scale(${1.6 - .6 * bk})`);
  const sk = P(t, d.tStamp, d.tStamp + .28, back);
  show(d.stamp, P(t, d.tStamp, d.tStamp + .12) * (1 - P(t, d.tSend + .45, d.tSend + .75)), `translate(${send * 820}px,${send * -40}px) rotate(${-6 + 0 * sk}deg) scale(${(1.7 - .7 * sk) * (1 - send * .55)})`);
  // builder inbox
  const ib = P(t, d.tSend + .55, d.tSend + .95, eout); show(d.inbox, ib, `translateY(${(1 - ib) * 20}px)`);
  const bh = win(t, d.tSend + .55, s.end, .2, .4); d.builder.style.borderColor = bh > .02 ? `rgba(110,168,255,${.3 + .6 * bh})` : '#243049'; d.builder.style.boxShadow = `0 30px 80px rgba(0,0,0,.45),0 0 ${50 * bh}px rgba(110,168,255,.35)`;
  // terminal
  let out = '';
  const c1 = typed(d.C1, t, d.tCheck + .1, 34);
  if (t > d.tCheck) out += `<span class="ice">${esc(c1)}</span>` + (c1.length < d.C1.length ? caret(t) : '');
  if (t > d.tBlock) out += `\n<span class="bad">WARDEN BLOCK rule=5 ticket=T-1-1 fingerprint hits=3</span>   <span class="mut">exit 2</span>`;
  if (t > d.tC2) { const c2 = typed(d.C2, t, d.tC2, 34); out += `\n<span class="ice">${esc(c2)}</span>` + (c2.length < d.C2.length ? caret(t) : ''); }
  if (t > d.tPass) out += `\n<span class="ok">WARDEN PASS ticket=T-1-1 level=1 attempt=1</span>   <span class="mut">exit 0</span>`;
  if (t > d.tStamp) out += `\n<span class="mut">stamp</span> <span class="ok">WARDEN-OK v1 98b6d0f7db735e3f19e6a1acdfdf0bf7124ed17b3051c25eb41a45de72932b32</span>`;
  if (t > d.tCheck && (c1.length === d.C1.length) && t < d.tC2 && t > d.tBlock) out += '\n' + caret(t);
  d.pre.innerHTML = out;
  $('#rflash').style.opacity = (Math.max(0, 1 - Math.abs(t - d.tBlock - .08) / .35) * .9).toFixed(3);
  G.red = Math.max(G.red, red * .8);
  if (shake) scenesRoot.style.transform = `translate(${shake * .6}px,${Math.cos(t * 97) * 4}px)`;
});

// 6. SEALED ------------------------------------------------------------------------------------
scene('sealed', r => {
  const d = {};
  const SEALED = ['04', '07', '10', '14', '16', '17'];
  d.lbl = el('div', 'a kicker', r, 'Examiner probes · milestone 1', 'left:150px;top:200px');
  d.tiles = [];
  for (let i = 1; i <= 20; i++) {
    const id = String(i).padStart(2, '0'), col = (i - 1) % 5, row = Math.floor((i - 1) / 5);
    const e = el('div', 'a m', r, `P-1-${id}`, `left:${150 + col * 150}px;top:${250 + row * 118}px;width:136px;height:100px;border-radius:14px;display:grid;place-items:center;font-size:21px;border:1.5px solid #243049;background:rgba(13,22,40,.9);color:#b8c4d8`);
    e._sealed = SEALED.includes(id); e._x = 150 + col * 150; e._y = 250 + row * 118; d.tiles.push(e);
  }
  d.vault = el('div', 'a panel', r, `<div class="kicker" style="color:#ffb547"><span class="dot" style="background:#ffb547;margin-right:12px"></span>Sealed · milestone 1</div><div id="lid" style="position:absolute;left:0;right:0;top:0;height:100%;border-radius:22px;transform-origin:50% 0"></div>`,
    'left:1110px;top:200px;width:660px;height:430px;padding:28px 32px');
  d.lid = d.vault.querySelector('#lid');
  d.slots = SEALED.map((id, k) => ({ x: 1110 + 40 + (k % 3) * 200, y: 200 + 110 + Math.floor(k / 3) * 140 }));
  d.seed = el('div', 'a chip', r, '<span class="m" style="color:#ffb547">seed</span><span>= milestone number</span>', 'left:1110px;top:655px');
  d.work = el('div', 'a chip', r, '<span class="m" style="color:#6ea8ff">working</span><span>14 probes</span>', 'left:150px;top:722px');
  d.hash = el('div', 'a term', r, '<div class="bar"><i></i><i></i><i></i><span>posted in the room · before any code is written</span></div><pre></pre>', 'left:150px;top:780px;width:1620px;height:140px');
  d.hpre = d.hash.querySelector('pre');
  d.H = '[SEALED-HASH] milestone=1  sha256=c9024a3785b845e398afd68cdf02da587896f47cc745ac80de37dfadbbab4522  count=6';
  d.open = el('div', 'a chip', r, '<span class="m" style="color:#5bf0c8">opened</span><span>exactly once</span>', 'left:1110px;top:712px;border-color:rgba(91,240,200,.45)');
  d.c1 = el('div', 'a chip', r, '<span class="dot" style="background:#5bf0c8"></span>No hand-picking', 'left:700px;top:120px');
  d.c2 = el('div', 'a chip', r, '<span class="dot" style="background:#5bf0c8"></span>No quiet edits', 'left:960px;top:120px');
  d.tHeld = W('L13', 'held back', -.1); d.tSeed = W('L13', 'chosen by'); d.tHash = W('L13', 'its hash');
  d.tOpen = W('L14', 'opened once', -.1); d.tCheck = W('L14', 'checked against'); d.tNo1 = W('L14', 'No hand'); d.tNo2 = W('L14', 'No quiet');
  cue(SC.sealed.start, 'whoosh'); for (let i = 0; i < 20; i++) cue(SC.sealed.start + .5 + i * .04, 'tick', { gain: .22 });
  d.tiles.filter(e => e._sealed).forEach((e, k) => cue(d.tHeld + k * .16 + .1, 'swoosh_small', { gain: .55 }));
  cue(d.tSeed, 'ui_in'); cue(d.tHash, 'type', { dur: 2.0 }); cue(d.tHash + 2.1, 'shimmer');
  cue(d.tOpen, 'vault'); cue(d.tCheck + .4, 'chime'); cue(d.tNo1, 'pop'); cue(d.tNo2, 'pop');
  return d;
}, (t, d) => {
  const s = SC.sealed;
  show(d.lbl, P(t, s.start + .3, s.start + .8));
  let k = 0;
  d.tiles.forEach((e, i) => {
    const a = P(t, s.start + .5 + i * .04, s.start + .9 + i * .04, eout);
    let x = e._x, y = e._y, sc = .85 + .15 * a;
    if (e._sealed) {
      const sl = d.slots[k], m = P(t, d.tHeld + k * .16, d.tHeld + k * .16 + .75, eio);
      x = lerp(e._x, sl.x, m); y = lerp(e._y, sl.y, m) - Math.sin(m * Math.PI) * 60;
      const hot = P(t, d.tHeld - .3 + k * .05, d.tHeld + k * .05);
      e.style.borderColor = hot > 0 ? `rgba(255,181,71,${.4 + .6 * hot})` : '#243049'; e.style.color = hot > .5 ? '#ffd58f' : '#b8c4d8';
      e.style.background = hot > 0 ? `rgba(255,181,71,${.12 * hot})` : 'rgba(13,22,40,.9)';
      e.style.zIndex = 5; k++;
    } else {
      const dim = P(t, d.tHeld + 1, d.tHeld + 1.6); e.style.borderColor = dim > 0 ? `rgba(110,168,255,${.25 + .35 * dim})` : '#243049';
    }
    e.style.left = x + 'px'; e.style.top = y + 'px'; show(e, a, `scale(${sc})`);
  });
  show(d.vault, P(t, s.start + .7, s.start + 1.3, eout), `translateY(${(1 - P(t, s.start + .7, s.start + 1.3, eout)) * 30}px)`);
  const op = P(t, d.tOpen, d.tOpen + .6, back);
  d.vault.style.borderColor = op > .01 ? `rgba(91,240,200,${.4 + .5 * op})` : t > d.tHeld + 1.2 ? 'rgba(255,181,71,.55)' : '#243049';
  d.vault.style.boxShadow = `0 30px 80px rgba(0,0,0,.45),0 0 ${50 * op}px rgba(91,240,200,.35)`;
  show(d.seed, P(t, d.tSeed, d.tSeed + .4, eout), `translateY(${(1 - P(t, d.tSeed, d.tSeed + .4, eout)) * 14}px)`);
  show(d.work, P(t, d.tHeld + 1.2, d.tHeld + 1.6, eout));
  show(d.hash, P(t, d.tHash - .5, d.tHash, eout), `translateY(${(1 - P(t, d.tHash - .5, d.tHash, eout)) * 20}px)`);
  const h = typed(d.H, t, d.tHash, 52);
  let out = `<span class="warn">${esc(h.slice(0, 13))}</span>${esc(h.slice(13))}` + (h.length < d.H.length ? caret(t) : '');
  if (t > d.tCheck + .4) out += `\n<span class="ok">✓ sealed set re-hashed at open: sha256 matches · opened 1×</span>`;
  d.hpre.innerHTML = out;
  show(d.open, P(t, d.tOpen + .2, d.tOpen + .6, eout));
  show(d.c1, P(t, d.tNo1, d.tNo1 + .35, back), `scale(${.9 + .1 * P(t, d.tNo1, d.tNo1 + .35, back)})`);
  show(d.c2, P(t, d.tNo2, d.tNo2 + .35, back), `scale(${.9 + .1 * P(t, d.tNo2, d.tNo2 + .35, back)})`);
});

// 7. ROOM ---------------------------------------------------------------------------------------
const ROOM_RECT = { x: 355, y: 150, w: 1210, h: 680 };
scene('room', r => {
  const d = {}, R = ROOM_RECT;
  d.chrome = el('div', 'a', r, `<div style="display:flex;align-items:center;gap:9px;height:100%;padding:0 20px"><i style="width:12px;height:12px;border-radius:50%;background:#ff5f57;display:block"></i><i style="width:12px;height:12px;border-radius:50%;background:#febc2e;display:block"></i><i style="width:12px;height:12px;border-radius:50%;background:#28c840;display:block"></i>
     <span style="margin-left:18px;font:500 17px/1 I;color:#9aa7bf">BAND Desktop — room recording</span><span id="rec" style="margin-left:auto;display:flex;align-items:center;gap:10px;font:700 15px/1 I;letter-spacing:.2em;color:#ff4d5e"><span class="dot" style="background:#ff4d5e"></span>REC</span></div>`,
    `left:${R.x}px;top:${R.y - 48}px;width:${R.w}px;height:48px;border-radius:18px 18px 0 0;background:#0e1626;border:1px solid #243049;border-bottom:none`);
  d.screen = el('div', 'a', r, '', `left:${R.x}px;top:${R.y}px;width:${R.w}px;height:${R.h}px;background:#070c17;border:1px solid #243049;border-radius:0 0 18px 18px;overflow:hidden`);
  d.rec = d.chrome.querySelector('#rec');
  const msgs = [['human', 'lino', '@Foreman JOB · task as published, milestones, pass bar'], ['Foreman', 'Foreman', '@Builder [WORK-ORDER] milestone=1'], ['Foreman', 'Foreman', '@Examiner [WORK-ORDER] milestone=1'],
    ['Examiner', 'Examiner', '[SEALED-HASH] milestone=1 sha256=…'], ['Builder', 'Builder', 'design notes · stage-1 committed'], ['Examiner', 'Examiner', 'findings → warden'], ['Foreman', 'Foreman', 'warden BLOCK → rewrite'],
    ['Foreman', 'Foreman', '@Builder [TICKET] T-1-1 · WARDEN-OK'], ['Builder', 'Builder', 'fix committed · ready for examination'], ['Examiner', 'Examiner', '[SEALED-OPEN] milestone=1'], ['Foreman', 'Foreman', '[FINAL-REPORT]']];
  d.msgs = msgs.map(([k, who, txt], i) => el('div', 'a', d.screen, `<div style="display:flex;align-items:center;gap:16px"><div style="width:42px;height:42px;border-radius:12px;background:${SEAT[k]}22;border:1.5px solid ${SEAT[k]}88;flex:none"></div><div><div style="font:600 18px/1 I;color:${SEAT[k]}">${who}</div><div class="m" style="font-size:19px;color:#c9d4e6;margin-top:7px">${txt}</div></div></div>`,
    `left:50px;right:50px;top:0;padding:14px 18px;border-radius:14px;background:rgba(14,22,38,.8);border:1px solid #1a2436`));
  d.tag = el('div', 'a', d.screen, 'SCHEMATIC · REPLACE WITH THE ROOM RECORDING', 'right:22px;bottom:18px;font:700 13px/1 I;letter-spacing:.2em;color:#3a4862');
  d.chips = el('div', 'a', r, '', 'left:0;right:0;top:856px;display:flex;justify-content:center;gap:18px');
  d.ch = [['#e8eef7', '1 human message'], ['#c3a6ff', '3 seats'], ['#5bf0c8', '0 human edits'], ['#6ea8ff', 'room.json → submission repo']].map(([c, s]) => el('div', 'chip', d.chips, `<span class="dot" style="background:${c}"></span>${s}`));
  d.tCh = [W('L15', 'One dispatch'), W('L15', 'three seats'), W('L15', 'Work orders'), W('L16', 'the export ships')];
  cue(SC.room.start, 'whoosh'); cue(SC.room.start + .6, 'ui_in');
  d.tCh.forEach(x => cue(x, 'pop', { gain: .7 }));
  return d;
}, (t, d) => {
  const s = SC.room, a = P(t, s.start + .1, s.start + 1, eout);
  show(d.chrome, a, `translateY(${(1 - a) * 40}px) scale(${.96 + .04 * a})`); show(d.screen, a, `translateY(${(1 - a) * 40}px) scale(${.96 + .04 * a})`);
  d.rec.style.opacity = Math.floor(t * 1.5) % 2 ? '.35' : '1';
  // schematic stream: messages arrive and scroll
  const t0 = s.start + 1.4, per = 2.6;
  d.msgs.forEach((m, i) => {
    const ta = t0 + i * per, ap = P(t, ta, ta + .45, eout), n = Math.max(0, (t - t0) / per), scroll = Math.max(0, n - 7.2) * 84;
    m.style.top = (40 + i * 84 - scroll) + 'px'; show(m, ap, `translateX(${(1 - ap) * 30}px)`);
  });
  d.ch.forEach((c, i) => show(c, P(t, d.tCh[i], d.tCh[i] + .35, back), `scale(${.9 + .1 * P(t, d.tCh[i], d.tCh[i] + .35, back)})`));
});

// 8. AUDIT ------------------------------------------------------------------------------------------
scene('audit', r => {
  const d = {};
  d.term = el('div', 'a term', r, '<div class="bar"><i></i><i></i><i></i><span>foreman — bin/fx</span></div><pre></pre>', 'left:150px;top:150px;width:1620px;height:420px');
  d.pre = d.term.querySelector('pre');
  d.strip = el('div', 'a', r, '', 'left:150px;top:600px;width:1620px;height:70px');
  d.ticks = []; for (let i = 0; i < 40; i++) { const k = i % 4 === 1 ? 'Builder' : i % 4 === 3 ? 'Examiner' : i % 5 === 0 ? 'human' : 'Foreman'; d.ticks.push(el('div', 'a', d.strip, '', `left:${i * 40.5}px;top:${i % 3 === 0 ? 14 : 24}px;width:22px;height:${i % 3 === 0 ? 42 : 22}px;border-radius:6px;background:${SEAT[k]};opacity:.25`)); }
  d.scan = el('div', 'a', d.strip, '', 'left:0;top:-10px;width:4px;height:90px;background:#5bf0c8;box-shadow:0 0 24px #5bf0c8');
  d.stats = el('div', 'a', r, '', 'left:150px;top:700px;display:flex;gap:18px');
  d.st = [['messages', 9], ['tool events', 4], ['leaks', 0], ['violations', 0]].map(([k, v]) => { const e = el('div', 'panel', d.stats, `<div class="kicker" style="font-size:14px">${k}</div><div class="g v" style="font-weight:600;font-size:64px;margin-top:10px">${v}</div>`, 'width:250px;padding:22px 26px;border-radius:18px'); e._v = v; return e; });
  d.badge = el('div', 'a', r, '<div class="g" style="font-weight:700;font-size:60px;letter-spacing:.06em">AUDIT PASS</div>', 'left:1280px;top:735px;padding:22px 40px;border-radius:20px;border:4px solid #5bf0c8;color:#5bf0c8;background:rgba(4,30,24,.8)');
  d.bubble = el('div', 'a', r, '<div style="font:600 17px/1 I;color:#c3a6ff">Foreman → @Builder</div><div class="m" style="font-size:20px;margin-top:9px;color:#e8eef7">retry key <span style="background:#e8eef7;color:#e8eef7;border-radius:3px">zzzzzzzzzzz</span> gave different receipt hashes</div>',
    'left:150px;top:610px;padding:16px 22px;border-radius:16px;border:1.5px solid #ff4d5e;background:rgba(40,8,14,.9)');
  d.secret = el('div', 'a chip', r, `${ICON.eyeoff('#5bf0c8')}<span>secret never printed</span>`, 'left:1290px;top:880px;border-color:rgba(91,240,200,.45)');
  d.C1 = '$ fx barrier_audit.py --transcript room.json --seats seats.json'; d.C2 = '$ fx barrier_audit.py --transcript room-leak.json --seats seats.json';
  d.tC1 = LN.L17.start + .2; d.tRe = W('L17', 're-checks'); d.tTool = W('L17', 'every tool call');
  d.tPass = W('L18', 'passes', -.1); d.tSlip = W('L18', 'Slip one', -.1); d.tC2 = d.tSlip + .7; d.tFail = W('L18', 'the audit fails', -.05); d.tSecret = W('L18', 'without ever');
  cue(SC.audit.start, 'whoosh'); cue(d.tC1, 'type', { dur: d.C1.length / 36 }); cue(d.tRe, 'scan', { dur: d.tPass - d.tRe });
  cue(d.tPass, 'chime_big'); cue(d.tPass + .1, 'stamp'); cue(d.tSlip, 'swoosh_small'); cue(d.tC2, 'type', { dur: .9 });
  cue(d.tFail - .4, 'riser', { dur: .4 }); cue(d.tFail, 'impact'); cue(d.tFail + .02, 'error'); cue(d.tSecret, 'pop');
  return d;
}, (t, d) => {
  const s = SC.audit;
  show(d.term, P(t, s.start + .2, s.start + .9, eout), `translateY(${(1 - P(t, s.start + .2, s.start + .9, eout)) * 30}px)`);
  let out = ''; const c1 = typed(d.C1, t, d.tC1, 36);
  out += `<span class="ice">${esc(c1)}</span>` + (c1.length < d.C1.length ? caret(t) : '');
  const passA = t > d.tPass;
  if (passA) out += `\n<span class="ok">AUDIT PASS</span> messages_scanned=9 tool_events=4 builder_deliveries=2 <span class="ok">leaks=0</span> tickets_rechecked=0 <span class="ok">violations=0</span> fs_violations={builder:0,examiner:0,foreman:0} fp_blocks_max_per_ticket=0`;
  if (t > d.tC2) { const c2 = typed(d.C2, t, d.tC2, 80); out += `\n\n<span class="ice">${esc(c2)}</span>` + (c2.length < d.C2.length ? caret(t) : ''); }
  if (t > d.tFail) out += `\n<span class="bad">AUDIT FAIL</span> messages_scanned=10 tool_events=4 builder_deliveries=3 <span class="bad">leaks=1</span> violations=1\n<span class="bad">rule1 event=13 fingerprint leak in a message to the builder</span>`;
  if (!passA && c1.length === d.C1.length) out += '\n' + caret(t);
  d.pre.innerHTML = out;
  // scan strip
  const sv = win(t, d.tRe - .3, d.tPass + .2, .3, .3); show(d.strip, Math.max(sv, P(t, d.tC1, d.tC1 + .4) * (1 - P(t, d.tSlip - .3, d.tSlip))));
  const sx = P(t, d.tRe, d.tPass, lin) * 1620; d.scan.style.left = sx + 'px'; d.scan.style.opacity = sv.toFixed(2);
  d.ticks.forEach((k, i) => { const lit = sx > i * 40.5; k.style.opacity = lit ? '.95' : '.25'; k.style.boxShadow = lit && Math.abs(sx - i * 40.5) < 60 ? '0 0 18px rgba(91,240,200,.7)' : 'none'; });
  const sa = P(t, d.tPass - .2, d.tPass + .3, eout) * 1; show(d.stats, sa, `translateY(${(1 - sa) * 20}px)`);
  const failed = t > d.tFail;
  d.st.forEach((e, i) => { const v = e.querySelector('.v'); const cnt = Math.round(e._v * P(t, d.tPass, d.tPass + .6, lin));
    if (i === 2) { v.textContent = failed ? '1' : String(cnt); v.style.color = failed ? '#ff4d5e' : '#5bf0c8'; e.style.borderColor = failed ? '#ff4d5e' : 'rgba(91,240,200,.5)'; }
    else if (i === 3) { v.textContent = failed ? '1' : String(cnt); v.style.color = failed ? '#ff4d5e' : '#5bf0c8'; }
    else v.textContent = String(failed && i === 0 ? 10 : cnt); });
  const bp = P(t, d.tPass + .05, d.tPass + .35, back);
  show(d.badge, P(t, d.tPass, d.tPass + .1), `rotate(-4deg) scale(${1.5 - .5 * bp})`);
  if (failed) { d.badge.firstElementChild.textContent = 'AUDIT FAIL'; d.badge.style.borderColor = '#ff4d5e'; d.badge.style.color = '#ff4d5e'; d.badge.style.background = 'rgba(40,6,12,.85)'; }
  else { d.badge.firstElementChild.textContent = 'AUDIT PASS'; d.badge.style.borderColor = '#5bf0c8'; d.badge.style.color = '#5bf0c8'; d.badge.style.background = 'rgba(4,30,24,.8)'; }
  if (failed) { const fb = P(t, d.tFail, d.tFail + .3, back); d.badge.style.transform = `rotate(-4deg) scale(${1.3 - .3 * fb})`; }
  const bb = P(t, d.tSlip, d.tSlip + .45, eout); show(d.bubble, bb * (1 - P(t, s.end - .6, s.end)), `translateX(${(1 - bb) * -60}px)`);
  show(d.secret, P(t, d.tSecret, d.tSecret + .35, back), `scale(${.9 + .1 * P(t, d.tSecret, d.tSecret + .35, back)})`);
  $('#rflash').style.opacity = Math.max(+$('#rflash').style.opacity || 0, Math.max(0, 1 - Math.abs(t - d.tFail - .08) / .35) * .8).toFixed(3);
  G.red = Math.max(G.red, win(t, d.tFail, s.end, .1, .5) * .5);
  const sh = t > d.tFail && t < d.tFail + .35 ? Math.sin(t * 120) * 7 * (1 - (t - d.tFail) / .35) : 0; if (sh) scenesRoot.style.transform = `translate(${sh}px,0)`;
});

// 9. PROOF ---------------------------------------------------------------------------------------
scene('proof', r => {
  const d = {};
  d.cols = [1, 2, 3, 4].map(n => {
    const x = 190 + (n - 1) * 400, e = el('div', 'a', r, '', `left:${x}px;top:180px;width:340px;height:430px`);
    e.innerHTML = `<div style="display:flex;align-items:center;gap:14px">${ICON.folder('#6ea8ff')}<span class="m" style="font-size:26px">stage-${n}/</span></div>
      <div class="pipe" style="position:absolute;left:21px;top:64px;width:3px;height:80px;background:#243049;overflow:hidden"><div style="width:100%;height:100%;background:#5bf0c8;transform-origin:50% 0"></div></div>
      <div class="panel cbox" style="position:absolute;left:0;top:150px;width:340px;padding:26px 26px 22px;border-radius:20px">
        <div style="display:flex;align-items:center;justify-content:space-between">${ICON.box('#5bf0c8')}${ICON.nonet('#9aa7bf')}</div>
        <div class="m" style="font-size:18px;color:#9aa7bf;margin-top:16px;line-height:1.5">docker run<br><span style="color:#e8eef7">--network none</span></div>
        <div style="display:flex;gap:10px;margin-top:18px">${['build', 'run', 'probe'].map(w => `<span class="m step" style="font-size:16px;padding:7px 12px;border-radius:8px;border:1px solid #243049;color:#6b7893">${w}</span>`).join('')}</div></div>`;
    return e;
  });
  d.head = el('div', 'a kicker', r, 'Every stage · clean container · no network', 'left:190px;top:120px');
  d.nums = el('div', 'a', r, '', 'left:190px;top:660px;display:flex;gap:30px');
  d.n = [[745, 'tests passing'], [5, 'independent review rounds'], [0, 'open critical or high findings']].map(([v, k]) => { const e = el('div', 'panel', d.nums, `<div class="g v" style="font-weight:600;font-size:96px;line-height:1;color:#5bf0c8">0</div><div style="font:500 24px/1.3 I;color:#9aa7bf;margin-top:12px">${k}</div>`, 'width:490px;padding:30px 36px;border-radius:22px'); e._v = v; return e; });
  d.log = el('div', 'a', r, '<span class="m" style="color:#5bf0c8">factory/READY.md</span>&nbsp;&nbsp;every finding logged, with its fix and its test', 'left:190px;top:885px;font:500 22px/1 I;color:#9aa7bf');
  d.tN = [W('L20', 'Seven hundred', -.1), W('L20', 'five rounds', -.1), W('L20', 'every finding', -.1)];
  cue(SC.proof.start, 'whoosh'); [0, 1, 2, 3].forEach(i => { cue(LN.L19.start + .3 + i * .45, 'pop', { gain: .6 }); cue(LN.L19.start + 1.4 + i * .45, 'tick', { gain: .4 }); });
  cue(d.tN[0], 'count', { dur: 1.2 }); cue(d.tN[0] + 1.2, 'chime_small'); cue(d.tN[1], 'pop'); cue(d.tN[2], 'pop'); cue(d.tN[2] + .5, 'ui_in');
  return d;
}, (t, d) => {
  const s = SC.proof, L19 = LN.L19;
  show(d.head, P(t, s.start + .3, s.start + .8));
  d.cols.forEach((e, i) => {
    const a = P(t, L19.start + .3 + i * .45, L19.start + .8 + i * .45, eout); show(e, a, `translateY(${(1 - a) * 40}px)`);
    const pf = P(t, L19.start + .9 + i * .45, L19.start + 1.5 + i * .45, eio); e.querySelector('.pipe div').style.transform = `scaleY(${pf})`;
    e.querySelectorAll('.step').forEach((sp, j) => { const on = t > L19.start + 1.5 + i * .45 + j * .25; sp.style.color = on ? '#5bf0c8' : '#6b7893'; sp.style.borderColor = on ? 'rgba(91,240,200,.6)' : '#243049'; });
    e.querySelector('.cbox').style.boxShadow = `0 30px 80px rgba(0,0,0,.45),0 0 ${40 * pf}px rgba(91,240,200,.18)`;
  });
  d.n.forEach((e, i) => { const a = P(t, d.tN[i] - .2, d.tN[i] + .3, eout); show(e, a, `translateY(${(1 - a) * 30}px)`); e.querySelector('.v').textContent = String(Math.round(e._v * P(t, d.tN[i], d.tN[i] + 1.2, eout))); });
  show(d.log, P(t, d.tN[2] + .4, d.tN[2] + .9, eout));
});

// 10. CLOSE ---------------------------------------------------------------------------------------
scene('close', r => {
  const d = {};
  d.doc = el('div', 'a panel', r, `<div style="display:flex;align-items:center;gap:12px">${ICON.doc('#9aa7bf')}<span class="m" style="font-size:22px">mandates/builder.md</span></div>
    <div style="margin-top:26px">${[88, 72, 94, 60, 82, 70, 90, 54].map(w => `<div style="height:12px;width:${w}%;border-radius:6px;background:#1e2a40;margin:16px 0"></div>`).join('')}</div>`, 'left:240px;top:220px;width:620px;height:460px;padding:30px 34px');
  d.lint = el('div', 'a chip', r, '<span class="m" style="color:#5bf0c8">lint</span><span>task terms: 0 hits</span>', 'left:240px;top:705px;border-color:rgba(91,240,200,.45)');
  d.p1 = el('div', 'a panel', r, '<div class="kicker" style="font-size:14px">this run</div><div class="g" style="font-size:40px;font-weight:600;margin-top:12px">Product A</div>', 'left:1060px;top:240px;width:300px;padding:28px 30px');
  d.p2 = el('div', 'a panel', r, '<div class="kicker" style="font-size:14px;color:#5bf0c8">next</div><div class="g" style="font-size:40px;font-weight:600;margin-top:12px">Product B</div>', 'left:1420px;top:240px;width:300px;padding:28px 30px;border-color:rgba(91,240,200,.45)');
  d.seats = ['Foreman', 'Builder', 'Examiner'].map((n, i) => el('div', 'a', r, '', `left:0;top:0;width:58px;height:58px;border-radius:50%;background:${SEAT[n]}33;border:2.5px solid ${SEAT[n]};box-shadow:0 0 22px ${SEAT[n]}66`));
  d.logo = el('div', 'a', r, LOGO(190, 'cl'), 'left:865px;top:250px;width:190px;height:190px');
  d.word = el('div', 'a g', r, 'CLEANROOM', 'left:0;right:0;top:470px;text-align:center;font-weight:600;font-size:112px;letter-spacing:.26em;padding-left:.26em');
  d.tag1 = el('div', 'a g', r, 'Build in the dark.', 'left:0;right:960px;top:650px;text-align:right;padding-right:14px;font-weight:500;font-size:50px;color:#c9d4e6');
  d.tag2 = el('div', 'a g', r, 'Prove it in the light.', 'left:960px;right:0;top:650px;text-align:left;padding-left:14px;font-weight:600;font-size:50px;color:#5bf0c8');
  d.end = el('div', 'a', r, 'MIRROR LABS &nbsp;·&nbsp; STARFIELD LABS × BAND DARK FACTORY HACKATHON 2026 &nbsp;·&nbsp; <span class="m" style="letter-spacing:.04em;color:#e8eef7">github.com/linoxbt/Cleanroom</span>', 'left:0;right:0;top:820px;text-align:center;font:600 20px/1 I;letter-spacing:.24em;color:#8b98b2');
  d.tLint = W('L21', 'never name'); d.tSame = W('L21', 'the same three'); d.tR = LN.L22.start - .15; d.tT1 = LN.L23.start - .05; d.tT2 = W('L23', 'Prove it', -.05);
  cue(SC.close.start, 'whoosh'); cue(d.tLint, 'chime_small'); cue(d.tSame, 'swoosh_small'); cue(d.tSame + .5, 'pop');
  cue(d.tR - 1.0, 'riser', { dur: 1.0 }); cue(d.tR, 'impact_big'); cue(d.tR + .05, 'shimmer'); cue(d.tT2, 'swell_soft'); cue(SC.close.end - 4.2, 'sub_end');
  return d;
}, (t, d) => {
  const s = SC.close, out1 = P(t, d.tR - .5, d.tR - .05);
  const a = P(t, s.start + .2, s.start + .8, eout) * (1 - out1);
  show(d.doc, a, `translateY(${(1 - a) * 30}px)`); show(d.lint, P(t, d.tLint, d.tLint + .35, back) * (1 - out1));
  show(d.p1, a * (1 - .55 * P(t, d.tSame, d.tSame + .6))); show(d.p2, P(t, d.tSame - .1, d.tSame + .4, eout) * (1 - out1), `translateX(${(1 - P(t, d.tSame - .1, d.tSame + .4, eout)) * 40}px)`);
  const mv = P(t, d.tSame + .1, d.tSame + .9, eio);
  d.seats.forEach((e, i) => { const x = lerp(1090 + i * 72, 1450 + i * 72, mv), y = 420 - Math.sin(mv * Math.PI) * (50 + i * 10);
    e.style.left = x + 'px'; e.style.top = y + 'px'; show(e, P(t, s.start + .6 + i * .1, s.start + 1 + i * .1, eout) * (1 - out1)); });
  const lr = P(t, d.tR, d.tR + .9, back);
  show(d.logo, P(t, d.tR, d.tR + .2), `scale(${.6 + .4 * lr})`);
  const wl = P(t, d.tR + .25, d.tR + 1.1, eout); show(d.word, wl, `translateY(${(1 - wl) * 30}px)`); d.word.style.letterSpacing = `${.26 + .08 * (1 - P(t, d.tR + .25, d.tR + 2.5, eout))}em`;
  show(d.tag1, P(t, d.tT1, d.tT1 + .5, eout), `translateX(${(1 - P(t, d.tT1, d.tT1 + .5, eout)) * -20}px)`);
  show(d.tag2, P(t, d.tT2, d.tT2 + .5, eout), `translateX(${(1 - P(t, d.tT2, d.tT2 + .5, eout)) * 20}px)`);
  show(d.end, P(t, LN.L23.end + .5, LN.L23.end + 1.3, eout));
  G.bright = Math.max(G.bright, P(t, d.tT2, d.tT2 + 1.5) * (1 - P(t, s.end - 2, s.end)));
  $('#flash').style.opacity = Math.max(+$('#flash').style.opacity || 0, Math.max(0, 1 - Math.abs(t - d.tR) / .45) * .75).toFixed(3);
  $('#black').style.opacity = P(t, s.end - 1.6, s.end - .1, eio).toFixed(3);
});

// ---- frame -------------------------------------------------------------------------------------
function render(t) {
  G.tint = 0; G.red = 0; G.bright = 0;
  $('#flash').style.opacity = 0; $('#rflash').style.opacity = 0; $('#black').style.opacity = 0; scenesRoot.style.transform = '';
  for (const s of SCENES) {
    const sc = SC[s.name], fi = s.name === 'open' ? 0 : .55, fo = s.name === 'close' ? 0 : .5;
    const a = (fi ? P(t, sc.start - fi * .2, sc.start + fi, eout) : 1) * (fo ? 1 - P(t, sc.end - fo, sc.end + .1, eio) : 1);
    const vis = t >= sc.start - .2 && t <= sc.end + .15 && a > .001;
    s.root.style.display = vis ? 'block' : 'none';
    if (!vis) continue;
    const zin = 1 - P(t, sc.start - .1, sc.start + fi, eout), zout = P(t, sc.end - fo, sc.end + .1, eio);
    s.root.style.opacity = a.toFixed(4);
    s.root.style.transform = `scale(${1 + .035 * zin - .025 * zout})`;
    s.root.style.filter = (zin > .01 || zout > .01) ? `blur(${(zin * 10 + zout * 8).toFixed(2)}px)` : 'none';
    s.draw(t, s.d);
  }
  drawBg(t);
  const sc = T.scenes.find(s => t >= s.start && t < s.end) || T.scenes[0], ch = CHAP[sc.name];
  const chap = $('#chapter');
  if (ch) { chap.querySelector('b').textContent = ch[0]; chap.querySelector('span').textContent = ch[1]; chap.style.opacity = (P(t, sc.start + .2, sc.start + .8) * (1 - P(t, sc.end - .5, sc.end))).toFixed(3); }
  else chap.style.opacity = 0;
  const hudA = P(t, SC.problem.start - .2, SC.problem.start + .6) * (1 - P(t, SC.close.start + .5, SC.close.start + 1.2));
  $('#mark').style.opacity = hudA.toFixed(3); $('#prog').style.opacity = (hudA * .9).toFixed(3);
  $('#prog div').style.width = (100 * t / T.total).toFixed(3) + '%';
  drawCaps(t);
  grainCtx.putImageData(GRAIN[Math.floor(t * 24) % GRAIN.length], 0, 0);
}
window.render = render; window.CUES = CUES; window.ROOM_RECT = ROOM_RECT;
window.READY = document.fonts.ready.then(() => { render(0); return true; });
