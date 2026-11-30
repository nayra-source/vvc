import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv, openSourceTab, waitForBridgeReady } from './env';

test('Stage 2: Visual regression baselines at 1440x900 and 1040x680', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const tmpDir = path.join(os.tmpdir(), 'vvc_visual_fixture');
  fs.rmSync(tmpDir, { recursive: true, force: true });
  fs.mkdirSync(tmpDir, { recursive: true });
  const videoPath = path.join(tmpDir, 'vis_20s.mp4');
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
  await waitForBridgeReady(page);

  await page.evaluate(async (dir: string) => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<unknown> };
    }).vvc;
    await api.bridgeCall('settings.set', {
      settings: {
        analysis: { min_duration: 15, max_duration: 30, top_n: 10, min_score: 60, whisper_model: 'medium', language: null },
        export: { output_dir: dir, ext: 'mp4', quality: 1, aspect: '9:16', fit: 'Crop to fill' },
        recent_videos: [],
      },
    });
    await api.bridgeCall('cache.clear');
  }, tmpDir);

  await openSourceTab(page);
  await page.locator('#src-path-input').fill(videoPath);
  await page.locator('button', { hasText: 'Load' }).click();
  await expect(page.locator('#src-video-name')).toContainText('vis_20s.mp4', { timeout: 15_000 });
  await page.evaluate(async (dir) => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<Record<string, unknown>> };
    }).vvc;
    const s = await api.bridgeCall('settings.get');
    const exp = (s.export as Record<string, unknown>) ?? {};
    exp.output_dir = dir;
    await api.bridgeCall('settings.set', { settings: { ...s, export: exp } });
  }, tmpDir);

  await page.evaluate(async () => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<unknown> };
    }).vvc;
    await api.bridgeCall('debug.inject_fixture', { count: 12, duration: 120 });
  });
  await expect(page.locator('button[data-ws="export"]')).toBeEnabled({ timeout: 10_000 });

  for (const vp of [
    { name: '1440x900', width: 1440, height: 900 },
    { name: '1040x680', width: 1040, height: 680 },
  ]) {
    await page.setViewportSize({ width: vp.width, height: vp.height });

    await page.locator('button[data-ws="source"]').click();
    await expect(page.locator('#src-video-name')).toBeVisible();
    await page.mouse.move(0, 0);
    await page.evaluate(() => {
      (document.activeElement as HTMLElement | null)?.blur();
      const ws = document.getElementById('workspace-scroll');
      if (ws) ws.scrollTop = 0;
    });
    await page.waitForLoadState('networkidle');
    await page.evaluate(() => document.fonts.ready);
    await expect(page).toHaveScreenshot(`source-${vp.name}.png`, {
      maxDiffPixelRatio: 0.002,
      mask: [page.locator('#src-disk-space'), page.locator('#src-disk-readout'), page.locator('.vvc-toast-host'), page.locator('#chip-hw-encoder'), page.locator('#chip-hw-whisper')],
    });

    await page.locator('button[data-ws="analyze"]').click();
    await expect(page.locator('#an-find-btn')).toBeVisible();
    await page.mouse.move(0, 0);
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.waitForLoadState('networkidle');
    await page.evaluate(() => document.fonts.ready);
    await expect(page).toHaveScreenshot(`analyze-idle-${vp.name}.png`, {
      maxDiffPixelRatio: 0.002,
      mask: [page.locator('.vvc-toast-host'), page.locator('#chip-hw-encoder'), page.locator('#chip-hw-whisper')],
    });

    await page.locator('button[data-ws="review"]').click();
    await expect(page.locator('#rev-preview-canvas')).toBeVisible();
    await page.mouse.move(0, 0);
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.waitForLoadState('networkidle');
    await page.evaluate(() => document.fonts.ready);
    await expect(page).toHaveScreenshot(`review-${vp.name}.png`, {
      maxDiffPixelRatio: 0.002,
      mask: [page.locator('.vvc-toast-host'), page.locator('#rev-preview-canvas'), page.locator('#chip-hw-encoder'), page.locator('#chip-hw-whisper')],
    });

    await page.locator('button[data-ws="export"]').click();
    await expect(page.locator('#exp-start-btn')).toBeVisible();
    await page.mouse.move(0, 0);
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.waitForLoadState('networkidle');
    await page.evaluate(() => document.fonts.ready);
    await expect(page).toHaveScreenshot(`export-idle-${vp.name}.png`, {
      maxDiffPixelRatio: 0.002,
      mask: [page.locator('.exp-preview-strip'), page.locator('.vvc-toast-host'), page.locator('#chip-hw-encoder'), page.locator('#chip-hw-whisper')],
    });
  }

  await electronApp.close();
  fs.rmSync(tmpDir, { recursive: true, force: true });
});
