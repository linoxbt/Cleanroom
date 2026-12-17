// node render.js stills t1,t2,...   |   node render.js frames <from> <to> <out.mp4>   |   node render.js cues
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const path = require('path'), fs = require('fs');
(async () => {
  const [mode, a, b, out] = process.argv.slice(2);
  const browser = await chromium.launch({ args: ['--disable-gpu', '--force-color-profile=srgb', '--font-render-hinting=none'] });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
  const errs = []; page.on('pageerror', e => errs.push(String(e))); page.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
  await page.goto('file://' + path.resolve(__dirname, 'web/index.html'));
  await page.evaluate(() => window.READY);
  if (errs.length) { console.error('PAGE ERRORS', errs); process.exit(1); }
  if (mode === 'cues') {
    const data = await page.evaluate(() => ({ cues: window.CUES, rect: window.ROOM_RECT }));
    fs.writeFileSync('cues.json', JSON.stringify(data, null, 1)); console.log('cues', data.cues.length);
  } else if (mode === 'stills') {
    fs.mkdirSync('stills', { recursive: true });
    for (const t of a.split(',').map(Number)) { await page.evaluate(t => render(t), t); await page.screenshot({ path: `stills/t${t.toFixed(2)}.png` }); }
  } else {
    const fps = 30, from = +a, to = +b;
    const ff = spawn('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'mjpeg', '-i', '-',
      '-c:v', 'libx264', '-preset', 'medium', '-crf', '15', '-pix_fmt', 'yuv420p', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709', '-r', String(fps), out], { stdio: ['pipe', 'inherit', 'inherit'] });
    const t0 = Date.now();
    for (let f = from; f < to; f++) {
      await page.evaluate(t => render(t), f / fps);
      const buf = await page.screenshot({ type: 'jpeg', quality: 95 });
      if (!ff.stdin.write(buf)) await new Promise(r => ff.stdin.once('drain', r));
      if ((f - from) % 300 === 0) console.log(out, f, ((Date.now() - t0) / 1000).toFixed(0) + 's');
    }
    ff.stdin.end(); await new Promise(r => ff.on('close', r));
    if (errs.length) console.error('PAGE ERRORS', errs);
  }
  await browser.close();
})();
