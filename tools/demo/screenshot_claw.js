/**
 * Capture fresh screenshots of all key CLAW UI states.
 * Loads existing sessions to show chat/tools/memory — no model inference needed.
 *
 * Usage: node tools/demo/screenshot_claw.js
 */

const { chromium } = require('/mnt/workingdir/piaic_projects/claw/mcp-desktop-app/node_modules/playwright-core');
const path = require('path');
const fs = require('fs');

const URL = 'http://localhost:8787/';
const OUT = path.resolve(__dirname, '../../docs/screenshots');
const VW = 1440, VH = 900;

fs.mkdirSync(OUT, { recursive: true });

async function shot(page, name) {
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/${name}`, fullPage: false });
  console.log(`✓ ${name}`);
}

(async () => {
  const browser = await chromium.launch({
    executablePath: '/home/uzma/.cache/ms-playwright/chromium-1112/chrome-linux/chrome',
    headless: true,
    args: ['--no-sandbox', '--disable-setuid-sandbox'],
  });
  const context = await browser.newContext({ viewport: { width: VW, height: VH } });
  const page = await context.newPage();

  // ── 1. Main UI — idle, sessions in sidebar ────────────────────────────────
  await page.goto(URL, { waitUntil: 'networkidle', timeout: 30000 });
  await page.waitForFunction(
    () => document.querySelector('#dLlm')?.className.includes('on'),
    { timeout: 60000 }
  );
  await shot(page, 'claw-main.png');

  // ── 2. Load the first session (has real tool calls from earlier runs) ──────
  const firstSession = page.locator('#sessions .item').first();
  if (await firstSession.count()) {
    await firstSession.click();
    await page.waitForFunction(
      () => document.querySelectorAll('#feed .msg').length > 0,
      { timeout: 15000 }
    );
    await page.waitForTimeout(500);
    await shot(page, 'claw-chat.png');

    // scroll to bottom to show tool call blocks
    await page.evaluate(() => { document.querySelector('#feed').scrollTop = 1e7; });
    await shot(page, 'claw-tool-calls.png');

    // scroll back to top
    await page.evaluate(() => { document.querySelector('#feed').scrollTop = 0; });
    await page.waitForTimeout(400);
  }

  // ── 3. Sessions list ───────────────────────────────────────────────────────
  // Click elsewhere to deselect, show full sessions list
  await shot(page, 'claw-sessions.png');

  // ── 4. Memory panel — scroll right sidebar to memory section ──────────────
  await page.evaluate(() => {
    const right = document.querySelector('.right') || document.querySelector('aside');
    if (right) right.scrollTop = 0; // memory is at top-right
  });
  await shot(page, 'claw-memory.png');

  // ── 5. Skills section — scroll right sidebar down to skills ───────────────
  await page.evaluate(() => {
    const skills = document.querySelector('#skills');
    if (skills) skills.scrollIntoView({ behavior: 'instant' });
  });
  await shot(page, 'claw-skills.png');

  // ── 6. Tools section — scroll right sidebar to tools ──────────────────────
  await page.evaluate(() => {
    const tools = document.querySelector('#tools');
    if (tools) tools.scrollIntoView({ behavior: 'instant' });
    else {
      const right = document.querySelector('.right') || document.querySelector('aside');
      if (right) right.scrollTop = right.scrollHeight;
    }
  });
  await shot(page, 'claw-tools.png');

  // ── 7. New session / empty input state ────────────────────────────────────
  const newBtn = page.locator('button', { hasText: '+ new' });
  if (await newBtn.count()) {
    await newBtn.click();
    await page.waitForTimeout(500);
    await shot(page, 'claw-new-session.png');
  }

  // ── 8. Find a session with a shell approval modal in the feed ─────────────
  // Load session that asked to run_shell (search by text in session list)
  const shellSession = page.locator('#sessions .item', { hasText: 'shell' }).first();
  if (await shellSession.count()) {
    await shellSession.click();
    await page.waitForFunction(
      () => document.querySelectorAll('#feed .msg').length > 0,
      { timeout: 10000 }
    );
    await page.evaluate(() => { document.querySelector('#feed').scrollTop = 1e7; });
    await shot(page, 'claw-approval.png');
  }

  await browser.close();
  console.log('\nAll CLAW screenshots saved to', OUT);
  console.log('Files:', fs.readdirSync(OUT).filter(f => f.startsWith('claw-')).join(', '));
})();
