import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv, openSourceTab, waitForBridgeReady } from './env';

test('R2-P2: Output folder, naming, conflicts, preview, and queue context menu', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const tmpDir = path.join(os.tmpdir(), 'vvc_r2_p2_fixture');
  const outDir = path.join(tmpDir, 'out');
  fs.rmSync(tmpDir, { recursive: true, force: true });
  fs.mkdirSync(outDir, { recursive: true });

  const videoPath = path.join(tmpDir, 'r2_p2_20s.mp4');
  const videoPath2 = path.join(tmpDir, 'r2_p2_second.mp4');
  execSync(
    `ffmpeg -y -f lavfi -i testsrc2=size=1280x720:rate=30:duration=30 -f lavfi -i sine=frequency=440:duration=30 -c:v libx264 -preset ultrafast -c:a aac "${videoPath}"`,
    { stdio: 'ignore' },
  );
  fs.copyFileSync(videoPath, videoPath2);

  // Pre-create an existing file in outDir to trigger conflict preflight
  fs.writeFileSync(path.join(outDir, 'Clip_01.mov'), 'existing-bytes');

  const env = makeCleanEnv();
  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js'), '--cpu', `--config-dir=${path.join(tmpDir, 'cfg')}`],
    cwd: appDir,
    env,
  });

  try {
    const page = await electronApp.firstWindow();
    await waitForBridgeReady(page);

    // Load video -> output folder must remain empty (R8)
    await openSourceTab(page);
    await page.locator('#src-path-input').fill(videoPath);
    await page.locator('button', { hasText: 'Load' }).click();
    await expect(page.locator('#src-video-name')).toContainText('r2_p2_20s.mp4', { timeout: 15_000 });
    const outDirAfterLoad = await page.evaluate(async () => {
      const api = (window as unknown as {
        vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<{ export?: { output_dir?: string | null } }> };
      }).vvc;
      const s = await api.bridgeCall('settings.get');
      return s.export?.output_dir ?? null;
    });
    expect(outDirAfterLoad).toBeNull();

    await page.evaluate(async () => {
      const api = (window as unknown as {
        vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<unknown> };
      }).vvc;
      const s = (await api.bridgeCall('settings.get')) as Record<string, unknown>;
      const exp = (s.export as Record<string, unknown>) ?? {};
      exp.use_hw_encoder = false;
      exp.ext = '.mov';
      await api.bridgeCall('settings.set', { settings: { ...s, export: exp } });
      const fx = (await api.bridgeCall('debug.inject_fixture', { count: 2, duration: 20 })) as {
        clips: Array<Record<string, unknown>>;
      };
      const patched = fx.clips.map((c, idx) => ({
        ...c,
        start: idx === 0 ? 1 : 6,
        end: idx === 0 ? 4 : 9,
        approved: true,
      }));
      await api.bridgeCall('clips.update', { clips: patched });
    });

    // Go to Export with empty folder -> Export button disabled (R8)
    await page.locator('button[data-ws="export"]').click();
    await page.locator('.vvc-seg-btn', { hasText: 'MOV' }).click();
    await expect(page.locator('#exp-start-btn')).toHaveAttribute('aria-disabled', 'true');
    // Use software libx264 for deterministic headless test
    const hwSwitch = page.getByLabel('Hardware Encoder');
    if (await hwSwitch.isChecked()) {
      await hwSwitch.click();
    }

    // Set folder on Export
    await page.locator('#exp-output-input').fill(outDir);
    await page.locator('#exp-output-input').dispatchEvent('change');
    await expect(page.locator('#exp-start-btn')).toHaveAttribute('aria-disabled', 'false');

    // Verify Naming card & Preflight conflict chip
    await expect(page.locator('#exp-name-example')).toContainText('Clip_01.mov · Clip_02.mov');
    await expect(page.locator('#exp-preflight-chip')).toContainText('1 of 2 files already exist', { timeout: 5_000 });

    // Verify Preview Prev/Next icon buttons + Clip counter (R18)
    await expect(page.locator('#exp-clip-counter')).toHaveText('Clip 1 of 2');
    await page.locator('#exp-next-clip').click();
    await expect(page.locator('#exp-clip-counter')).toHaveText('Clip 2 of 2');

    // Click Export -> Conflict modal opens; click Skip existing -> Clip_01 skipped, Clip_02 exported
    await page.locator('#exp-start-btn').click();
    await expect(page.locator('#exp-conflict-skip')).toBeVisible({ timeout: 5_000 });
    await page.locator('#exp-conflict-skip').click();

    await expect(page.locator('.exp-queue-row[data-status="skipped"]')).toHaveCount(1, { timeout: 30_000 });
    const rows = await page.locator('.exp-queue-row').evaluateAll((els) =>
      els.map((e) => ({
        status: e.getAttribute('data-status'),
        error: e.getAttribute('data-error'),
        text: e.textContent,
      })),
    );
    expect(rows.map((r) => r.status), JSON.stringify(rows)).toEqual(['skipped', 'done']);
    expect(fs.readFileSync(path.join(outDir, 'Clip_01.mov'), 'utf-8')).toBe('existing-bytes');
  } finally {
    await electronApp.close();
  }
});
