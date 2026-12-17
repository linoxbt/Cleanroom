const { chromium } = require('playwright'); const path = require('path');
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1920, height: 1080 } });
  await p.goto('file://' + path.resolve(__dirname, 'web/index.html')); await p.evaluate(() => window.READY);
  await p.evaluate(() => { document.querySelector('#stage').innerHTML = `<div id=lk style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:50px;background:#04060c">
    <div id=m>${document.querySelector('#mark svg').outerHTML}</div>
    <div class=g style="font-weight:600;font-size:150px;letter-spacing:.26em;padding-left:.26em;color:#e8eef7">CLEANROOM</div>
    <div style="font:600 30px/1 I;letter-spacing:.42em;color:#9aa7bf">A DARK FACTORY · BY MIRROR LABS</div></div>`;
    const s = document.querySelector('#m svg'); s.setAttribute('width', 260); s.setAttribute('height', 260); });
  await p.screenshot({ path: 'deliverables/brand/cleanroom-lockup-1920x1080.png' });
  await p.setViewportSize({ width: 1024, height: 1024 });
  await p.evaluate(() => { document.body.style.width = '1024px'; document.body.style.height = '1024px'; document.querySelector('#stage').innerHTML = `<div style="position:absolute;inset:0;display:grid;place-items:center;background:#04060c">${document.querySelector('#m svg') ? '' : ''}</div>`; });
  await p.evaluate(() => { const svg = `<svg width="720" height="720" viewBox="0 0 120 120" style="overflow:visible"><defs><filter id="q" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="3.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs><rect x="6" y="6" width="108" height="108" rx="28" fill="none" stroke="#e8eef7" stroke-width="4.5"/><rect x="57" y="16" width="6" height="88" rx="3" fill="#5bf0c8" filter="url(#q)"/><circle cx="33" cy="60" r="10" fill="#6ea8ff"/><circle cx="87" cy="60" r="9" fill="none" stroke="#ffb547" stroke-width="4.5"/></svg>`; document.querySelector('#stage div').innerHTML = svg; });
  await p.screenshot({ path: 'deliverables/brand/cleanroom-mark-1024.png' });
  await b.close();
})();
