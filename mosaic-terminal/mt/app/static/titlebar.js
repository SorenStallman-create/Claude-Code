// Slim title bar for the frameless Windows pywebview window. No-op in browsers, Mac and Linux.
const isWin = /Windows/i.test(navigator.userAgent);
function init() {
  const bar = document.getElementById('tbar');
  const api = () => window.pywebview && window.pywebview.api;
  if (!bar || !isWin || !window.pywebview) return;
  document.body.classList.add('frameless');
  bar.hidden = false;
  bar.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-w]');
    if (!b || !api()) return;
    const f = { min: 'minimize', max: 'toggle_maximize', close: 'close' }[b.dataset.w];
    if (f && api()[f]) api()[f]();
  });
}
// window.pywebview is injected asynchronously; wait for its ready event if needed
if (window.pywebview) init();
else window.addEventListener('pywebviewready', init, { once: true });
