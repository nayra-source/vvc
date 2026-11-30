import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv, openSourceTab, waitForBridgeReady } from './env';

test('R2-P4: Captions in Review, live overlay, exact frame, and Export summary', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const tmpDir = path.join(os.tmpdir(), 'vvc_r2_p4_fixture');
  fs.rmSync(tmpDir, { recursive: true, force: true });
  fs.mkdirSync(tmpDir, { recursive: true });
  const videoPath = path.join(tmpDir, 'cap_20s.mp4');
  execSync(
    `ffmpeg -y -f lavfi -i testsrc2=size=1280x720:rate=30:duration=20 -f lavfi -i sine=frequency=440:duration=20 -c:v libx264 -preset ultrafast -c:a aac "${videoPath}"`,
    { stdio: 'ignore' },
  );

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv(),
  });

  try {
    const page = await electronApp.firstWindow();
    await waitForBridgeReady(page);

    await openSourceTab(page);
    await page.locator('#src-path-input').fill(videoPath);
    await page.locator('button', { hasText: 'Load' }).click();
    await expect(page.locator('#src-video-name')).toContainText('cap_20s.mp4', { timeout: 15_000 });

    await page.evaluate(async () => {
      const api = (window as unknown as {
        vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<unknown> };
      }).vvc;
      const s = (await api.bridgeCall('settings.get')) as Record<string, unknown>;
      const exp = (s.export as Record<string, unknown>) ?? {};
      exp.captions = false;
      await api.bridgeCall('settings.set', { settings: { ...s, export: exp } });
      const fx = (await api.bridgeCall('debug.inject_fixture', { count: 2, duration: 20 })) as {
        clips: Array<Record<string, unknown>>;
      };
      const patched = fx.clips.map((c, idx) => ({
        ...c,
        start: idx === 0 ? 0.2 : 6.0,
        end: idx === 0 ? 5.0 : 10.0,
        approved: true,
      }));
      await api.bridgeCall('clips.update', { clips: patched });
    });

    // 1. Export has NO caption controls, only summary + Customize in Review link
    await page.locator('button[data-ws="export"]').click();
    await expect(page.locator('#exp-captions-switch')).toHaveCount(0);
    await expect(page.locator('#exp-captions-summary')).toBeVisible();
    await page.locator('#exp-customize-captions').click();

    // 2. Opens Review -> Captions tab
    await expect(page.locator('#rev-cap-burn-switch')).toBeVisible({ timeout: 5_000 });
    const burnBtn = page.locator('#rev-cap-burn-switch button[role="switch"]');
    if (await burnBtn.isDisabled()) {
      await expect(page.getByText('Unavailable: FFmpeg lacks libass')).toBeVisible();
      return;
    }
    await expect(burnBtn).toBeEnabled();
    await page.waitForTimeout(250);
    if ((await burnBtn.getAttribute('aria-checked')) !== 'true') {
      await burnBtn.click();
    }
    await expect(burnBtn).toHaveAttribute('aria-checked', 'true');

    // 3. Live caption overlay appears at playhead with Preview tag
    await page.waitForTimeout(400);
    await page.locator('#rev-seek-bar').fill('0.5');
    await page.locator('#rev-seek-bar').dispatchEvent('input');
    await expect(page.locator('#rev-caption-overlay')).toBeVisible({ timeout: 5_000 });
    await expect(page.locator('#rev-caption-overlay .rev-cap-preview-tag')).toHaveText('Preview');

    // 4. Position Top updates overlay position immediately
    await page.locator('#rev-cap-position button', { hasText: 'Top' }).click();
    const topStyle = await page.locator('#rev-caption-overlay').evaluate((el) => el.style.top);
    expect(topStyle).not.toBe('auto');

    // 5. Check exact frame modal
    await page.locator('#rev-cap-exact-btn').click();
    const exactDialog = page.getByRole('dialog', { name: 'Exact rendered frame' });
    await expect(exactDialog).toBeVisible({ timeout: 10_000 });
    await expect(exactDialog).toContainText('Exact');
  } finally {
    await electronApp.close();
  }
});
