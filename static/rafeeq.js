// Rafeeq, the little robot who lives on the page. No libraries, no image or sound files.
// window.rafeeq: dock(x, y), say(text), confused(text), happy(text), think(text), calm(), mute(on)
{
const SIZE = document.body.classList.contains('home') ? 92 : 76, TAU = Math.PI * 2;
const calmMotion = matchMedia('(prefers-reduced-motion: reduce)');
const rand = (a, b) => a + Math.random() * (b - a), pick = list => list[Math.floor(Math.random() * list.length)];
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));

const style = document.createElement('style');
style.textContent = `
.rafeeq { position: fixed; left: 0; top: 0; width: ${SIZE}px; height: ${SIZE * 1.12}px; margin: ${-SIZE * .56}px ${-SIZE / 2}px; padding: 0; border: 0; background: none; cursor: grab; z-index: 60; touch-action: none; user-select: none; -webkit-user-select: none; -webkit-tap-highlight-color: transparent; will-change: transform; transition: opacity .15s; }
.rafeeq.aside { pointer-events: none; opacity: .3; }
.rafeeq:active { cursor: grabbing; }
.rafeeq:focus-visible { outline: 3px solid #ffe23d; outline-offset: 6px; border-radius: 40px; }
.rafeeq svg { display: block; width: 100%; height: 100%; overflow: visible; filter: drop-shadow(0 10px 10px rgb(5 16 70 / .35)); pointer-events: none; }
.rafeeq-say { position: fixed; left: 0; top: 0; z-index: 61; max-width: min(15rem, 62vw); padding: .5rem .85rem; border-radius: 16px; background: #fff; color: #0c1a4d; font-weight: 600; font-size: 1rem; line-height: 1.5; box-shadow: 0 10px 24px -8px rgb(5 16 70 / .5); pointer-events: none; opacity: 0; transition: opacity .18s; }
.rafeeq-bit { position: fixed; left: 0; top: 0; z-index: 59; pointer-events: none; font-weight: 700; line-height: 1; }
`;
document.head.append(style);

const bot = document.createElement('button');
bot.type = 'button'; bot.className = 'rafeeq'; bot.setAttribute('aria-label', 'رفيق، الروبوت المساعد');
bot.innerHTML = `<svg viewBox="0 0 120 134" aria-hidden="true">
<defs><linearGradient id="rq-b" x1="0" y1="0" x2="0" y2="1"><stop offset=".45" stop-color="#fff"/><stop offset="1" stop-color="#c3d0f7"/></linearGradient>
<linearGradient id="rq-v" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1b2f8f"/><stop offset="1" stop-color="#091450"/></linearGradient>
<clipPath id="rq-c"><rect x="25" y="36" width="70" height="42" rx="20"/></clipPath></defs>
<path data-p="flame" d="M52 112q8 24 16 0z" fill="#ffe23d"/>
<g data-p="ant"><path d="M60 26V11" stroke="#c3d0f7" stroke-width="4" stroke-linecap="round"/><circle data-p="bulb" cx="60" cy="8" r="6.5" fill="#ffe23d"/></g>
<rect x="43" y="86" width="34" height="27" rx="13" fill="url(#rq-b)"/><circle data-p="heart" cx="60" cy="101" r="4" fill="#ffe23d"/>
<rect x="7" y="47" width="14" height="22" rx="7" fill="#ffe23d"/><rect x="99" y="47" width="14" height="22" rx="7" fill="#ffe23d"/>
<rect x="14" y="22" width="92" height="70" rx="33" fill="url(#rq-b)"/><rect x="25" y="36" width="70" height="42" rx="20" fill="url(#rq-v)"/>
<g clip-path="url(#rq-c)"><g data-p="face">
<g data-p="open"><g data-p="el"><rect x="-6" y="-9" width="12" height="18" rx="6"/></g><g data-p="er"><rect x="-6" y="-9" width="12" height="18" rx="6"/></g></g>
<g data-p="arc" fill="none" stroke-width="5" stroke-linecap="round"><path d="M38 57q7-10 14 0M68 57q7-10 14 0"/></g>
<g data-p="shut" fill="none" stroke-width="4.5" stroke-linecap="round"><path d="M38 55q7 6 14 0M68 55q7 6 14 0"/></g>
<g data-p="spin" fill="none" stroke-width="3" stroke-linecap="round"><path data-p="s1" d="M0 0c3-2 5 3 1 5s-9-3-6-8 12-3 13 3-5 11-11 9"/><path data-p="s2" d="M0 0c3-2 5 3 1 5s-9-3-6-8 12-3 13 3-5 11-11 9"/></g>
<path data-p="mouth" fill="none" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/></g>
<g data-p="lids" fill="#0c1a66"><rect data-p="l1" x="-14" y="-24" width="28" height="18"/><rect data-p="l2" x="-14" y="-24" width="28" height="18"/></g>
<path d="M34 43q6-4 14-4" stroke="#fff" stroke-opacity=".35" stroke-width="4" stroke-linecap="round" fill="none"/></g>
<circle data-p="hl" r="9" fill="#fff" stroke="#c3d0f7" stroke-width="2"/><circle data-p="hr" r="9" fill="#fff" stroke="#c3d0f7" stroke-width="2"/></svg>`;
const p = {}; bot.querySelectorAll('[data-p]').forEach(el => p[el.dataset.p] = el);
const talk = document.createElement('div'); talk.className = 'rafeeq-say'; talk.setAttribute('role', 'status'); talk.dir = 'auto';
document.body.append(bot, talk);

