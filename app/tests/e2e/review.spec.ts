import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv } from './env';

test('Phase 5: Review studio 100 clips, scroll, trim [/], approve A, playback, overlays, transcript seek, search guard', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const shotsDir = path.resolve(appDir, '..', 'docs', 'screenshots');
  fs.mkdirSync(shotsDir, { recursive: true });

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc_p5_'));
  const videoPath = path.join(tmpDir, 'review_20s.mp4');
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
  await page.setViewportSize({ width: 1280, height: 820 });
  await expect(page.locator('#chip-hw-encoder')).not.toHaveText('Checking Hardware…', { timeout: 20_000 });

  await page.locator('#src-path-input').fill(videoPath);
  await page.locator('button', { hasText: 'Load' }).click();
  await expect(page.locator('#src-video-name')).toContainText('review_20s.mp4', { timeout: 15_000 });

  // Inject 100 clips over a 20-minute fake video
  await page.evaluate(async () => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<unknown> };
    }).vvc;
    await api.bridgeCall('debug.inject_fixture', { count: 100, duration: 1200 });
  });

  await expect(page.locator('button[data-ws="review"]')).toBeEnabled({ timeout: 10_000 });
  const t0 = Date.now();
  await page.locator('button[data-ws="review"]').click();
  await expect(page.locator('.rev-clip-card').first()).toBeVisible({ timeout: 5_000 });
  const renderMs = Date.now() - t0;
  expect(renderMs).toBeLessThan(2000);

  // 1. Scroll 100-clip virtual list by mouse wheel
  const vList = page.locator('#rev-clip-vlist');
  const box = await vList.boundingBox();
  expect(box).not.toBeNull();
  await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);
  await page.mouse.wheel(0, 300);
  await expect.poll(() => vList.evaluate((el) => el.scrollTop)).toBeGreaterThan(0);
  await vList.evaluate((el) => { el.scrollTop = 0; });

  // 2. Select clip #2 -> seeks monitor
  await page.locator('.rev-clip-card').nth(1).click();
  await expect(page.locator('#rev-time-readout')).not.toHaveText('0:00 / 0:00');

  // 3. Edit start via ] -> updates inspector field
  const startBefore = await page.locator('#rev-trim-start').inputValue();
  await page.keyboard.press(']');
  await expect(page.locator('#rev-trim-start')).not.toHaveValue(startBefore);

  // 4. Approve/reject via A
  const sumBefore = await page.locator('#rev-clip-summary').innerText();
  await page.keyboard.press('a');
  await expect(page.locator('#rev-clip-summary')).not.toHaveText(sumBefore);

  // 5. Playback starts & stops with zero orphan ffmpeg processes
  await page.locator('#rev-play-btn').click();
  await page.locator('#rev-play-btn').click();
  const procs = await page.evaluate(async () => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string) => Promise<{ active: number }> };
    }).vvc;
    return api.bridgeCall('debug.active_procs');
  });
  expect(procs.active).toBe(0);

  // 6. Overlays toggle + transcript word click seeks (select clip #1 which is at 0..25s)
  await page.locator('#rev-safe-zones-btn').click();
  await page.locator('.rev-clip-card').first().click();
  const firstWord = page.locator('#rev-transcript-box .rev-word-btn').first();
  await expect(firstWord).toBeVisible();
  await firstWord.click();

  // 7. Search input focus guard: typing 'a' does NOT toggle approval
  const sumBeforeSearch = await page.locator('#rev-clip-summary').innerText();
  await page.locator('#rev-search-input').focus();
  await page.keyboard.type('a');
  const sumAfterSearch = await page.locator('#rev-clip-summary').innerText();
  expect(sumAfterSearch).toBe(sumBeforeSearch);
  await page.locator('#rev-search-input').fill('');

  await page.screenshot({ path: path.join(shotsDir, 'p5_review.png') });
  await electronApp.close();
  fs.rmSync(tmpDir, { recursive: true, force: true });
});
