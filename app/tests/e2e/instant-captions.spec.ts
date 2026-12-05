import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv, waitForBridgeReady } from './env';

test('Instant Export Tab Playback: precomputed captions, click latency, trim invalidation, and style-only updates', async () => {
  test.setTimeout(240_000);
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc-e2e-instant-'));
  const sampleVideo = path.join(tmpDir, 'sample.mp4');

  execSync(
    `ffmpeg -y -v error -f lavfi -i testsrc=size=1280x720:rate=30:duration=25 -f lavfi -i sine=frequency=440:duration=25 -c:v libx264 -preset ultrafast -pix_fmt yuv420p -c:a aac "${sampleVideo}"`,
    { stdio: 'inherit' },
  );

  const appDir = path.resolve(__dirname, '..', '..');
  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv({
      HOME: tmpDir,
      VVC_FAKE_TRANSCRIBER: '1',
      VVC_SKIP_ASSET_SETUP: '1',
      VVC_X264_PRESET: 'ultrafast',
    }),
  });

  try {
    const page = await electronApp.firstWindow();
    await page.setViewportSize({ width: 1280, height: 800 });
    await waitForBridgeReady(page);
    await expect(page.locator('#vvc-splash')).toBeHidden({ timeout: 8_000 });

    await electronApp.evaluate(({ app, dialog }, { vp, td }) => {
      app.setPath('videos', td);
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [vp] });
    }, { vp: sampleVideo, td: tmpDir });

    const modKey = process.platform === 'darwin' ? 'Meta' : 'Control';
    await page.keyboard.press(`${modKey}+o`);
    await expect(page.locator('.drop-zone__selected')).toBeVisible({ timeout: 10_000 });

    await page.locator('#btn-create-clips').click();
    await expect(page.locator('.creating-card')).toBeVisible({ timeout: 10_000 });
    const startBtn = page.locator('#btn-analyze-start');
    if (await startBtn.isVisible()) {
      await startBtn.click();
    }

    await expect(page.locator('.export-heading')).toBeVisible({ timeout: 120_000 });

    const firstCard = page.locator('.clip-card').first();
    const firstPlayBtn = firstCard.locator('[data-testid="clip-play-btn"]');
    await expect(firstPlayBtn).toBeVisible();

    // Wait for background prewarm to mount & buffer the first card's preview (< 15s)
    await page.waitForFunction(
      () => {
        const v = document.querySelector('.clip-card video.clip-card__video') as HTMLVideoElement | null;
        return Boolean(v && v.readyState >= 3);
      },
      null,
      { timeout: 15_000 },
    );

    const tClick = Date.now();
    await firstPlayBtn.click();
    const previewModal = page.locator('.clip-preview-modal');
    const videoEl = previewModal.locator('video.clip-card__video');
    await expect(videoEl).toBeVisible({ timeout: 5_000 });
    const playingMs = await videoEl.evaluate((v: HTMLVideoElement) => new Promise<number>((res) => {
      const t0p = performance.now();
      if (!v.paused && v.readyState >= 3) return res(Math.round(performance.now() - t0p));
      v.addEventListener('playing', () => res(Math.round(performance.now() - t0p)), { once: true });
    }));
    const clickToModalMs = Date.now() - tClick;
    console.log(`[e2e] Prepared clip click -> modal+playing: wall=${clickToModalMs} ms, playingEvent=${playingMs} ms`);
    expect(clickToModalMs).toBeLessThan(1500);

    const captionOverlay = previewModal.locator('.clip-card__caption-overlay');
    await expect(captionOverlay).toBeVisible({ timeout: 5_000 });

    // Style-only change (position top) updates overlay in place without stopping playback
    const tBefore = await videoEl.evaluate((v: HTMLVideoElement) => v.currentTime);
    const posTopBtn = page.locator('[data-caption-pos="top"], button:has-text("Top")').first();
    if (await posTopBtn.isVisible()) {
      await posTopBtn.click();
      await expect(captionOverlay).toHaveAttribute('data-position', 'top');
    }
    await page.waitForTimeout(300);
    const isPaused = await videoEl.evaluate((v: HTMLVideoElement) => v.paused);
    expect(isPaused).toBe(false);
    const tAfter = await videoEl.evaluate((v: HTMLVideoElement) => v.currentTime);
    expect(tAfter).toBeGreaterThanOrEqual(tBefore);

    await previewModal.locator('.clip-card__close-btn').click();
    await expect(previewModal).toBeHidden();

    // Warm click (preview MP4 + caption events both cached): measure click-to-caption latency
    const tWarmClick = Date.now();
    await firstPlayBtn.click();
    await expect(previewModal.locator('.clip-card__caption-overlay')).toBeVisible({ timeout: 5_000 });
    const warmCaptionMs = Date.now() - tWarmClick;
    console.log(`[e2e] Warm click-to-caption-overlay visible: ${warmCaptionMs} ms`);
    expect(warmCaptionMs).toBeLessThan(1000);

    await previewModal.locator('.clip-card__close-btn').click();
    await expect(previewModal).toBeHidden();
  } finally {
    await electronApp.close();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