// ---- voice: small synthesised beeps, only after the visitor first touches the page
let audio, muted = false, engine;
try { muted = localStorage.getItem('rafeeq-muted') === '1'; } catch {}
const wake = () => { audio ??= new (window.AudioContext || window.webkitAudioContext)(); if (audio.state === 'suspended') audio.resume(); };
for (const type of ['pointerdown', 'keydown']) addEventListener(type, wake, { passive: true });
const beep = (from, to, length = .09, delay = 0, type = 'sine', volume = .07) => {
  if (!audio || muted) return;
  const t = audio.currentTime + delay, o = audio.createOscillator(), g = audio.createGain();
  o.type = type; o.frequency.setValueAtTime(from, t); o.frequency.exponentialRampToValueAtTime(to, t + length);
  g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(volume, t + .012); g.gain.exponentialRampToValueAtTime(.0008, t + length);
  o.connect(g).connect(audio.destination); o.start(t); o.stop(t + length + .02);
};
const SOUND = {
  hello: () => { beep(620, 940, .1); beep(880, 1400, .13, .11); },
  poke: () => beep(rand(700, 1000), rand(1100, 1600), .08),
  huh: () => { beep(520, 470, .12); beep(480, 980, .2, .15); },
  grr: () => { for (let i = 0; i < 4; i++) beep(rand(150, 210), 110, .07, i * .075, 'square', .035); },
  rage: () => { for (let i = 0; i < 7; i++) beep(i % 2 ? 1250 : 780, i % 2 ? 700 : 1350, .075, i * .08, 'square', .03); },
  bonk: () => beep(260, 70, .12, 0, 'triangle', .13),
  yay: () => [660, 830, 990, 1320].forEach((f, i) => beep(f, f * 1.03, .1, i * .075)),
  dizzy: () => { for (let i = 0; i < 5; i++) beep(900 - i * 120, 700 - i * 110, .13, i * .13, 'triangle'); },
  grab: () => beep(500, 1500, .16),
  chat: words => { for (let i = 0; i < Math.min(7, words + 1); i++) beep(rand(620, 1150), rand(620, 1250), .055, i * .075, 'sine', .035); },
};
const engineOn = () => { // a tiny motor whose pitch follows his speed
  if (!audio || muted || engine) return;
  const o = audio.createOscillator(), g = audio.createGain(); o.type = 'sawtooth'; o.frequency.value = 200; g.gain.value = .012;
  o.connect(g).connect(audio.destination); o.start(); engine = { o, g };
};
const engineOff = () => { if (engine) { engine.g.gain.setTargetAtTime(0, audio.currentTime, .05); engine.o.stop(audio.currentTime + .3); engine = null; } };

