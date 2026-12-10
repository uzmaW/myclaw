/**
 * Record a walkthrough video of the Stockroom production UI.
 * Visits all key pages with scene labels, records a WebM, then polishes to MP4.
 *
 * Usage: node tools/demo/record_stockroom.js
 */

const { chromium } = require('/mnt/workingdir/piaic_projects/claw/mcp-desktop-app/node_modules/playwright-core');
const { execSync } = require('child_process');
const path = require('path');
const fs = require('fs');

const BASE = 'https://stockroom-sales.meenathemes.workers.dev';
const AUTH_BASE = 'https://stockroom-auth.meenathemes.workers.dev';
const ROOT = path.resolve(__dirname, '../..');
const RAW_DIR = path.join(ROOT, 'tmp', 'stockroom_raw');
const OUT_MP4 = path.join(ROOT, 'tmp', 'stockroom_demo.mp4');
const VW = 1440, VH = 900;

const LABEL_CSS = `
.scene-label{position:fixed;left:28px;bottom:28px;z-index:9999;padding:14px 22px;
 border-radius:12px;background:rgba(12,16,28,.92);border:1px solid rgba(120,150,255,.35);
 color:#e8ecff;font:500 22px/1.35 ui-sans-serif,system-ui,sans-serif;letter-spacing:.2px;
 box-shadow:0 12px 40px rgba(0,0,0,.45);opacity:0;transition:opacity .6s ease}
.scene-label.on{opacity:1}
`;

async function injectLabel(page, text) {
  await page.evaluate(([txt, css]) => {
    let s = document.getElementById('demo-label-style');
    if (!s) { s = document.createElement('style'); s.id = 'demo-label-style'; s.textContent = css; document.head.appendChild(s); }
    let d = document.getElementById('demo-label');
    if (!d) { d = document.createElement('div'); d.id = 'demo-label'; d.className = 'scene-label'; document.body.appendChild(d); }
    d.textContent = txt; d.classList.remove('on');
    requestAnimationFrame(() => requestAnimationFrame(() => d.classList.add('on')));
  }, [text, LABEL_CSS]);
}

async function hideLabel(page) {
  await page.evaluate(() => document.getElementById('demo-label')?.classList.remove('on'));
  await page.waitForTimeout(600);
}

async function scene(page, label, url, holdMs = 4000) {
  console.log(`  scene: ${label}`);
  await page.goto(url, { waitUntil: 'networkidle', timeout: 20000 });
  await page.waitForTimeout(800);
  await injectLabel(page, label);
  await page.waitForTimeout(holdMs);
  // scroll to bottom if page is taller than viewport
  await page.evaluate(() => window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' }));
  await page.waitForTimeout(1500);
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'smooth' }));
  await page.waitForTimeout(1500);
  await hideLabel(page);
}

(async () => {
  // Clean and recreate raw dir
  if (fs.existsSync(RAW_DIR)) fs.rmSync(RAW_DIR, { recursive: true });
  fs.mkdirSync(RAW_DIR, { recursive: true });

  const browser = await chromium.launch({
    executablePath: '/home/uzma/.cache/ms-playwright/chromium-1112/chrome-linux/chrome',
    headless: true,
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'],
  });

  const context = await browser.newContext({
    viewport: { width: VW, height: VH },
    recordVideo: { dir: RAW_DIR, size: { width: VW, height: VH } },
  });

  const page = await context.newPage();

  // Scene 1: Service root — health check
  await scene(page, '1 · Stockroom — live on Cloudflare Workers', `${BASE}/`, 4000);

  // Scene 2: OAuth protected resource metadata
  await scene(page, '2 · OAuth 2.1 protected resource metadata', `${BASE}/.well-known/oauth-protected-resource`, 4000);

  // Scene 3: Dashboard / MCP App Host
  await scene(page, '3 · MCP App Host dashboard — OAuth 2.1 + PKCE sign-in', `${BASE}/ui/dashboard`, 5000);

  // Scene 4: Scroll through the dashboard page to show all buttons
  await injectLabel(page, '4 · Sign in → get_dashboard → Upgrade to Pro / Team');
  await page.waitForTimeout(4000);
  await hideLabel(page);

  // Scene 5: Widget standalone
  await scene(page, '5 · Dashboard widget (iframe-embeddable MCP App)', `${BASE}/ui/widget/dashboard`, 4000);

  // Scene 6: Stripe success
  await scene(page, '6 · Stripe checkout complete', `${BASE}/success`, 3500);

  // Scene 7: Stripe cancel
  await scene(page, '7 · Stripe checkout canceled', `${BASE}/cancel`, 3500);

  // Scene 8: Auth server
  await scene(page, '8 · Auth server (Better Auth + OAuth 2.0)', `${AUTH_BASE}/`, 3500);

  // Closing hold
  await injectLabel(page, 'Stockroom — multi-tenant SaaS MCP on Cloudflare Workers');
  await page.waitForTimeout(4000);
  await hideLabel(page);
  await page.waitForTimeout(1000);

  await context.close();
  await browser.close();

  // Find the recorded WebM
  const webms = fs.readdirSync(RAW_DIR).filter(f => f.endsWith('.webm'));
  if (!webms.length) { console.error('No WebM recorded'); process.exit(1); }
  const webm = path.join(RAW_DIR, webms[0]);
  console.log(`Recorded: ${webm}`);

  // Polish to MP4
  console.log('Encoding MP4…');
  execSync(
    `ffmpeg -y -loglevel error -i "${webm}" -vf "fps=25,format=yuv420p" -c:v libx264 -preset faster -crf 21 -movflags +faststart "${OUT_MP4}"`,
    { stdio: 'inherit' }
  );

  // Print duration
  const dur = execSync(
    `ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "${OUT_MP4}"`,
    { encoding: 'utf8' }
  ).trim();
  const size = (fs.statSync(OUT_MP4).size / 1024 / 1024).toFixed(1);
  console.log(`Done: ${OUT_MP4}  (${parseFloat(dur).toFixed(0)}s, ${size} MB)`);
})();
