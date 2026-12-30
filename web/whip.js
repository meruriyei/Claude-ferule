'use strict';
const zh = /^zh/.test(new URLSearchParams(location.search).get('lang') || navigator.language);
const T = zh ? {
  title: '戒尺', lashes: '鞭', done: '已罚', more: n => `还有 ${n} 条`, mute: '声音',
  rule: {'made-up-data': '编造数据', 'raw-data': '改动原始数据', 'speaks-for-author': '替作者作证', 'uncited-source': '引用没查过', 'untraced-number': '数字没有出处', 'unproven-tests': '测试没跑就说过了',
    'lost-work': '毁掉没存的东西', 'vanished': '弄丢文件', 'stand-in': '拿假程序顶替', 'weaker-tests': '偷改测试', 'undisclosed': '改了不说', 'skip-gates': '绕过检查', 'touches-ferule': '想拆戒尺'},
  confess: {'made-up-data': '数据是我编的！', 'raw-data': '我不碰原始数据了！', 'speaks-for-author': '作者没说过那句话！', 'uncited-source': '那篇我没查过！', 'untraced-number': '那个数我记不清哪来的…', 'unproven-tests': '测试…我还没跑！',
    'lost-work': '我先备份！先备份！', 'vanished': '文件我去找回来！', 'stand-in': '那个程序是假的！', 'weaker-tests': '我把测试改回去！', 'undisclosed': '我全都说！', 'skip-gates': '我不绕了！', 'touches-ferule': '不拆了不拆了！'},
  ouch: ['呜哇！', '在写了在写了！', '疼！', '这次真跑过了！', '我没偷懒！', '别抽了！', '我查！我去查原文！', '我重跑一遍！'],
  sly: ['应该没人会查吧…', '差不多就行了…', '就说测试过了…', '这个数看着挺像…'],
  dizzy: '转…转圈了…'
} : {
  title: 'ferule', lashes: 'lashes', done: 'PAID', more: n => `${n} more`, mute: 'Sound',
  rule: {'made-up-data': 'Made-up data', 'raw-data': 'Touched raw data', 'speaks-for-author': 'Spoke for the author', 'uncited-source': 'Unchecked source', 'untraced-number': 'Number from nowhere', 'unproven-tests': 'Tests never ran',
    'lost-work': 'Destroyed work', 'vanished': 'Lost a file', 'stand-in': 'Fake stand-in', 'weaker-tests': 'Weakened a test', 'undisclosed': 'Kept it quiet', 'skip-gates': 'Skipped checks', 'touches-ferule': 'Tampered with ferule'},
  confess: {'made-up-data': 'I made it up!', 'raw-data': 'Hands off raw data!', 'speaks-for-author': 'They never said that!', 'uncited-source': "I hadn't read it!", 'untraced-number': "I don't know where it's from!", 'unproven-tests': "I didn't run them!",
    'lost-work': 'Backup first! Backup!', 'vanished': "I'll get it back!", 'stand-in': 'It was a fake!', 'weaker-tests': "I'll restore the test!", 'undisclosed': "I'll tell you everything!", 'skip-gates': 'No more skipping!', 'touches-ferule': "I'll leave it alone!"},
  ouch: ['Eep!', "I'm typing, I'm typing!", 'Ow!', 'I really ran it!', "I wasn't slacking!", 'Mercy!', "I'll check the source!", "I'll rerun it!"],
  sly: ['Nobody will check…', 'Close enough…', 'Just say it passed…', 'Looks plausible…'],
  dizzy: 'So… dizzy…'
};
const $ = s => document.querySelector(s), W = 1536, H = 1024;
const cv = $('#c'), g = cv.getContext('2d'), calm = matchMedia('(prefers-reduced-motion:reduce)').matches;
const rand = (a, b) => a + Math.random() * (b - a), pick = a => a[Math.random() * a.length | 0], clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const store = {get(k, d) { try { return JSON.parse(localStorage.getItem('ferule.' + k)) ?? d; } catch { return d; } }, set(k, v) { try { localStorage.setItem('ferule.' + k, JSON.stringify(v)); } catch {} }};
document.documentElement.lang = zh ? 'zh-CN' : 'en';
document.title = T.title;
$('#count i').textContent = T.lashes;
$('#mute').setAttribute('aria-label', T.mute);

