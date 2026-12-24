// The scroll story on the home page. The lectures are made up and named by letter.
{
const $ = id => document.getElementById(id), world = $('world');
const NAMES = ['دليل التسجيل', 'جدول الشعب', 'مواد الجامعة', 'خطتك الدراسية'];
const WIDTHS = [92, 78, 96, 64, 88, 72, 95, 58, 84, 90];
const MARKED = [2, 4, 5, 7, 8];
world.innerHTML = NAMES.map((n, s) => `<div class="sheet"><b>${n}</b>${WIDTHS.map((w, i) => `<i style="width:${(w * (7 + (i * (s + 3)) % 4)) / 10}%"></i>`).join('')}</div>`).join('')
  + `<div id="week">${['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس'].map(d => `<span>${d}</span>`).join('')}${'<u></u>'.repeat(5)}</div>`;
const sheets = [...world.querySelectorAll('.sheet')], week = $('week'), texts = [...document.querySelectorAll('.text')];
const LECTURES = [['د', 0, 540], ['د', 2, 540], ['أ', 1, 570], ['أ', 3, 570], ['ج', 1, 660], ['ج', 3, 660], ['ب', 0, 750], ['ب', 2, 750], ['ه', 1, 780], ['ه', 3, 780]];
const bits = LECTURES.map(([n, d, s], i) => { const el = document.createElement('div'); el.className = 'bit'; el.innerHTML = `مادة ${n}<br>${Math.floor(s / 60)}:${String(s % 60).padStart(2, 0)}`; world.append(el); return { el, d, s, row: MARKED[i >> 1], i }; });
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), ease = t => t < .5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;
const span = (p, a, b) => ease(clamp((p - a) / (b - a))), mix = (a, b, t) => a + (b - a) * t;
// Per sheet: where it floats at first, where it stands in the line-up. x, y in sheet widths, z in px, turns in degrees.
const wide = () => innerWidth > innerHeight;
const FLOAT = [[.62, -.78, -260, 18, -32, 10], [-.66, -.62, -160, -12, 30, -9], [.5, .1, -20, -16, -22, -8], [-.42, .2, 60, 14, 24, 7]];
const LINE = () => wide() ? [[-1.68, 0, 0], [-.56, 0, 0], [.56, 0, 0], [1.68, 0, 0]] : [[-.52, -.62, -60], [.52, -.62, -60], [-.52, .72, -60], [.52, .72, -60]];
const still = matchMedia('(prefers-reduced-motion: reduce)');
const DOCK = () => wide() ? [[.43, .8], [.5, .13], [.27, .5], [.3, .3], [.7, .17]] : [[.15, .7], [.5, .43], [.16, .7], [.84, .2], [.17, .9]];
const LINES = [r => r.hello('أهلًا، أنا رفيق!'), r => r.confused('كل هذه الملفات؟!'), r => r.think('خليني أقرأها...', 3200), r => r.think('هاي المهمة', 2600), r => r.happy('جدولك جاهز!')];
let scene = -1; const seen = new Set();
const cue = (P, ended) => {
  const at = ended ? 5 : P < .55 ? 0 : P < 1.85 ? 1 : P < 2.7 ? 2 : P < 3.9 ? 3 : 4;
  const [x, y] = at === 5 ? [wide() ? .04 : .13, .87] : DOCK()[at]; rafeeq.dock(x, y);
  if (at !== scene) { scene = at; if (LINES[at] && !seen.has(at)) { seen.add(at); setTimeout(() => LINES[at](rafeeq), at ? 150 : 900); } }
};
let P = 0, drawn = '';
const frame = now => {
  const r = $('track').getBoundingClientRect(), want = clamp(-r.top / (r.height - innerHeight)) * 5;
  P += (want - P) * (still.matches ? 1 : .13); if (Math.abs(want - P) < .0004) P = want;
  cue(P, r.bottom < innerHeight * .45);
  // Nothing to draw once the story is off the screen, or when it has not moved.
  const state = `${P} ${innerWidth} ${innerHeight}`, floating = P < 1.3 && !still.matches;
  if (r.bottom < 0 || (state === drawn && !floating)) return requestAnimationFrame(frame);
  drawn = state;
  const line = span(P, .5, 1.3), stack = span(P, 1.75, 2.5), fold = span(P, 3.6, 4.35), L = LINE(), w = sheets[0].offsetWidth, narrow = !wide();
  sheets.forEach((el, s) => {
    const f = FLOAT[s], bob = still.matches ? 0 : Math.sin(now / 1400 + s * 1.7) * (1 - line);
    let x = mix(f[0] * (narrow ? 1 : 1.25) - (narrow ? 0 : 1.15), L[s][0], line), y = mix(f[1] + bob * .05, L[s][1], line), z = mix(f[2], L[s][2], line);
    let rx = mix(f[3] + bob * 4, 0, line), ry = mix(f[4] + bob * 5, 0, line), rz = mix(f[5], 0, line);
    x = mix(x, 0, stack); y = mix(y, 0, stack) - (3 - s) * .09 * stack; z = mix(z, -(3 - s) * 70 + 40, stack);
    rx = mix(rx, 24, stack) * (1 - fold); rz = mix(rz, -8, stack) * (1 - fold); ry = mix(ry, 16, stack) * (1 - fold);
    const shrink = (narrow ? mix(1, .84, line * (1 - stack)) : 1) * mix(1, 1.18, stack);
    el.style.transform = `translate3d(${x * w}px, ${y * w}px, ${z - fold * 300}px) rotateX(${rx}deg) rotateY(${ry}deg) rotateZ(${rz}deg) scale(${shrink})`;
    el.style.opacity = 1 - span(P, 3.75, 4.1);
    [...el.querySelectorAll('i')].forEach((row, i) => row.style.setProperty('--m', s === 3 && MARKED.includes(i) ? span(P, 2.6 + i * .08, 2.95 + i * .08) : 0));
  });
  week.style.transform = `translateZ(${mix(-500, 0, fold)}px) rotateX(${mix(58, 0, fold)}deg)`; week.style.opacity = span(P, 3.65, 4.05);
  const W = week.offsetWidth, pad = W * .025, col = (W - 2 * pad - 16) / 5, top = 32 + pad + 4, rows = (W * .94 - top - pad) / 7.5;
  bits.forEach(b => {
    const t = span(P, 3.45 + b.i * .035, 4.3 + b.i * .035), h = rows * 1.5 - 3;
    const x0 = (b.d - 1.5) * w * .12, y0 = (b.row - 5) * w * .1;
    const x1 = W / 2 - pad - (b.d + .5) * col - b.d * 4, y1 = -W * .47 + top + (b.s - 480) / 60 * rows + h / 2;
    b.el.style.width = `${col}px`; b.el.style.height = `${h}px`;
    b.el.style.margin = `${-h / 2}px ${-col / 2}px`; b.el.style.left = '0'; b.el.style.marginLeft = `${-col / 2}px`;
    b.el.style.transform = `translate3d(${mix(x0, x1, t)}px, ${mix(y0, y1, t) - Math.sin(t * Math.PI) * 60}px, ${Math.sin(t * Math.PI) * 260 + 2}px) rotateY(${(1 - t) * 200}deg) scale(${mix(.35, 1, t)})`;
    b.el.style.opacity = clamp((P - 3.4 - b.i * .035) * 8);
  });
  texts.forEach((el, i) => { const a = [-1, .95, 1.95, 2.75, 4][i], z = [.45, 1.7, 2.6, 3.5, 9][i], v = clamp((P - a) * 5) * (1 - clamp((P - z) * 6)); el.style.opacity = v; el.style.visibility = v ? 'visible' : 'hidden'; el.style.transform = `translateY(${(1 - v) * 24}px)`; });
  requestAnimationFrame(frame);
};
requestAnimationFrame(frame);
}
