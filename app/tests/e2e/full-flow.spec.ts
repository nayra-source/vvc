import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv, waitForBridgeReady } from './env';

test('Full E2E flow: Add video -> Creating -> Export (Inline preview, Trim, Captions, Delete/Undo, Shortcuts, Export)', async () => {
  test.setTimeout(300_000);
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc-e2e-flow-'));
  const sampleVideo = path.join(tmpDir, 'sample.mp4');
  const exportDir = path.join(tmpDir, 'Viral Clips');

  // Generate a real 25s 1280x720 30fps MP4 with sine audio for analysis + export
  execSync(
    `ffmpeg -y -v error -f lavfi -i testsrc=size=1280x720:rate=30:duration=25 -f lavfi -i sine=frequency=440:duration=25 -c:v libx264 -preset ultrafast -pix_fmt yuv420p -c:a aac "${sampleVideo}"`,
    { stdio: 'inherit' },
  );

  const appDir = path.resolve(__dirname, '..', '..');
  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv({
      VVC_FAKE_TRANSCRIBER: '1',
      VVC_SKIP_ASSET_SETUP: '1',
      VVC_X264_PRESET: 'ultrafast',
    }),
  });

  try {
    const page = await electronApp.firstWindow();
    await page.setViewportSize({ width: 1280, height: 800 });
    await waitForBridgeReady(page);

    // Wait for 3.75s splash to finish fading
    await expect(page.locator('#vvc-splash')).toBeHidden({ timeout: 8_000 });

    // 1. Add video: point Electron's Videos path to tmpDir and pick sampleVideo via Cmd/Ctrl+O
    await electronApp.evaluate(({ app, dialog }, { vp, td }) => {
      app.setPath('videos', td);
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [vp] });
    }, { vp: sampleVideo, td: tmpDir });

    const modKey = process.platform === 'darwin' ? 'Meta' : 'Control';
    await page.keyboard.press(`${modKey}+o`);

    await expect(page.locator('.drop-zone__selected')).toBeVisible({ timeout: 10_000 });
    const createBtn = page.locator('#btn-create-clips');
    await expect(createBtn).toBeEnabled();

    // 2. Creating screen: caption-config step -> click Start (#btn-analyze-start) -> progress -> auto-advance to Export
    await createBtn.click();
    await expect(page.locator('.creating-card')).toBeVisible({ timeout: 10_000 });
    const startAnalyzeBtn = page.locator('#btn-analyze-start');
    if (await startAnalyzeBtn.isVisible()) {
      await startAnalyzeBtn.click();
    }
    await expect(page.locator('.progress-ring__text')).toBeVisible({ timeout: 10_000 });

    // Wait for auto-advance to Export screen
    await expect(page.locator('.export-heading')).toBeVisible({ timeout: 120_000 });

    const clipCards = page.locator('.clip-card');
    const initialCount = await clipCards.count();
    expect(initialCount).toBeGreaterThan(0);

    // Inline player is present on every card
    const firstPlayer = clipCards.first().locator('[data-testid="clip-player"]');
    await expect(firstPlayer).toBeVisible();

    // 3. Test inline clip preview play/pause & other play buttons disabled while playing
    const firstPlayBtn = clipCards.first().locator('[data-testid="clip-play-btn"]');
    await firstPlayBtn.click();
    const previewModal = page.locator('.clip-preview-modal');
    await expect(previewModal.locator('video.clip-card__video')).toBeVisible({ timeout: 25_000 });
    if (initialCount > 1) {
      const secondPlayBtn = clipCards.nth(1).locator('[data-testid="clip-play-btn"]');
      await expect(secondPlayBtn).toBeDisabled();
      await previewModal.locator('.clip-card__close-btn').click();
      await expect(previewModal).toBeHidden();
      const firstPaused = await clipCards.first().locator('video.clip-card__video').evaluate((v: HTMLVideoElement) => v.paused);
      expect(firstPaused).toBe(true);
      await expect(secondPlayBtn).toBeEnabled();
      await secondPlayBtn.click();
      await expect(previewModal.locator('video.clip-card__video')).toBeVisible({ timeout: 25_000 });
      await previewModal.locator('.clip-card__close-btn').click();
      await expect(previewModal).toBeHidden();
    } else {
      await previewModal.locator('.clip-card__close-btn').click();
      await expect(previewModal).toBeHidden();
      const firstPaused = await clipCards.first().locator('video.clip-card__video').evaluate((v: HTMLVideoElement) => v.paused);
      expect(firstPaused).toBe(true);
    }

    // 4. Test navigation shortcuts (Cmd/Ctrl+1 -> Add video, Cmd/Ctrl+3 -> Export)
    await page.keyboard.press(`${modKey}+1`);
    await expect(page.locator('.drop-zone')).toBeVisible({ timeout: 5_000 });
    await page.keyboard.press(`${modKey}+3`);
    await expect(page.locator('.export-heading')).toBeVisible({ timeout: 5_000 });

    // 5. Test checkbox toggle updates Export N clips button
    const downloadBtn = page.locator('#btn-export-download');
    await expect(downloadBtn).toContainText(`Export ${initialCount}`);
    await clipCards.first().locator('.vvc-checkbox').click();
    await expect(downloadBtn).toContainText(`Export ${initialCount - 1}`);
    await clipCards.first().locator('.vvc-checkbox').click();
    await expect(downloadBtn).toContainText(`Export ${initialCount}`);

    // 6. Test Trim modal
    await clipCards.first().locator('.clip-card__trim').click();
    await expect(page.locator('.vvc-modal')).toBeVisible();
    await page.locator('.vvc-modal__close').click();
    await expect(page.locator('.vvc-modal')).toBeHidden();

    // 7. Test inline Export caption controls (Position + Text color + Highlight color) without interrupting playback
    await expect(page.locator('[data-testid="customize-captions-btn"]')).toHaveCount(0);
    await firstPlayBtn.click();
    const livePreviewVideo = previewModal.locator('video.clip-card__video');
    await expect(livePreviewVideo).toBeVisible({ timeout: 25_000 });
    await livePreviewVideo.evaluate(async (v: HTMLVideoElement) => {
      if (v.paused) {
        await v.play().catch(() => undefined);
      }
    });
    await page.waitForTimeout(300);
    const tBefore = await livePreviewVideo.evaluate((v: HTMLVideoElement) => v.currentTime);

    await page.locator('[data-testid="export-caption-position"]').selectOption('top');
    await page.locator('[data-testid="export-caption-primary-color"]').fill('#00ffaa');
    await page.locator('[data-testid="export-caption-highlight-color"]').fill('#ff0055');
    await page.waitForTimeout(1000);

    const playbackAfter = await livePreviewVideo.evaluate((v: HTMLVideoElement) => ({
      paused: v.paused,
      currentTime: v.currentTime,
    }));
    expect(playbackAfter.paused).toBe(false);
    expect(playbackAfter.currentTime).toBeGreaterThan(tBefore);

    // Verify UI caption style is persisted via settings.get (and ready for export.start)
    const persistedStyle = await page.evaluate(async () => {
      const w = window as unknown as { vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<Record<string, unknown>> } };
      const res = await w.vvc.bridgeCall('settings.get', {});
      const exp = res.export as Record<string, unknown>;
      return exp.caption_style as Record<string, unknown>;
    });
    expect(persistedStyle.position).toBe('top');
    expect(String(persistedStyle.primary_color).toLowerCase()).toBe('#00ffaa');
    expect(String(persistedStyle.highlight_color).toLowerCase()).toBe('#ff0055');

    await previewModal.locator('.clip-card__close-btn').click();
    await expect(previewModal).toBeHidden();

    // 8. Test Delete + Undo
    await clipCards.first().locator('.clip-card__delete').click();
    await expect(page.locator('.vvc-modal')).toBeVisible();
    await page.locator('.vvc-modal').getByRole('button', { name: 'Delete', exact: true }).click();
    await expect(clipCards).toHaveCount(initialCount - 1);
    await page.locator('.vvc-toast__action', { hasText: 'Undo' }).click();
    await expect(clipCards).toHaveCount(initialCount);

    // 9. Export clips and verify completion + output file on disk + NO debug file
    fs.mkdirSync(exportDir, { recursive: true });
    await electronApp.evaluate(({ dialog }, dir) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [dir] });
    }, exportDir);
    await downloadBtn.click();
    await expect(page.locator('.export-status')).toBeVisible({ timeout: 150_000 });
    await expect(page.locator('.export-status')).toContainText('Saved to "Viral Clips"');

    const allFiles = fs.readdirSync(exportDir);
    const exportedFiles = allFiles.filter((f) => f.endsWith('.mov') || f.endsWith('.mp4'));
    expect(exportedFiles.length).toBeGreaterThan(0);
    expect(allFiles.some((f) => f.includes('_debug'))).toBe(false);
  } finally {
    await electronApp.close();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test('First-run provisioning UI shows friendly offline message and Retry button', async () => {
  const tmpHome = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc-e2e-offline-'));
  const appDataRoaming = path.join(tmpHome, 'AppData', 'Roaming');
  const appDataLocal = path.join(tmpHome, 'AppData', 'Local');
  const xdgConfig = path.join(tmpHome, '.config');
  const xdgCache = path.join(tmpHome, '.cache');
  const xdgData = path.join(tmpHome, '.local', 'share');
  for (const dir of [appDataRoaming, appDataLocal, xdgConfig, xdgCache, xdgData]) {
    fs.mkdirSync(dir, { recursive: true });
  }
  const appDir = path.resolve(__dirname, '..', '..');
  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv({
      HOME: tmpHome,
      USERPROFILE: tmpHome,
      APPDATA: appDataRoaming,
      LOCALAPPDATA: appDataLocal,
      XDG_CONFIG_HOME: xdgConfig,
      XDG_CACHE_HOME: xdgCache,
      XDG_DATA_HOME: xdgData,
      VVC_NO_SYSTEM_TOOLS: '1',
      VVC_OFFLINE: '1',
    }),
  });

  try {
    const page = await electronApp.firstWindow();
    await page.setViewportSize({ width: 1280, height: 800 });
    await waitForBridgeReady(page);
    await expect(page.locator('#vvc-splash')).toBeHidden({ timeout: 8_000 });

    const banner = page.locator('[data-testid="asset-provisioning-banner"]');
    await expect(banner).toBeVisible({ timeout: 20_000 });
    const retryBtn = page.locator('[data-testid="asset-retry-btn"]');
    await expect(retryBtn).toBeVisible({ timeout: 30_000 });
    await retryBtn.click();
    await expect(banner).toBeVisible();
  } finally {
    await electronApp.close();
    fs.rmSync(tmpHome, { recursive: true, force: true });
  }
});