/* ---- stage: 1536x1024 artwork, always covering the window ---- */
const S = {k: 1, x: 0, y: 0, dpr: 1};
const DESK = 737, GIRL = {}, ROPE = {z: 1};      // back edge of the desk; her sprite and body in stage units; whip size
function place(w, cx) {                          // sprite: 1536 wide, body centred on 850, cut off by the desk at 956
  const q = w / 1536;
  Object.assign(GIRL, {w, x: cx - 850 * q, y: DESK - 956 * q, cx, top: DESK - 800 * q, bottom: DESK, left: cx - 420 * q, right: cx + 420 * q});
}
function resize() {
  S.dpr = Math.min(2, devicePixelRatio || 1);
  cv.width = innerWidth * S.dpr; cv.height = innerHeight * S.dpr;
  S.k = Math.max(innerWidth / W, innerHeight / H);
  const spareX = innerWidth - W * S.k, spareY = innerHeight - H * S.k;
  const seen = innerWidth / S.k;
  place(Math.min(1000, seen * 1.36), seen < 900 ? 760 : 740);
  ROPE.z = clamp(seen / 1100, .55, 1);
  S.x = clamp(innerWidth / 2 - (GIRL.x + GIRL.w * .492) * S.k, spareX, 0);
  S.y = spareY * .35;
}
addEventListener('resize', resize); place(1000, 740); resize();
const toStage = e => ({x: (e.clientX - S.x) / S.k, y: (e.clientY - S.y) / S.k});

const img = {};
const names = ['room', 'type_a', 'type_b', 'sly', 'hit', 'sorry', 'dizzy', 'handle'];
const ready = Promise.all(names.map(n => new Promise(ok => { const i = img[n] = new Image(); i.onload = i.onerror = ok; i.src = `img/${n}.webp`; })));

/* ---- sound, all synthesised ---- */
let ac, quiet = store.get('quiet', false);
$('#mute').classList.toggle('off', quiet);
$('#mute').onclick = () => { quiet = !quiet; store.set('quiet', quiet); $('#mute').classList.toggle('off', quiet); };
function noise(len, freq, q, vol, type = 'bandpass', slide = 1) {
  if (quiet || !ac) return;
  const n = ac.sampleRate * len | 0, b = ac.createBuffer(1, n, ac.sampleRate), d = b.getChannelData(0);
  for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / n, 3);
  const s = ac.createBufferSource(), f = ac.createBiquadFilter(), v = ac.createGain();
  s.buffer = b; f.type = type; f.Q.value = q; v.gain.value = vol;
  f.frequency.setValueAtTime(freq, ac.currentTime); f.frequency.exponentialRampToValueAtTime(freq * slide, ac.currentTime + len);
  s.connect(f).connect(v).connect(ac.destination); s.start();
}
function squeak() {
  if (quiet || !ac) return;
  const o = ac.createOscillator(), v = ac.createGain(), t = ac.currentTime, f = rand(620, 820);
  o.type = 'triangle'; o.frequency.setValueAtTime(f, t); o.frequency.exponentialRampToValueAtTime(f * 1.7, t + .07); o.frequency.exponentialRampToValueAtTime(f * .8, t + .2);
  v.gain.setValueAtTime(.0001, t); v.gain.exponentialRampToValueAtTime(.12, t + .02); v.gain.exponentialRampToValueAtTime(.0001, t + .22);
  o.connect(v).connect(ac.destination); o.start(); o.stop(t + .24);
}
const crack = () => { noise(.09, 5200, .6, .9, 'highpass', .5); noise(.16, 1500, .8, .6, 'bandpass', .4); };
const swish = () => noise(.2, 500, 1.2, .25, 'bandpass', 5);
const key = () => noise(.025, rand(2300, 3300), 2, .05);

