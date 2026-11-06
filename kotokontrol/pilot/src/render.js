// Рендер пилота: node render.js --stills 0.5,1.2 --out DIR   или   node render.js --video out.mp4 [--fps 60]
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');

const args = process.argv.slice(2);
const opt = (k, d) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : d; };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1080, height: 1920 }, deviceScaleFactor: 1 });
  page.on('console', m => console.log('[page]', m.text()));
  page.on('pageerror', e => console.error('[pageerror]', e.message));
  await page.goto('file://' + path.join(__dirname, 'index.html') + '?norender=1');
  await page.evaluate(() => window.ready);

  if (opt('--stills')) {
    const outDir = opt('--out', '.');
    fs.mkdirSync(outDir, { recursive: true });
    const sub = parseInt(opt('--sub', '1'), 10);
    for (const ts of opt('--stills').split(',')) {
      const t = parseFloat(ts);
      const data = await page.evaluate(([t, sub]) => { window.renderAt(t, sub); return document.getElementById('out').toDataURL('image/png'); }, [t, sub]);
      const file = path.join(outDir, `still_${t.toFixed(2)}.png`);
      fs.writeFileSync(file, Buffer.from(data.split(',')[1], 'base64'));
      console.log('wrote', file);
    }
  }

  if (opt('--video')) {
    const fps = parseInt(opt('--fps', '60'), 10);
    const dur = parseFloat(opt('--dur', '15'));
    const sub = parseInt(opt('--sub', '5'), 10);
    const n = Math.round(fps * dur);
    const ff = spawn('ffmpeg', ['-y', '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'mjpeg', '-i', '-',
      '-c:v', 'libx264', '-preset', 'slow', '-crf', '17', '-pix_fmt', 'yuv420p', '-r', String(fps), '-movflags', '+faststart', opt('--video')],
      { stdio: ['pipe', 'inherit', 'inherit'] });
    const t0 = Date.now();
    for (let i = 0; i < n; i++) {
      const data = await page.evaluate(([i, sub]) => { window.renderFrame(i, sub); return document.getElementById('out').toDataURL('image/jpeg', 0.95); }, [i, sub]);
      const buf = Buffer.from(data.split(',')[1], 'base64');
      if (!ff.stdin.write(buf)) await new Promise(r => ff.stdin.once('drain', r));
      if (i % 60 === 0) console.log(`frame ${i}/${n}  ${((Date.now() - t0) / 1000).toFixed(1)}s`);
    }
    ff.stdin.end();
    await new Promise(r => ff.on('close', r));
    console.log('video done', opt('--video'), ((Date.now() - t0) / 1000).toFixed(1) + 's');
  }
  await browser.close();
})();
