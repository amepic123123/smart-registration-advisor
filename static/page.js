// Connects Rafeeq to what happens on the page.
// An element with role=alert confuses him. <p data-rafeeq="happy">text</p> makes him celebrate.
{
const $ = selector => document.querySelector(selector), short = el => el.textContent.trim().slice(0, 70);
const sound = $('#sound'), label = () => sound.setAttribute('aria-pressed', !rafeeq.muted);
sound.hidden = false; label();
sound.onclick = () => { rafeeq.mute(!rafeeq.muted); label(); };
if (!document.body.classList.contains('home')) {
  // He stands beside the heading of a form, and moves away from the field being filled in.
  const x = () => innerWidth > innerHeight ? .05 : .13, form = $('.panel'), low = innerWidth > innerHeight ? .87 : .93;
  rafeeq.dock(x(), form ? .2 : low);
  addEventListener('focusin', e => {
    if (!e.target.matches('input, select, textarea')) return;
    const box = e.target.getBoundingClientRect();
    rafeeq.dock(x(), box.top + box.height / 2 < innerHeight * .5 ? low : .2);
  });
}
const bad = $('[role=alert]'), good = $('[data-rafeeq=happy]');
if (bad || good) setTimeout(() => bad ? rafeeq.confused(short(bad)) : rafeeq.happy(short(good)), 700);
let sent = 0;
document.addEventListener('submit', e => {
  if (Date.now() - sent < 8000) return e.preventDefault(); // a double tap must not send the form twice
  sent = Date.now();
  e.submitter?.setAttribute('aria-busy', 'true');
  if (!e.target.closest('nav')) rafeeq.think('لحظة...', 20000);
});
// A link to something inside a closed list opens the list first.
const reveal = (id = '') => { const el = document.getElementById(id); el?.closest('[role=tabpanel]')?.show(); el?.closest('details')?.setAttribute('open', ''); };
document.addEventListener('click', e => reveal(e.target.closest('a[href^="#"]')?.hash.slice(1)));
// Sections with data-tab become tabs, so only one is on the screen. Without this script they are listed under each other.
document.querySelectorAll('.tabs').forEach(box => {
  const panes = [...box.children].filter(pane => pane.dataset.tab), bar = document.createElement('div');
  if (panes.length < 2) return;
  const show = i => panes.forEach((pane, n) => { pane.hidden = n !== i; bar.children[n].ariaSelected = n === i; bar.children[n].tabIndex = n === i ? 0 : -1; });
  bar.className = 'tabbar'; bar.setAttribute('role', 'tablist');
  panes.forEach((pane, i) => {
    const tab = document.createElement('button');
    Object.assign(tab, {type: 'button', role: 'tab', textContent: pane.dataset.tab, onclick: () => show(i)});
    bar.append(tab);
    pane.setAttribute('role', 'tabpanel'); pane.ariaLabel = pane.dataset.tab; pane.show = () => show(i);
  });
  bar.onkeydown = e => {
    const step = {ArrowLeft: 1, ArrowRight: -1}[e.key], next = step && (panes.findIndex(pane => !pane.hidden) + step + panes.length) % panes.length;
    if (step) { show(next); bar.children[next].focus(); }
  };
  box.prepend(bar); box.classList.add('on'); show(Math.max(0, panes.findIndex(pane => 'open' in pane.dataset)));
});
reveal(location.hash.slice(1));
// Ready examples are added to what the student wrote.
document.querySelectorAll('[data-fill]').forEach(chip => {
  chip.parentElement.hidden = false;
  chip.onclick = () => { const box = $('textarea'); box.value += (box.value.trim() ? '، ' : '') + chip.dataset.fill; chip.disabled = true; };
});
const none = $('[data-untick]');
if (none) {
  none.hidden = false;
  none.onclick = () => document.querySelectorAll('.studying input').forEach(box => { box.checked = false; });
}
// The difficulty meter rebuilds the schedules as soon as the student lets go of it.
const level = $('#level');
if (level) {
  level.form.querySelector('button').hidden = true;
  level.oninput = () => { level.form.querySelector('output').textContent = level.value + ' من 5'; };
  level.onchange = () => level.form.requestSubmit();
}
addEventListener('pageshow', e => { sent = 0; $('[aria-busy]')?.removeAttribute('aria-busy'); if (e.persisted) rafeeq.calm(); });
}