// ---- little things that fly off him
const bit = (text, colour, size, dx, dy, time = 1100, x = at.x, y = at.y - 40) => {
  if (calmMotion.matches) return;
  const el = document.createElement('span'); el.className = 'rafeeq-bit'; el.setAttribute('aria-hidden', 'true');
  if (text) el.textContent = text; else Object.assign(el.style, { width: `${size}px`, height: `${size}px`, borderRadius: '50%', background: colour });
  Object.assign(el.style, { color: colour, fontSize: `${size}px` }); document.body.append(el);
  const turn = rand(-40, 40);
  el.animate([
    { transform: `translate(${x}px, ${y}px) translate(-50%, -50%) scale(.2)`, opacity: 0 },
    { transform: `translate(${x + dx * .4}px, ${y + dy * .5}px) translate(-50%, -50%) scale(1.15) rotate(${turn * .4}deg)`, opacity: 1, offset: .25 },
    { transform: `translate(${x + dx}px, ${y + dy}px) translate(-50%, -50%) scale(.9) rotate(${turn}deg)`, opacity: 0 },
  ], { duration: time, easing: 'cubic-bezier(.2, .7, .3, 1)' }).onfinish = () => el.remove();
};
const questions = (n = 5) => { for (let i = 0; i < n; i++) setTimeout(() => bit('؟', pick(['#ffe23d', '#fff', '#ffc21a']), rand(24, 46), rand(-75, 75), rand(-110, -55), 1500), i * 170); };
const steam = () => { for (const side of [-1, 1]) bit('', 'rgb(255 255 255 / .85)', rand(9, 16), side * rand(35, 60), rand(-45, -15), 650, at.x + side * 38, at.y - 14); };
const confetti = () => { for (let i = 0; i < 18; i++) bit('', pick(['#ffe23d', '#fff', '#8fb0ff']), rand(6, 13), rand(-130, 130), rand(-150, 50), rand(800, 1400)); };

// ---- body
const at = { x: innerWidth * .5, y: -120, vx: 0, vy: 0 }, home = { x: .15, y: .72 };
let mood = 'idle', until = 0, turn = 0, turnV = 0, squash = 0, squashV = 0, spin = 0, spinTo = 0;
let look = { x: 0, y: 0 }, gaze = { x: 0, y: 0, until: 0 }, pointer = null, blink = 0, nextBlink = 1500, nextIdea = 4000, awake = 0;
let mode = 'dock', modeEnd = 0, way = { x: 0, y: 0, until: 0 }, pokes = 0, lastPoke = 0, grudge = 0, now = 0, quiet = 0, lastPuff = 0;
const hands = [-1, 1].map(side => ({ side, x: 0, y: 0, vx: 0, vy: 0 }));
let wave = 0;

const feel = (name, ms = 2200) => { mood = name; until = now + ms; };
const say = (text, ms) => {
  if (!text) return; talk.textContent = text; talk.style.opacity = 1; const words = text.split(' ').length;
  quiet = now + (ms || 1500 + words * 330); SOUND.chat(words);
};
const hop = (power = 420) => { if (!calmMotion.matches) { at.vy -= power; squashV -= 5; } };
const rage = () => {
  pokes = 0; feel('mad', 5200); say(pick(['خلااااص!', 'قلت لك خلص!', 'هيك؟ طيب!'])); SOUND.rage();
  if (calmMotion.matches) return;
  mode = 'fly'; modeEnd = now + 4600; way.until = 0; setTimeout(() => { if (mode === 'fly') engineOn(); }, 250);
};
const land = caught => {
  engineOff(); mode = 'dock'; grudge = now + 9000;
  if (caught) { feel('happy', 2600); spinTo += 360; SOUND.yay(); say(pick(['مسكتني!', 'ههه، طيب طيب'])); grudge = 0; }
  else { feel('dizzy', 2300); SOUND.dizzy(); }
};
const poke = () => {
  if (mode === 'fly') return land(true);
  pokes = now - lastPoke < 1400 ? pokes + 1 : 1; lastPoke = now; squashV += 9; wave = 0;
  if (pokes >= 6) return rage();
  if (pokes >= 4) { feel('cross', 2600); SOUND.grr(); steam(); say(pokes === 4 ? 'هيه! شوي شوي' : 'آخر تحذير!'); return; }
  if (now < grudge) { feel('cross', 1800); SOUND.grr(); return say('لسا زعلان منك'); }
  hop(260); SOUND.poke(); feel(pokes === 3 ? 'wow' : 'happy', 1700);
  say(pick([['هلا!', 'أنا رفيق', 'كيف أساعدك؟'], ['بيدغدغ!', 'هههه'], ['شو في؟', 'نعم؟']][pokes - 1]));
};

