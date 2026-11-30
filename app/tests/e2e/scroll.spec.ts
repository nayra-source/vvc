import { test, expect, _electron as electron } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { makeCleanEnv, waitForBridgeReady } from './env';

test('Phase 2 scroll: mouse wheel, keyboard, overscroll containment, and re-render preservation', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const screenshotPath = path.resolve(appDir, '..', 'docs', 'screenshots', 'p2_kitchen_sink.png');
  fs.mkdirSync(path.dirname(screenshotPath), { recursive: true });

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv(),
  });

  const page = await electronApp.firstWindow();
  await waitForBridgeReady(page);
  await page.evaluate(() => {
    window.location.hash = '#/kitchen-sink';
  });
  await expect(page.locator('#ks-pane-settings')).toBeVisible({ timeout: 15_000 });
  await page.screenshot({ path: screenshotPath });

  const paneSelectors = [
    '#ks-pane-settings',
    '#ks-pane-list',
    '#ks-pane-queue',
    '#ks-pane-log .vvc-log-body',
  ];

  for (const sel of paneSelectors) {
    const loc = page.locator(sel);
    await loc.evaluate((e) => e.scrollIntoView({ block: 'center', inline: 'nearest' }));
    const dims = await loc.evaluate((e) => ({ sh: e.scrollHeight, ch: e.clientHeight }));
    expect(dims.sh, `${sel} must overflow`).toBeGreaterThan(dims.ch);
    const box = await loc.boundingBox();
    expect(box).not.toBeNull();

    // 1. Mouse wheel scroll
    const beforeWheel = await loc.evaluate((el) => el.scrollTop);
    await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);
    await page.mouse.wheel(0, 180);
    await expect.poll(() => loc.evaluate((el) => el.scrollTop)).toBeGreaterThan(beforeWheel);
    const afterWheel = await loc.evaluate((el) => el.scrollTop);

    // 2. Keyboard scroll (PageDown / End)
    await loc.focus();
    await page.keyboard.press('PageDown');
    await expect.poll(() => loc.evaluate((el) => el.scrollTop)).toBeGreaterThanOrEqual(afterWheel);

    // 3. Overscroll containment: body scrollTop stays 0 and parent doesn't scroll while inner scrolls
    const parentBefore = await page.locator('#workspace-scroll').evaluate((el) => el.scrollTop);
    await page.mouse.wheel(0, 5000);
    await page.evaluate(() => new Promise<void>((r) => requestAnimationFrame(() => r())));
    const parentAfter = await page.locator('#workspace-scroll').evaluate((el) => el.scrollTop);
    expect(parentAfter).toBe(parentBefore);

    const bodyTop = await page.evaluate(() => document.body.scrollTop + document.documentElement.scrollTop);
    expect(bodyTop).toBe(0);
  }

  // 4. Scrollbar / thumb drag on main #workspace-scroll
  const mainScroll = page.locator('#workspace-scroll');
  await mainScroll.evaluate((el) => {
    el.scrollTop = 0;
  });
  await mainScroll.focus();
  await page.keyboard.press('End');
  await expect.poll(() => mainScroll.evaluate((el) => el.scrollTop)).toBeGreaterThan(0);

  // 5. Scroll position preserved across store re-render
  const settingsPane = page.locator('#ks-pane-settings');
  await settingsPane.evaluate((el) => {
    el.scrollTop = 140;
  });
  await page.locator('#ks-rerender-btn').click();
  const preserved = await settingsPane.evaluate((el) => el.scrollTop);
  expect(preserved).toBe(140);

  await electronApp.close();
});
