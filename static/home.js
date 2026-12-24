// Live example on the home page: solves a tiny made-up timetable again on every tap.
const FIRST = 480, STT = [0, 2, 4], ST = [0, 2], MW = [1, 3];
const at = (days, start, length) => days.map(day => ({ day, start, end: start + length }));
const COURSES = [ // each course lists its sections, first choice first
  [at(STT, 480, 60), at(MW, 570, 90)],
  [at(STT, 600, 60), at(ST, 750, 90)],
  [at(MW, 660, 90), at(STT, 540, 60)],
  [at(ST, 540, 90), at(STT, 660, 60)],
  [at(MW, 480, 90), at(MW, 780, 90)],
];
const clash = (a, b) => a.some(x => b.some(y => x.day === y.day && x.start < y.end && y.start < x.end));

function solve(count, allowed, chosen = []) {
  if (chosen.length === count) return chosen;
  for (const section of COURSES[chosen.length]) {
    if (!allowed(section) || chosen.some(other => clash(other, section))) continue;
    const found = solve(count, allowed, [...chosen, section]);
    if (found) return found;
  }
  return null;
}

const $ = id => document.getElementById(id);
const week = document.querySelector(".week");
const calm = matchMedia("(prefers-reduced-motion: reduce)");

function draw() {
  const on = id => $(id).checked;
  const early = on("early"), thursday = on("thursday"), count = on("hours") ? 5 : 4;
  const plan = solve(count, s => s.every(m => !(early && m.start < 540) && !(thursday && m.day === 4)));
  const wanted = new Map(plan.flatMap((s, c) => s.map((m, i) => [`${c}-${i}`, m])));
  const old = new Map([...week.querySelectorAll(".lecture")].map(el => [el.dataset.id, [el, el.getBoundingClientRect()]]));
  for (const [id, [el]] of old) if (!wanted.has(id)) el.remove();
  for (const [id, m] of wanted) {
    const el = old.get(id)?.[0] ?? document.createElement("div");
    if (!old.has(id)) {
      el.className = "lecture";
      el.dataset.id = id;
      el.append(`مادة ${"أبجده"[id[0]]}`, document.createElement("time"));
      week.append(el);
    }
    el.lastElementChild.textContent = `${Math.floor(m.start / 60)}:${String(m.start % 60).padStart(2, "0")}`;
    el.style.gridColumn = m.day + 2;
    el.style.gridRow = `${(m.start - FIRST) / 30 + 2} / ${(m.end - FIRST) / 30 + 2}`;
  }
  if (!calm.matches) for (const [id, [el, was]] of old) {
    if (!wanted.has(id)) continue;
    const now = el.getBoundingClientRect(), x = was.left - now.left, y = was.top - now.top;
    if (x || y) el.animate([{ transform: `translate(${x}px, ${y}px)`, zIndex: 1 }, { transform: "none", zIndex: 1 }], { duration: 420, easing: "cubic-bezier(.2, .8, .2, 1)" });
  }
  $("early-off").classList.toggle("on", early);
  $("thursday-off").classList.toggle("on", thursday);
  const total = document.createElement("b");
  total.textContent = `${count} مواد، ${count * 3} ساعة.`;
  $("result").replaceChildren(total, ` ${early ? "لا محاضرات تبدأ الساعة 8" : "محاضرات الساعة 8 مقبولة"}، ${thursday ? "والخميس فاضٍ" : "والخميس فيه دوام"}.`);
}

for (const id of ["hours", "early", "thursday"]) $(id).addEventListener("change", draw);
draw(); // browsers may restore old switch positions on reload