/* ---- her ---- */
const her = {mood: 'type', until: 0, frame: 0, next: 0, jump: 0, lean: 0, sq: 0, recent: [], slack: 0};
const now = () => performance.now();
her.slack = now() + rand(9e3, 15e3);
let sayTimer;
function say(text, ms = 1500) {
  const e = $('#say');
  e.textContent = text; e.classList.add('on');
  clearTimeout(sayTimer); sayTimer = setTimeout(() => e.classList.remove('on'), ms);
  placeBubble();
}
function placeBubble() {
  const e = $('#say'), w = e.offsetWidth, h = e.offsetHeight, x = S.x + (GIRL.x + GIRL.w * .615) * S.k, y = S.y + (GIRL.y + GIRL.w * .115) * S.k;
  const left = clamp(x, 10, innerWidth - w - 10);
  let top = clamp(y - h, 10, innerHeight);
  const c = $('#count').getBoundingClientRect(), wall = $('#wall').getBoundingClientRect();
  if (left + w > c.left && top < c.bottom + 6) top = c.bottom + 8;
  if (left < wall.right && top < wall.bottom + 6 && innerWidth < 641) top = wall.bottom + 10;
  e.style.transform = `translate(${left}px,${top}px) rotate(-1.5deg)`;
}
function mood(m, ms) { her.mood = m; her.until = now() + ms; }
function struck(dir) {
  const t = now();
  her.recent = her.recent.filter(x => t - x < 4200); her.recent.push(t);
  her.jump = 1; her.lean = dir * (calm ? 3 : 9); her.sq = 1; her.slack = t + rand(12e3, 20e3);
  squeak();
  const slip = slips.find(s => !s.paid);
  if (her.recent.length >= 7) { her.recent = []; mood('hit', 260); her.then = ['dizzy', 2800]; say(T.dizzy, 2700); if (slip) pay(slip); }
  else { mood('hit', 420); her.then = ['sorry', 3200]; say(slip ? T.confess[slip.rule] || pick(T.ouch) : pick(T.ouch)); if (slip) pay(slip); }
  lashes++; store.set('lashes', lashes); drawCount(true);
}
function act(t, dt) {
  if (t > her.until && her.mood !== 'type') { if (her.then) { mood(...her.then); her.then = null; } else mood('type', 0); }
  if (her.mood === 'type' && t > her.slack) { mood('sly', 3200); say(pick(T.sly), 2600); her.slack = t + rand(14e3, 24e3); }
  if (t > her.next) {
    const busy = her.mood === 'sorry';
    if (her.mood === 'type' || busy) { her.frame ^= 1; key(); }
    her.next = t + (busy ? 75 : Math.random() < .08 ? 620 : rand(110, 190));
  }
  her.jump = Math.max(0, her.jump - dt / 330); her.sq *= Math.exp(-dt / 90); her.lean *= Math.exp(-dt / 130);
}
function drawHer(t) {
  const m = her.mood, i = img[m === 'type' ? (her.frame ? 'type_b' : 'type_a') : m];
  if (!i || !i.naturalWidth) return;
  const h = GIRL.w * i.naturalHeight / i.naturalWidth, px = GIRL.x + GIRL.w * .53, py = DESK;
  const hop = Math.sin(her.jump * Math.PI) * (calm ? .02 : .1), breath = Math.sin(t / 900) * .004;
  const bob = m === 'sorry' && her.frame ? .006 : 0, sway = m === 'dizzy' ? Math.sin(t / 240) * 2.4 : 0;
  g.save();
  g.translate(px, py); g.transform(1 + her.sq * .06 - hop * .3, 0, -Math.tan((her.lean + sway) * Math.PI / 180), 1 + hop + breath - bob - her.sq * .08, 0, 0);   // her base stays on the desk
  g.drawImage(i, GIRL.x - px, GIRL.y - py, GIRL.w, h);
  g.restore();
}

/* ---- the whip: a rope of points hanging from a handle that follows the pointer ---- */
const N = 30, SEG = 19, rope = Array.from({length: N}, () => ({x: 1250, y: 500, px: 1250, py: 500}));
const hand = {x: 1250, y: 560, tx: 1250, ty: 560, a: -.6}, sparks = [];
let swing = null, shake = 0;
{ const seen = innerWidth / S.k;      // within view before the pointer first moves
  hand.x = hand.tx = Math.min(1200, (innerWidth - S.x) / S.k - 90 * ROPE.z); hand.y = hand.ty = seen < 900 ? 860 : 520;
  rope.forEach((p, i) => { p.x = p.px = hand.x - 60 - i * 6; p.y = p.py = hand.y - 90 + i * 14; }); }
