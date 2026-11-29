import { test, expect, _electron as electron } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { makeCleanEnv } from './env';

test('Phase 2 text: no clipped text, medium visible, auto selected, middle-ellipsis _01.mov', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const screenshotPath = path.resolve(appDir, '..', 'docs', 'screenshots', 'p2_1040x680.png');
  fs.mkdirSync(path.dirname(screenshotPath), { recursive: true });

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv(),
  });

  const page = await electronApp.firstWindow();
  await expect(page.locator('#chip-hw-encoder')).not.toHaveText('Checking Hardware…', { timeout: 20_000 });
  await page.evaluate(() => {
    window.location.hash = '#/kitchen-sink';
  });
  await expect(page.locator('.vvc-segmented')).toHaveCount(2, { timeout: 15_000 });

  for (const vp of [
    { width: 1040, height: 680 },
    { width: 1440, height: 900 },
    { width: 1920, height: 1080 },
  ]) {
    await page.setViewportSize(vp);
    await expect.poll(() => page.evaluate(() => window.innerWidth)).toBe(vp.width);

    if (vp.width === 1040) {
      await page.screenshot({ path: screenshotPath });
    }

    // Verify "medium" is fully visible in Whisper segmented control
    const mediumBtn = page.locator('.vvc-seg-btn', { hasText: 'medium' });
    await expect(mediumBtn).toBeVisible();
    const medBox = await mediumBtn.boundingBox();
    expect(medBox).not.toBeNull();
    expect(medBox!.width).toBeGreaterThan(45);

    // Verify Language has "auto" selected (D5)
    const autoBtn = page.locator('.vvc-seg-btn.is-selected', { hasText: 'auto' });
    await expect(autoBtn).toBeVisible();

    // Verify 90-char filename shows middle-ellipsis keeping _01.mov and full title tooltip
    const ell = page.locator('.vvc-middle-ellipsis').first();
    const ellText = await ell.innerText();
    const ellTitle = await ell.getAttribute('title');
    expect(ellText.endsWith('_01.mov')).toBe(true);
    expect(ellText).toContain('…');
    expect(ellTitle?.length).toBeGreaterThan(80);

    // Verify no unexpected horizontal overflow on buttons/chips/cards
    const overflows = await page.evaluate(() => {
      const bad: string[] = [];
      document.querySelectorAll<HTMLElement>('.btn, .vvc-seg-btn, .vvc-preset-chip, .vvc-card-title').forEach((el) => {
        if (el.scrollWidth > el.clientWidth + 2) {
          const style = getComputedStyle(el);
          if (style.textOverflow !== 'ellipsis' || !el.getAttribute('title')) {
            bad.push(`${el.className}:${el.textContent?.trim()}`);
          }
        }
      });
      return bad;
    });
    expect(overflows).toEqual([]);
  }

  await electronApp.close();
});