// Tap, drag and throw
let grip = null;
bot.addEventListener('pointerdown', e => { bot.setPointerCapture(e.pointerId); grip = { x: e.clientX, y: e.clientY, dx: at.x - e.clientX, dy: at.y - e.clientY, moved: false }; });
bot.addEventListener('pointermove', e => {
  if (!grip) return;
  if (!grip.moved && Math.hypot(e.clientX - grip.x, e.clientY - grip.y) > 9 && mode !== 'fly') { grip.moved = true; mode = 'held'; feel('wow', 9e9); SOUND.grab(); say(pick(['وين ماخذني؟', 'أنا بطير!', 'نزلني!'])); }
  if (grip.moved) { grip.tx = e.clientX + grip.dx; grip.ty = e.clientY + grip.dy; }
});
const release = () => {
  if (!grip) return; const { moved } = grip; grip = null;
  if (!moved) return;
  const speed = Math.hypot(at.vx, at.vy); mode = 'free'; modeEnd = now + (speed > 900 ? 1300 : 250); feel(speed > 900 ? 'wow' : 'happy', 1300);
  bot.dataset.dragged = '1'; setTimeout(() => delete bot.dataset.dragged, 60);
};
bot.addEventListener('pointerup', release); bot.addEventListener('pointercancel', release);
bot.addEventListener('click', () => { if (!bot.dataset.dragged) poke(); });
addEventListener('pointermove', e => { pointer = { x: e.clientX, y: e.clientY, t: now }; stir(); }, { passive: true });
let lastScroll = scrollY;
addEventListener('scroll', () => { const d = scrollY - lastScroll; lastScroll = scrollY; if (mode === 'dock' && !calmMotion.matches) at.vy -= clamp(d, -60, 60) * 5; gaze = { x: 0, y: Math.sign(d), until: now + 500 }; stir(); }, { passive: true });
const stir = () => { if (mood === 'sleep') { feel('wow', 900); hop(300); SOUND.hello(); } awake = now; };

const idea = () => { // what he does when nobody is asking him anything
  const roll = Math.random();
  if (now - awake > 24000) { mood = 'sleep'; until = 9e9; return; }
  if (roll < .45) gaze = { x: rand(-1, 1), y: rand(-.7, .7), until: now + rand(700, 1600) };
  else if (roll < .62) hop(rand(180, 330));
  else if (roll < .74) spinTo += 360;
  else if (roll < .88) wave = now + 1300;
  else feel('happy', 1100);
};

const MOUTH = { idle: 'M55 70q5 4 10 0', happy: 'M52 67q8 10 16 0', cross: 'M54 71h12', mad: 'M51 72l4.5-4 4.5 4 4.5-4 4.5 4', confused: 'M53 71q3.500-4 7 0t7 0', wow: 'M57 70a3 3.500 0 1 0 6 0a3 3.500 0 1 0-6 0', dizzy: 'M52 71q4-4 8 0t8 0', sleep: 'M57 71h6', think: 'M56 70h7' };
const LID = { cross: [8, 14], mad: [10, 24] };
const show = (el, on) => { el.style.display = on ? '' : 'none'; };

// A button or field underneath him must get the tap, so he fades and lets it through.
const CONTROL = 'a, button, input, select, textarea, label, summary';
const covers = () => [[0, 0], [-.4, -.4], [.4, -.4], [-.4, .4], [.4, .4]].some(([x, y]) =>
  document.elementsFromPoint(at.x + x * SIZE, at.y + y * SIZE).some(el => el !== bot && el.closest(CONTROL)));
setInterval(() => bot.classList.toggle('aside', mode === 'dock' && covers()), 120);

