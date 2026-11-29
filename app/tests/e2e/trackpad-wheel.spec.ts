import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv } from './env';

async function dispatchRealTrackpadWheel(
  page: import('@playwright/test').Page,
  loc: import('@playwright/test').Locator,
  deltaY: number,
  steps: number,
): Promise<number[]> {
  const vals: number[] = [await loc.evaluate((e) => e.scrollTop)];
  for (let i = 0; i < steps; i++) {
    await page.mouse.wheel(0, deltaY);
    await expect.poll(() => loc.evaluate((e) => e.scrollTop)).toBeGreaterThan(vals[vals.length - 1]!);
    vals.push(await loc.evaluate((e) => e.scrollTop));
  }
  return vals;
}

test('Stage 2: Trackpad fractional & mouse-wheel scrolling across all scrollable panes', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc_wheel_'));
  const videoPath = path.join(tmpDir, 'wheel_20s.mp4');
  execSync(
    `ffmpeg -y -f lavfi -i testsrc2=size=640x360:rate=30:duration=20 -f lavfi -i sine=frequency=440:duration=20 -c:v libx264 -preset ultrafast -c:a aac "${videoPath}"`,
    { stdio: 'ignore' },
  );

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv(),
  });

  const page = await electronApp.firstWindow();
  await page.setViewportSize({ width: 1040, height: 680 });
  await expect(page.locator('#chip-hw-encoder')).not.toHaveText('Checking Hardware…', { timeout: 20_000 });

  await page.locator('#src-path-input').fill(videoPath);
  await page.locator('button', { hasText: 'Load' }).click();
  await expect(page.locator('#src-video-name')).toContainText('wheel_20s.mp4', { timeout: 15_000 });

  await page.evaluate(async () => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<unknown> };
    }).vvc;
    await api.bridgeCall('debug.inject_fixture', { count: 40, duration: 600 });
  });

  const checkPaneWheel = async (sel: string): Promise<void> => {
    const loc = page.locator(sel);
    await expect(loc).toBeVisible();
    await loc.evaluate((e) => e.scrollIntoView({ block: 'center', inline: 'nearest' }));
    const box = (await loc.boundingBox())!;
    const dims = await loc.evaluate((e) => ({ sh: e.scrollHeight, ch: e.clientHeight, oh: getComputedStyle(e).overflowY }));
    expect(dims.sh, JSON.stringify({ sel, dims, box })).toBeGreaterThan(dims.ch);
    const parentBefore = await page.locator('#workspace-scroll').evaluate((e) => e.scrollTop);

    // Trackpad fractional wheel events (real Chromium mouse.wheel with fractional deltaY)
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    const vals = await dispatchRealTrackpadWheel(page, loc, 24.5, 3);
    for (let i = 1; i < vals.length; i++) {
      expect(vals[i]!).toBeGreaterThan(vals[i - 1]!);
    }

    // Large real mouse wheel
    await page.mouse.wheel(0, 240);
    await expect.poll(() => loc.evaluate((e) => e.scrollTop)).toBeGreaterThan(vals[vals.length - 1]!);

    const parentAfter = await page.locator('#workspace-scroll').evaluate((e) => e.scrollTop);
    expect(parentAfter).toBe(parentBefore);
    const bodyTop = await page.evaluate(() => document.body.scrollTop + document.documentElement.scrollTop);
    expect(bodyTop).toBe(0);
  };

  // 1. Analyze settings column
  await page.locator('button[data-ws="analyze"]').click();
  await checkPaneWheel('#analyze-left-col');

  // 2. Review clip list & inspector transcript; approve All so Export queue overflows (40 rows)
  await page.locator('button[data-ws="review"]').click();
  await expect(page.locator('.rev-clip-card').first()).toBeVisible();
  await checkPaneWheel('#rev-clip-vlist');
  await checkPaneWheel('#rev-transcript-box');
  await page.locator('.rev-cliplist-hdr .rev-bulk-row button', { hasText: 'All' }).click();

  // 3. Export settings column & queue
  await page.locator('button[data-ws="export"]').click();
  await checkPaneWheel('#export-left-col');
  await checkPaneWheel('#exp-queue-list');

  // 4. Log drawer (ensure >= 30 log lines so .vvc-log-body overflows)
  await page.locator('#btn-log-toggle').click();
  await expect(page.locator('.vvc-log-drawer')).toBeVisible();
  await page.evaluate(() => {
    const body = document.querySelector<HTMLElement>('.vvc-log-body');
    if (body && body.scrollHeight <= body.clientHeight) {
      for (let i = 0; i < 30; i++) {
        const row = document.createElement('div');
        row.className = 'vvc-log-line is-info';
        row.textContent = `[10:00:${String(i).padStart(2, '0')}] [info] Synthetic log line ${i} for scroll test`;
        body.appendChild(row);
      }
    }
  });
  await checkPaneWheel('.vvc-log-body');

  await electronApp.close();
  fs.rmSync(tmpDir, { recursive: true, force: true });
});
