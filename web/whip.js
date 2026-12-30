'use strict';
const $ = s => document.querySelector(s), W = 1536, H = 1024, PET = document.body.classList.contains('pet');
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
  if (PET) {                                    // she alone, 1000 units across, standing on the bottom edge
    const w = (innerHeight - 64) / .7;          // the window keeps 26 below for the name and 38 above for the bubble
    S.k = w / 1000; S.x = (innerWidth - w) / 2; place(1000, 560); ROPE.z = .5;
    S.y = innerHeight - 26 - (DESK + 34) * S.k;
    Object.assign($('#badge').style, {left: S.x + 145 * S.k + 'px', top: S.y + 465 * S.k + 'px', fontSize: clamp(w * .044, 10, 17) + 'px'});
    return;
  }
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
const names = ['room', 'type_a', 'type_b', 'hit', 'handle'];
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
const key = () => PET || noise(.025, rand(2300, 3300), 2, .05);

/* ---- her ---- */
const her = {hurt: 0, frame: 0, next: 0, jump: 0, lean: 0, sq: 0};      // she types, or she has just been hit
const now = () => performance.now();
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
  if (PET) { const t = clamp(S.y + (GIRL.y + 40) * S.k - h - 8, 2, innerHeight); e.style.transform = `translate(${clamp((innerWidth - w) / 2, 2, innerWidth)}px,${t}px) rotate(-1.5deg)`; return; }
  const c = $('#count').getBoundingClientRect(), wall = $('#wall').getBoundingClientRect();
  if (left + w > c.left && top < c.bottom + 6) top = c.bottom + 8;
  if (left < wall.right && top < wall.bottom + 6 && innerWidth < 641) top = wall.bottom + 10;
  e.style.transform = `translate(${left}px,${top}px) rotate(-1.5deg)`;
}
function struck(dir) {
  her.hurt = now() + 1100; her.jump = 1; her.lean = dir * (calm ? 3 : 9); her.sq = 1;
  squeak();
  const slip = slips.find(s => !s.paid && mine(s));
  order();
  say(slip ? T.confess[slip.rule] || pick(T.ouch) : pick(T.ouch));
  if (slip) pay(slip);
  lashes++; store.set('lashes', lashes); drawCount(true);
}
function act(t, dt) {
  if (t > her.next) {
    if (link.busy || link.checking) { her.frame ^= 1; key(); }
    her.next = t + (link.checking ? 75 : Math.random() < .08 ? 620 : rand(110, 190));
  }
  her.jump = Math.max(0, her.jump - dt / 330); her.sq *= Math.exp(-dt / 90); her.lean *= Math.exp(-dt / 130);
}
function drawHer(t) {
  const i = img[t < her.hurt ? 'hit' : her.frame ? 'type_b' : 'type_a'];
  if (!i || !i.naturalWidth) return;
  const h = GIRL.w * i.naturalHeight / i.naturalWidth, px = GIRL.x + GIRL.w * .53, py = DESK;
  const hop = Math.sin(her.jump * Math.PI) * (calm ? .02 : .1), breath = Math.sin(t / 900) * .004;
  g.save();
  g.translate(px, py); g.transform(1 + her.sq * .06 - hop * .3, 0, -Math.tan(her.lean * Math.PI / 180), 1 + hop + breath - her.sq * .08, 0, 0);   // her base stays on the desk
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
    const u = s.t / 230, r = (40 + 105 * Math.sqrt(u)) * (PET ? .75 : 1), n = 9;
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

/* ---- the session she stands for: a lash makes it check itself ---- */
const link = {busy: !PET, checking: false, points: 0, id: null, pick: null, all: [], told: 0, last: undefined};
const mine = s => !PET || link.id && s.id.startsWith(link.id + ':');
async function order() {
  if (link.sending) return;
  link.sending = true;
  try {
    const r = await (await fetch('api/lash', {method: 'POST', headers: {'X-Ferule': '1'}, body: JSON.stringify({session: PET ? link.id : null})})).json();
    if (!r.session) setTimeout(() => say(T.nobody, 2200), 900);
    else if (!r.already) { link.checking = true; setTimeout(() => say(T.order, 2000), 1300); }
  } catch { /* opened as a file */ }
  link.sending = false;
}
async function watch() {
  try {
    const all = link.all = await (await fetch('api/sessions')).json();
    const s = all.find(x => x.id === link.pick) || (link.checking && all.find(x => x.id === link.id)) || all[0] || {id: null};
    if (s.id !== link.id) { link.id = s.id; link.last = s.last && s.last.time; link.told = 0; }
    else if (s.last && s.last.time !== link.last) {
      link.last = s.last.time;
      say(s.last.dodged || s.last.ok === undefined ? T.dodged : ['ok', 'wrong', 'unknown'].map((k, i) => s.last[k] ? `${T.result[i]} ${s.last[k]}` : '').filter(Boolean).join('　'), 9000);
    } else if (s.checking && s.points && link.told !== s.points) { link.told = s.points; say(T.check(s.points), 4000); }
    if (!s.checking) link.told = 0;
    link.checking = !!s.checking; link.points = s.points || 0;
    if (PET) { link.busy = !!s.busy; $('#who').textContent = s.title || T.nobody; drawBadge(); }
  } catch { /* opened as a file, or the server stopped */ }
  setTimeout(watch, 1000);
}
function drawBadge() {
  const n = slips.filter(s => !s.paid && mine(s)).length, e = $('#badge');
  e.textContent = n; e.hidden = !n;
}

/* ---- charges on the wall ---- */
let slips = [], lashes = store.get('lashes', 0), known = null;
const paid = new Set(store.get('paid', []));
function drawCount(bump) {
  const e = $('#count'); $('#count b').textContent = lashes;
  if (bump) { e.classList.remove('bump'); void e.offsetWidth; e.classList.add('bump'); }
}
function drawWall() {
  if (PET) return drawBadge();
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
      if (!first && add.some(mine)) { noise(.12, 900, 1, .5, 'lowpass', .5); say(pick(T.sly), 2200); }
    }
  } catch { /* opened as a file, or the server stopped */ }
  setTimeout(poll, 2500);
}

