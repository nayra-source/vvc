import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv, waitForBridgeReady } from './env';

test('Full E2E flow: Add video -> Creating -> Export (Select, Trim, Delete/Undo, Captions, Download)', async () => {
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
    env: makeCleanEnv({ VVC_FAKE_TRANSCRIBER: '1' }),
  });

  try {
    const page = await electronApp.firstWindow();
    await page.setViewportSize({ width: 1280, height: 800 });
    await waitForBridgeReady(page);

    // Wait for 3.75s splash to finish fading
    await expect(page.locator('#vvc-splash')).toBeHidden({ timeout: 8_000 });

    // 1. Add video: point Electron's Videos path to tmpDir and pick sampleVideo
    await electronApp.evaluate(({ app, dialog }, { vp, td }) => {
      app.setPath('videos', td);
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [vp] });
    }, { vp: sampleVideo, td: tmpDir });

    const createBtn = page.locator('#btn-create-clips');
    await page.locator('.drop-zone').click();

    await expect(page.locator('.drop-zone__selected')).toBeVisible({ timeout: 10_000 });
    await expect(createBtn).toBeEnabled();

    // 2. Creating screen: click Create my clips and verify progress -> auto-advance to Export
    await createBtn.click();
    await expect(page.locator('.creating-card')).toBeVisible({ timeout: 10_000 });
    await expect(page.locator('.progress-ring__text')).toBeVisible();

    // Wait for auto-advance to Export screen
    await expect(page.locator('.export-heading')).toBeVisible({ timeout: 45_000 });
    await expect(page.locator('.export-preview-box .phone-frame')).toBeVisible();

    const clipCards = page.locator('.clip-card');
    const initialCount = await clipCards.count();
    expect(initialCount).toBeGreaterThan(0);

    // 3. Test checkbox toggle updates Download N clips button
    const downloadBtn = page.locator('#btn-export-download');
    await expect(downloadBtn).toContainText(`Download ${initialCount}`);
    await clipCards.first().locator('.vvc-checkbox').click();
    await expect(downloadBtn).toContainText(`Download ${initialCount - 1}`);
    await clipCards.first().locator('.vvc-checkbox').click();
    await expect(downloadBtn).toContainText(`Download ${initialCount}`);

    // 4. Test Trim modal
    await clipCards.first().locator('.clip-card__trim').click();
    await expect(page.locator('.vvc-modal')).toBeVisible();
    await page.locator('.vvc-modal__close').click();
    await expect(page.locator('.vvc-modal')).toBeHidden();

    // 5. Test Customize captions modal
    await page.getByRole('button', { name: 'Customize captions' }).click();
    await expect(page.locator('.caption-preview-box')).toBeVisible();
    await page.getByRole('button', { name: 'Save' }).click();
    await expect(page.locator('.vvc-modal')).toBeHidden();

    // 6. Test Delete + Undo
    await clipCards.first().locator('.clip-card__delete').click();
    await expect(clipCards).toHaveCount(initialCount - 1);
    await page.locator('.vvc-toast__action', { hasText: 'Undo' }).click();
    await expect(clipCards).toHaveCount(initialCount);

    // 7. Export clips and verify completion + output file on disk
    await downloadBtn.click();
    await expect(page.locator('.export-status')).toBeVisible({ timeout: 60_000 });
    await expect(page.locator('.export-status')).toContainText('Saved to your Viral Clips folder');

    const exportedFiles = fs.readdirSync(exportDir).filter((f) => f.endsWith('.mov') || f.endsWith('.mp4'));
    expect(exportedFiles.length).toBeGreaterThan(0);
  } finally {
    await electronApp.close();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