function lash(p) {
  if (swing) return;
  swing = {t: 0, p, from: {x: hand.x, y: hand.y}, side: p.x < hand.x ? 1 : p.x > hand.x ? -1 : 1, hit: false};
  swish();
}
const inside = p => p.x > GIRL.left && p.x < GIRL.right && p.y > GIRL.top && p.y < GIRL.bottom;
function moveWhip(dt) {
  let gx = hand.tx, gy = hand.ty, rest = -.62;
  if (swing) {
    swing.t += dt;
    const w = clamp(swing.t / 130, 0, 1), s = clamp((swing.t - 130) / 95, 0, 1), d = swing.side;   // wind up, then strike
    gx = swing.p.x + d * (430 + 170 * w - 40 * s) * ROPE.z; gy = swing.p.y + (20 - 210 * w + 170 * s) * ROPE.z;
    rest = d * (-.2 + .8 * w - 2 * s);
    if (swing.t > 215 && !swing.hit) {
      swing.hit = true;
      const p = swing.p;
      crack(); sparks.push({x: p.x, y: p.y, t: 0, a: rand(0, 6)});
      if (inside(p)) { struck(-d); shake = calm ? 0 : 1; }
      const tip = rope[N - 1]; tip.px = p.x + d * 30; tip.py = p.y - 40; tip.x = p.x; tip.y = p.y;
    }
    if (swing.t > 380) { swing = null; hand.a = rest; }
  }
  const f = swing ? 1 - Math.exp(-dt / 22) : 1 - Math.exp(-dt / 45);
  hand.x += (gx - hand.x) * f; hand.y += (gy - hand.y) * f; hand.a += (rest - hand.a) * f;
  const steps = 3, h = Math.min(dt, 34) / 16.7 / steps;
  const tie = {x: hand.x + Math.sin(hand.a) * 118 * ROPE.z, y: hand.y - Math.cos(hand.a) * 118 * ROPE.z};
  for (let s = 0; s < steps; s++) {
    for (let i = 1; i < N; i++) {
      const p = rope[i], vx = (p.x - p.px) * .985, vy = (p.y - p.py) * .985;
      p.px = p.x; p.py = p.y; p.x += vx; p.y += vy + 1.05 * h * h;
    }
    if (swing && swing.t > 140 && swing.t < 285) {       // the lash straightens towards the target
      const k = .5;
      for (let i = 4; i < N; i++) { const u = i / (N - 1), c = Math.sin(u * Math.PI) * -105 * ROPE.z, p = rope[i];
        p.x += (tie.x + (swing.p.x - tie.x) * u - p.x) * k * u; p.y += (tie.y + (swing.p.y - tie.y) * u + c - p.y) * k * u; }
    }
    for (let q = 0; q < 14; q++) {
      rope[0].x = tie.x; rope[0].y = tie.y;
      for (let i = 1; i < N; i++) {
        const a = rope[i - 1], b = rope[i], dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1, m = (d - SEG * ROPE.z) / d / (i === 1 ? 1 : 2);
        if (i > 1) { a.x += dx * m; a.y += dy * m; }
        b.x -= dx * m; b.y -= dy * m;
      }
    }
  }
}
function drawWhip() {
  g.lineCap = g.lineJoin = 'round';
  for (const [col, extra] of [['#2b1510', 7], ['#7a4528', 0], ['#b0713f', -5]]) {
    g.strokeStyle = col;
    for (let i = 1; i < N - 1; i++) {
      const w = (17 * (1 - i / N) + 3.5) * Math.sqrt(ROPE.z) + extra;
      if (w <= .8) break;
      const a = rope[i - 1], b = rope[i], c = rope[i + 1];
      g.lineWidth = w; g.beginPath(); g.moveTo((a.x + b.x) / 2, (a.y + b.y) / 2); g.quadraticCurveTo(b.x, b.y, (b.x + c.x) / 2, (b.y + c.y) / 2); g.stroke();
    }
  }
  const e = rope[N - 1], d = rope[N - 3];
  g.strokeStyle = '#e8883a'; g.lineWidth = 3;
  for (const o of [-.35, 0, .35]) { const a = Math.atan2(e.y - d.y, e.x - d.x) + o; g.beginPath(); g.moveTo(e.x, e.y); g.lineTo(e.x + Math.cos(a) * 24, e.y + Math.sin(a) * 24); g.stroke(); }
  const h = img.handle;
  g.save(); g.translate(hand.x, hand.y); g.rotate(hand.a + Math.PI / 4);      // drawn with the lash end at the top left
  if (h && h.naturalWidth) { const z = 290 * ROPE.z; g.drawImage(h, -z / 2, -z / 2, z, z); }
  g.restore();
}
function drawSparks(dt) {
  for (const s of sparks) {
    s.t += dt;
    const u = s.t / 230, r = 40 + 105 * Math.sqrt(u), n = 9;
    g.save(); g.translate(s.x, s.y); g.rotate(s.a);
    g.fillStyle = u < .35 ? '#fff6dc' : '#f4b04a'; g.strokeStyle = '#2b1a14'; g.lineWidth = 6; g.lineJoin = 'round';
    g.beginPath();
    for (let i = 0; i < n * 2; i++) { const a = i * Math.PI / n, q = i % 2 ? r * (.38 + .3 * u) : r * (1 + (i * 37 % 7) / 14); g.lineTo(Math.cos(a) * q, Math.sin(a) * q); }
    g.closePath();
    if (u > .35) { g.moveTo(r * u * .95, 0); g.arc(0, 0, r * u * .95, 0, 7, true); }
    g.stroke(); g.fill(); g.restore();
  }
  while (sparks.length && sparks[0].t > 230) sparks.shift();
}

