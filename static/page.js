// Connects Rafeeq to what happens on the page.
// An element with role=alert confuses him. <p data-rafeeq="happy">text</p> makes him celebrate.
{
const $ = selector => document.querySelector(selector), short = el => el.textContent.trim().slice(0, 70);
const sound = $('#sound'), label = () => sound.setAttribute('aria-pressed', !rafeeq.muted);
sound.hidden = false; label();
sound.onclick = () => { rafeeq.mute(!rafeeq.muted); label(); };
if (!document.body.classList.contains('home')) {
  // He stands beside the heading of a form, and moves away from the field being filled in.
  const x = () => innerWidth > innerHeight ? .05 : .13, form = $('.panel');
  rafeeq.dock(x(), form ? .2 : .87);
  addEventListener('focusin', e => {
    if (!e.target.matches('input, select, textarea')) return;
    const box = e.target.getBoundingClientRect();
    rafeeq.dock(x(), box.top + box.height / 2 < innerHeight * .5 ? .87 : .2);
  });
}
const bad = $('[role=alert]'), good = $('[data-rafeeq=happy]');
if (bad || good) setTimeout(() => bad ? rafeeq.confused(short(bad)) : rafeeq.happy(short(good)), 700);
let sent = 0;
document.addEventListener('submit', e => {
  if (Date.now() - sent < 8000) return e.preventDefault(); // a double tap must not send the form twice
  sent = Date.now();
  if (!e.target.closest('nav')) rafeeq.think('لحظة...', 20000);
});
addEventListener('pageshow', e => { sent = 0; if (e.persisted) rafeeq.calm(); });
}
