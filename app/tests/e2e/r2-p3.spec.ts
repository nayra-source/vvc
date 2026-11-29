import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv } from './env';

test('R2-P3: Review studio without timeline, output preview, delete/undo, inspector', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const tmpDir = path.join(os.tmpdir(), 'vvc_r2_p3_fixture');
  fs.rmSync(tmpDir, { recursive: true, force: true });
  fs.mkdirSync(tmpDir, { recursive: true });
  const videoPath = path.join(tmpDir, 'hd_30s.mp4');
  // First 1s black, rest testsrc2 so non-black thumbnail sampling picks a bright frame
  execSync(
    `ffmpeg -y -f lavfi -i color=c=black:s=1920x1080:r=30:d=1 -f lavfi -i testsrc2=size=1920x1080:rate=30:duration=29 -filter_complex "[0:v][1:v]concat=n=2:v=1:a=0" -f lavfi -i sine=frequency=440:duration=30 -c:v libx264 -preset ultrafast -c:a aac "${videoPath}"`,
    { stdio: 'ignore' },
  );

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js'), `--config-dir=${path.join(tmpDir, 'cfg')}`],
    cwd: appDir,
    env: makeCleanEnv(),
  });

  try {
    const page = await electronApp.firstWindow();
    await expect(page.locator('#chip-hw-encoder')).not.toHaveText('Checking Hardware…', { timeout: 20_000 });

    await page.locator('#src-path-input').fill(videoPath);
    await page.locator('button', { hasText: 'Load' }).click();
    await expect(page.locator('#src-video-name')).toContainText('hd_30s.mp4', { timeout: 15_000 });

    await page.evaluate(async () => {
      const api = (window as unknown as {
        vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<unknown> };
      }).vvc;
      await api.bridgeCall('debug.inject_fixture', { count: 12, duration: 30 });
    });

    await page.locator('button[data-ws="review"]').click();
    await expect(page.locator('#rev-preview-canvas')).toBeVisible({ timeout: 10_000 });

    // 1. No timeline/minimap anywhere in DOM
    await expect(page.locator('#review-timeline-slot')).toHaveCount(0);
    await expect(page.locator('.rev-timeline-card')).toHaveCount(0);
    await expect(page.locator('.rev-tl-canvas')).toHaveCount(0);

    // 2. Clip list summary & Delete / Undo / Removed filter
    await expect(page.locator('#rev-clip-summary')).toContainText('of 12');
    const secondCard = page.locator('.rev-clip-card[data-clip-rank="2"]');
    await secondCard.click({ button: 'right' });
    await page.getByRole('menuitem', { name: 'Delete clip' }).click();
    await expect(page.locator('#rev-clip-summary')).toContainText('of 11');

    // Undo via toast
    await page.locator('.vvc-toast-action', { hasText: 'Undo' }).click();
    await expect(page.locator('#rev-clip-summary')).toContainText('of 12');

    // Delete via Delete key, then restore via Removed (1) filter
    await page.locator('.rev-clip-card[data-clip-rank="1"]').click();
    await page.keyboard.press('Delete');
    await expect(page.locator('#rev-clip-summary')).toContainText('of 11');
    await page.locator('button', { hasText: 'Removed (1)' }).click();
    await page.locator('button', { hasText: 'Restore' }).click();
    await page.locator('button', { hasText: 'All' }).first().click();
    await expect(page.locator('#rev-clip-summary')).toContainText('of 12');

    // 3. Output preview: 9:16 crop on 1920x1080 + Blur mode + clip-relative time
    await page.locator('#rev-aspect-select button.vvc-select-trigger').click();
    await page.getByRole('option', { name: '9:16' }).click();
    await page.locator('#rev-fit-select button.vvc-select-trigger').click();
    await page.getByRole('option', { name: 'Crop' }).click();
    await expect(page.locator('#rev-spec-chip')).toContainText('606×1080');
    await expect(page.locator('#rev-preview-canvas')).toHaveAttribute('data-mode', 'crop');

    await page.locator('#rev-fit-select button.vvc-select-trigger').click();
    await page.getByRole('option', { name: 'Blur' }).click();
    await expect(page.locator('#rev-preview-canvas')).toHaveAttribute('data-mode', 'blur');
    await expect(page.locator('#rev-preview-canvas')).toHaveAttribute('data-blur-layers', '2');

    await expect(page.locator('#rev-time-readout')).toContainText('0:00 /');

    // 4. Inspector at 1040x680 and 1440x900
    for (const vp of [
      { width: 1040, height: 680 },
      { width: 1440, height: 900 },
    ]) {
      await page.setViewportSize(vp);
      await expect(page.locator('#rev-trim-start')).toBeVisible();
      await expect(page.locator('#rev-trim-end')).toBeVisible();
      await expect(page.locator('button', { hasText: 'Snap to sentence' })).toBeVisible();
      await expect(page.locator('button', { hasText: 'Reset to detected' })).toBeVisible();
    }
  } finally {
    await electronApp.close();
  }
});