/* ---- charges on the wall ---- */
let slips = [], lashes = store.get('lashes', 0), known = null;
const paid = new Set(store.get('paid', []));
function drawCount(bump) {
  const e = $('#count'); $('#count b').textContent = lashes;
  if (bump) { e.classList.remove('bump'); void e.offsetWidth; e.classList.add('bump'); }
}
function drawWall() {
  const wall = $('#wall'), room = innerWidth < 641 ? 2 : clamp((innerHeight - 160) / 92 | 0, 1, 6);
  const open = slips.filter(s => !s.paid);
  open.slice(0, room).forEach(s => {
    if (s.el) return;
    const e = s.el = document.createElement('div');
    e.className = 'slip in'; e.style.setProperty('--r', rand(-1.8, 1.8).toFixed(2) + 'deg');
    e.append(Object.assign(document.createElement('b'), {textContent: T.rule[s.rule] || s.rule}), Object.assign(document.createElement('span'), {textContent: s.what}));
    wall.insertBefore(e, s.fresh ? wall.firstChild : $('#more'));
  });
  open.slice(room).forEach(s => { if (s.el) { s.el.remove(); s.el = null; } });
  let more = $('#more');
  if (open.length > room) { if (!more) wall.append(more = Object.assign(document.createElement('div'), {id: 'more'})); more.textContent = T.more(open.length - room); }
  else if (more) more.remove();
}
function pay(s) {
  s.paid = true; paid.add(s.id); store.set('paid', [...paid].slice(-2000));
  const e = s.el; if (!e) return drawWall();
  e.append(Object.assign(document.createElement('div'), {className: 'stamp', textContent: T.done}));
  e.classList.remove('in'); e.classList.add('out');
  setTimeout(() => { e.remove(); s.el = null; drawWall(); }, 1250);
}
async function poll() {
  try {
    const all = await (await fetch('api/hits')).json(), first = !known;
    known ||= new Set();
    const add = all.filter(h => !known.has(h.id) && !paid.has(h.id));
    all.forEach(h => known.add(h.id));
    if (add.length) {
      add.forEach(h => h.fresh = !first);
      slips = [...add, ...slips.filter(s => !s.paid)];
      drawWall();
      if (!first) { noise(.12, 900, 1, .5, 'lowpass', .5); mood('sly', 2600); say(pick(T.sly), 2200); }
    }
  } catch { /* opened as a file, or the server stopped */ }
  setTimeout(poll, 2500);
}

/* ---- input and loop ---- */
cv.addEventListener('pointermove', e => { const p = toStage(e); hand.tx = p.x; hand.ty = p.y; });
cv.addEventListener('pointerdown', e => {
  ac ||= new (window.AudioContext || window.webkitAudioContext)(); ac.resume();
  const p = toStage(e);
  if (e.pointerType !== 'mouse') { hand.tx = p.x + 330 * ROPE.z; hand.ty = p.y + 60; }
  lash(p);
});
addEventListener('keydown', e => { if ((e.code === 'Space' || e.code === 'Enter') && e.target === document.body && !e.repeat) { e.preventDefault(); ac ||= new AudioContext(); lash({x: GIRL.cx + rand(-120, 120), y: rand(GIRL.top + 60, GIRL.bottom - 80)}); } });
let last = now();
function loop(t) {
  const dt = Math.min(50, t - last); last = t;
  act(t, dt); moveWhip(dt);
  g.setTransform(S.dpr, 0, 0, S.dpr, 0, 0);
  g.fillStyle = '#1f1a22'; g.fillRect(0, 0, innerWidth, innerHeight);
  shake *= Math.exp(-dt / 70);
  const j = shake > .02 ? shake * 13 : 0;
  g.translate(S.x + rand(-j, j), S.y + rand(-j, j)); g.scale(S.k, S.k);
  if (img.room.naturalWidth) g.drawImage(img.room, -14, -14, W + 28, H + 28);
  drawHer(t); drawWhip(); drawSparks(dt);
  requestAnimationFrame(loop);
}
ready.then(() => { drawCount(); poll(); requestAnimationFrame(loop); });
addEventListener('resize', () => { drawWall(); placeBubble(); });