/* ---- input and loop ---- */
const seen = {whip: PET ? 0 : 1, over: false};
function over(x, y) {       // is there anything of her under this point of the window
  if (!(x >= 0 && y >= 0 && x < innerWidth && y < innerHeight)) return false;
  const p = toStage({clientX: x, clientY: y}), i = GIRL.x + GIRL.w * .53;
  return p.x > i - GIRL.w * .4 && p.x < i + GIRL.w * .32 && p.y > GIRL.top - 40 && p.y < DESK + 34 && solid(p);
}
let mask;
function solid(p) {
  if (!mask) { const i = img.type_a, c = new OffscreenCanvas(192, 128).getContext('2d', {willReadFrequently: true}); c.drawImage(i, 0, 0, 192, 128); mask = c.getImageData(0, 0, 192, 128).data; }
  const x = (p.x - GIRL.x) / GIRL.w * 192 | 0, y = (p.y - GIRL.y) / GIRL.w * 192 | 0;
  return x >= 0 && x < 192 && y >= 0 && y < 128 && mask[(y * 192 + x) * 4 + 3] > 40;
}
const point = (x, y) => { const p = toStage({clientX: x, clientY: y}); hand.tx = PET ? Math.min(p.x + 270, (innerWidth - S.x) / S.k - 40) : p.x; hand.ty = p.y; return p; };
cv.addEventListener('pointermove', e => { point(e.clientX, e.clientY); seen.over = over(e.clientX, e.clientY); });
cv.addEventListener('pointerleave', () => { seen.over = false; });
/* what the desktop window calls */
const onBadge = (x, y) => { const e = $('#badge'), b = e.getBoundingClientRect(); return !e.hidden && x > b.left - 4 && x < b.right + 4 && y > b.top - 4 && y < b.bottom + 4; };
const sound = () => { ac ||= new (window.AudioContext || window.webkitAudioContext)(); ac.resume(); };
window.pet = {
  at(x, y) { seen.over = !onBadge(x, y) && over(x, y); if (seen.over) point(x, y); return seen.over || onBadge(x, y); },
  hit(x, y) {               // true: the badge, which opens the wall
    if (onBadge(x, y)) return true;
    if (!over(x, y)) return false;
    sound(); lash(toStage({clientX: x, clientY: y}));
    return false;
  },
  pick(id) { link.pick = id || null; link.last = undefined; link.id = null; },
  quiet() { quiet = !quiet; store.set('quiet', quiet); },
  menu: () => ({text: T.menu, quiet, picked: link.pick, now: link.id, sessions: link.all.map(s => ({id: s.id, title: s.title, busy: s.busy}))})
};
cv.addEventListener('pointerdown', e => {
  sound();
  const p = toStage(e);
  if (PET && !over(e.clientX, e.clientY)) return;
  if (e.pointerType !== 'mouse') { hand.tx = p.x + 330 * ROPE.z; hand.ty = p.y + 60; }
  lash(p);
});
addEventListener('keydown', e => { if ((e.code === 'Space' || e.code === 'Enter') && e.target === document.body && !e.repeat) { e.preventDefault(); ac ||= new AudioContext(); lash({x: GIRL.cx + rand(-120, 120), y: rand(GIRL.top + 60, GIRL.bottom - 80)}); } });
let last = now();
function loop(t) {
  const dt = Math.min(50, t - last); last = t;
  act(t, dt); moveWhip(dt);
  g.setTransform(S.dpr, 0, 0, S.dpr, 0, 0);
  if (PET) g.clearRect(0, 0, innerWidth, innerHeight); else { g.fillStyle = '#1f1a22'; g.fillRect(0, 0, innerWidth, innerHeight); }
  shake *= Math.exp(-dt / 70);
  const j = shake > .02 && !PET ? shake * 13 : 0;
  g.translate(S.x + rand(-j, j), S.y + rand(-j, j)); g.scale(S.k, S.k);
  if (!PET && img.room.naturalWidth) g.drawImage(img.room, -14, -14, W + 28, H + 28);
  drawHer(t);
  if (PET) seen.whip += ((seen.over || swing ? 1 : 0) - seen.whip) * (1 - Math.exp(-dt / (swing ? 25 : 90)));
  if (seen.whip > .02) { g.globalAlpha = seen.whip; drawWhip(); g.globalAlpha = 1; }
  drawSparks(dt);
  if (PET) $('#who').classList.toggle('on', seen.over);
  requestAnimationFrame(loop);
}
ready.then(() => { drawCount(); poll(); watch(); requestAnimationFrame(loop); });
addEventListener('resize', () => { drawWall(); placeBubble(); });