let last = 0;
const frame = time => {
  const dt = Math.min(.033, (time - last) / 1000 || .016); last = time; now = time;
  const W = innerWidth, H = innerHeight, m = SIZE * .5, still = calmMotion.matches;
  if (now > until && mood !== 'idle') { if (mood === 'dizzy') { say('دوخت...'); feel('cross', 1500); } else mood = 'idle'; }
  if (mode === 'dock' && mood === 'idle' && now > nextIdea) { idea(); nextIdea = now + rand(2200, 5200); }

  // where to
  let tx = home.x * W, ty = home.y * H, k = 46, damp = 7.5;
  if (mode === 'fly') {
    if (now > way.until || Math.hypot(way.x - at.x, way.y - at.y) < 60) way = { x: rand(m, W - m), y: rand(m, H - m), until: now + rand(260, 520) };
    tx = way.x; ty = way.y; k = 95; damp = 4.2;
    if (now > modeEnd) land(false);
    if (now - lastPuff > 45) { lastPuff = now; bit('', pick(['rgb(255 255 255 / .8)', '#ffe23d', '#ff8a7f']), rand(7, 15), rand(-14, 14), rand(5, 30), 520, at.x, at.y + 26); if (Math.random() < .2) steam(); }
  } else if (mode === 'held' && grip) { tx = grip.tx; ty = grip.ty; k = 420; damp = 26; }
  else if (mode === 'free') { k = 0; damp = .9; at.vy += 900 * dt; if (now > modeEnd) mode = 'dock'; }
  else ty += still ? 0 : Math.sin(now / 620) * 6;
  if (still && mode === 'dock') { at.x = tx; at.y = ty; at.vx = at.vy = 0; }
  at.vx += ((tx - at.x) * k - at.vx * damp) * dt; at.vy += ((ty - at.y) * k - at.vy * damp) * dt;
  at.x += at.vx * dt; at.y += at.vy * dt;
  if (mode === 'fly' || mode === 'free') for (const [q, v, hi] of [['x', 'vx', W - m], ['y', 'vy', H - m]]) if (at[q] < m || at[q] > hi) {
    at[q] = clamp(at[q], m, hi); if (Math.abs(at[v]) > 260) { SOUND.bonk(); squashV += 14; if (mode === 'free' && Math.abs(at[v]) > 900) feel('dizzy', 1700); } at[v] *= -.72;
  }
  const speed = Math.hypot(at.vx, at.vy);
  if (engine) { engine.o.frequency.setTargetAtTime(150 + speed * .42, audio.currentTime, .03); }

  // tilt, squash and spin follow the movement
  const lean = clamp(at.vx * .035, -34, 34) + (mood === 'confused' ? 15 : mood === 'sleep' ? 9 : 0);
  turnV += ((lean - turn) * 130 - turnV * 13) * dt; turn += turnV * dt;
  squashV += (-squash * 320 - squashV * 13) * dt; squash += squashV * dt;
  spin = still ? spinTo : spin + (spinTo - spin) * (1 - Math.exp(-7 * dt));
  const shake = mood === 'mad' && !still ? Math.sin(now / 16) * 2.4 : 0, stretch = still ? 0 : clamp(speed / 9000, 0, .16);
  bot.style.transform = `translate3d(${at.x + shake}px, ${at.y}px, 0) rotate(${turn + (mood === 'dizzy' && !still ? Math.sin(now / 130) * 13 : 0)}deg) rotateY(${spin % 360}deg) scale(${1 + clamp(squash, -.3, .3) - stretch * .5}, ${1 - clamp(squash, -.3, .3) + stretch})`;

  // hands trail behind, wave, hold his head or scratch it
  const beat = still ? 0 : now;
  hands.forEach(h => {
    let hx = 60 + h.side * 54, hy = 88 + Math.sin(beat / 420 + h.side) * 2.500;
    if (mood === 'happy') { hy = 60 + Math.sin(beat / 90 + h.side) * 6; hx = 60 + h.side * 60; }
    if (mood === 'mad') { hy = 66 + Math.sin(beat / 45 + h.side * 2) * 7; }
    if (mood === 'dizzy' || mood === 'wow') { hy = 74; hx = 60 + h.side * 47; }
    if (mood === 'cross') { hx = 60 + h.side * 13; hy = 97; }
    if (mood === 'think' && h.side > 0) { hx = 74; hy = 86; }
    if (mood === 'confused' && h.side > 0) { hx = 98 + Math.sin(beat / 80) * 4; hy = 26; }
    if (now < wave && h.side > 0) { hx = 118 + Math.sin(beat / 85) * 7; hy = 44; }
    h.vx += ((hx - at.vx * .018 - h.x) * 190 - h.vx * 15) * dt; h.vy += ((hy - at.vy * .018 - h.y) * 190 - h.vy * 15) * dt; h.x += h.vx * dt; h.y += h.vy * dt;
    p[h.side < 0 ? 'hl' : 'hr'].setAttribute('transform', `translate(${h.x.toFixed(1)} ${h.y.toFixed(1)})`);
  });

  // eyes
  let gx = 0, gy = 0;
  if (now < gaze.until) ({ x: gx, y: gy } = gaze);
  else if (speed > 420) { gx = at.vx / speed; gy = at.vy / speed; }
  else if (pointer && now - pointer.t < 3500) { const dx = pointer.x - at.x, dy = pointer.y - at.y, d = Math.max(90, Math.hypot(dx, dy)); gx = dx / d; gy = dy / d; }
  if (mood === 'think') { gx = .6; gy = -.8; }
  look.x += (gx - look.x) * (1 - Math.exp(-11 * dt)); look.y += (gy - look.y) * (1 - Math.exp(-11 * dt));
  if (now > nextBlink) { blink = now + 130; nextBlink = now + (Math.random() < .2 ? 260 : rand(1800, 4800)); }
  const lids = now < blink ? .1 : 1, big = mood === 'wow' ? 1.25 : 1, odd = mood === 'confused';
  show(p.open, !['happy', 'sleep', 'dizzy'].includes(mood)); show(p.arc, mood === 'happy'); show(p.shut, mood === 'sleep'); show(p.spin, mood === 'dizzy');
  p.el.setAttribute('transform', `translate(45 55) scale(${big * (odd ? .8 : 1)} ${lids * big * (odd ? .7 : 1)})`);
  p.er.setAttribute('transform', `translate(75 55) scale(${big * (odd ? 1.2 : 1)} ${lids * big * (odd ? 1.2 : 1)})`);
  p.s1.setAttribute('transform', `translate(45 55) rotate(${now * .5 % 360})`); p.s2.setAttribute('transform', `translate(75 55) rotate(${-now * .5 % 360})`);
  p.face.setAttribute('transform', `translate(${(look.x * 9).toFixed(1)} ${(look.y * 6).toFixed(1)})`);
  const lid = LID[mood]; show(p.lids, !!lid);
  if (lid) { p.l1.setAttribute('transform', `translate(${45 + look.x * 9} ${55 + look.y * 6 + lid[0] - 4}) rotate(${lid[1]})`); p.l2.setAttribute('transform', `translate(${75 + look.x * 9} ${55 + look.y * 6 + lid[0] - 4}) rotate(${-lid[1]})`); }
  p.mouth.setAttribute('d', MOUTH[mood] || MOUTH.idle);
  const glow = mood === 'mad' ? '#ff6a5e' : '#ffe23d';
  p.face.setAttribute('fill', glow); p.face.setAttribute('stroke', glow); p.open.setAttribute('stroke', 'none');
  p.bulb.setAttribute('fill', glow); p.bulb.setAttribute('r', mood === 'think' || mood === 'mad' ? 6.500 + Math.sin(now / 90) * 2 : 6.500);
  p.ant.setAttribute('transform', `rotate(${clamp(-turnV * .06 - at.vx * .02, -30, 30).toFixed(1)} 60 26)`);
  p.heart.setAttribute('opacity', mood === 'sleep' ? .3 : .65 + Math.sin(now / 400) * .35);
  const jet = clamp(.45 + -at.vy / 900 + speed / 1500, .25, 2.1) * (still ? 1 : rand(.85, 1.15));
  p.flame.setAttribute('transform', `translate(60 110) scale(${.7 + jet * .2} ${jet}) translate(-60 -110)`);
  if (mood === 'sleep' && Math.random() < dt * .8) bit('z', '#fff', rand(18, 28), rand(15, 45), -70, 1900);

  // speech bubble stays beside him and on the screen
  if (now > quiet) talk.style.opacity = 0;
  if (now < quiet + 300) {
    const w = talk.offsetWidth, h = talk.offsetHeight, right = at.x < W / 2;
    const above = at.y - SIZE * .72 - h > 8;
    talk.style.transform = `translate(${clamp(right ? at.x - 26 : at.x - w + 26, 10, W - w - 10)}px, ${above ? at.y - SIZE * .72 - h : at.y + SIZE * .72}px)`;
  }
  requestAnimationFrame(frame);
};
requestAnimationFrame(frame);

window.rafeeq = {
  dock: (x, y) => { home.x = x; home.y = y; },
  say,
  hello: text => { wave = now + 1900; feel('happy', 1900); SOUND.hello(); say(text); },
  confused: text => { stir(); feel('confused', 3800); questions(); SOUND.huh(); setTimeout(() => mood === 'confused' && say(text), 350); },
  happy: text => { stir(); feel('happy', 2800); spinTo += 360; hop(380); confetti(); SOUND.yay(); say(text); },
  think: (text, ms = 2600) => { feel('think', ms); say(text); },
  calm: () => { feel('idle', 0); quiet = 0; },
  mute: on => { muted = on; if (on) engineOff(); try { localStorage.setItem('rafeeq-muted', on ? '1' : '0'); } catch {} },
  get muted() { return muted; },
  get state() { return { mood, mode, x: at.x, y: at.y, speed: Math.hypot(at.vx, at.vy) }; },
};
}
