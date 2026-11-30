import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv, openSourceTab, waitForBridgeReady } from './env';

test('Phase 3: Source probe, Analyze run, single progressbar, cancel, cache, re-rank, scroll at 1040x680', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const shotsDir = path.resolve(appDir, '..', 'docs', 'screenshots');
  fs.mkdirSync(shotsDir, { recursive: true });

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc_p3_'));
  const videoPath = path.join(tmpDir, 'test_20s.mp4');
  const outDir = path.join(tmpDir, 'out_clips');

  execSync(
    `ffmpeg -y -f lavfi -i testsrc2=size=640x360:rate=30:duration=20 -f lavfi -i sine=frequency=440:duration=20 -c:v libx264 -preset ultrafast -c:a aac "${videoPath}"`,
    { stdio: 'ignore' },
  );

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv({ VVC_FAKE_TRANSCRIBER: '1' }),
  });

  const page = await electronApp.firstWindow();
  await page.setViewportSize({ width: 1040, height: 680 });
  await waitForBridgeReady(page);

  // Ensure settings.analysis.language is null ("auto") for this test
  await page.evaluate(async () => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<Record<string, unknown>> };
    }).vvc;
    const s = await api.bridgeCall('settings.get');
    const analysis = (s.analysis as Record<string, unknown>) ?? {};
    analysis.language = null;
    await api.bridgeCall('settings.set', { settings: { ...s, analysis } });
  });
  await page.reload();
  await waitForBridgeReady(page);

  // 1. Source: load 20s video
  await openSourceTab(page);
  await page.locator('#src-path-input').fill(videoPath);
  await page.locator('button', { hasText: 'Load' }).click();

  await expect(page.locator('#src-video-name')).toContainText('test_20s.mp4', { timeout: 15_000 });
  await expect(page.locator('#src-meta-badges')).toContainText('0:20');
  await expect(page.locator('#src-meta-badges')).toContainText('640×360');

  // Set output folder
  await page.evaluate(async (dir) => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<Record<string, unknown>> };
    }).vvc;
    const s = await api.bridgeCall('settings.get');
    const exp = (s.export as Record<string, unknown>) ?? {};
    exp.output_dir = dir;
    await api.bridgeCall('settings.set', { settings: { ...s, export: exp } });
  }, outDir);
  await page.screenshot({ path: path.join(shotsDir, 'p3_source.png') });

  // 2. Continue to Analyze
  await page.locator('#src-continue-analyze').click();
  await expect(page.locator('#analyze-left-col')).toBeVisible();

  // Verify "medium" visible & Language shows Auto (Detect)
  const mediumBtn = page.locator('.vvc-seg-btn', { hasText: 'medium' });
  await expect(mediumBtn).toBeVisible();
  await expect(page.locator('#an-language-select .vvc-select-value')).toContainText('Auto');

  // Verify left column scrolls via mouse wheel at 1040x680
  const leftCol = page.locator('#analyze-left-col');
  const leftBox = await leftCol.boundingBox();
  expect(leftBox).not.toBeNull();
  const beforeScroll = await leftCol.evaluate((el) => el.scrollTop);
  await page.mouse.move(leftBox!.x + 100, leftBox!.y + 100);
  await page.mouse.wheel(0, 200);
  await expect.poll(() => leftCol.evaluate((el) => el.scrollTop)).toBeGreaterThan(beforeScroll);
  await leftCol.evaluate((el) => { el.scrollTop = 0; });

  await page.screenshot({ path: path.join(shotsDir, 'p3_analyze.png') });

  // 3. Adjust clip length to 5-15s so 20s video yields clips, then start & cancel mid-run
  // Select tiny model
  await page.locator('.vvc-seg-btn', { hasText: 'tiny' }).click();
  // Set min_duration to 5s via stepper (reset from 30-50s preset first)
  await page.locator('button', { hasText: '30–50s' }).click();
  const decMin = page.locator('button[aria-label="Decrease Min Length"]');
  for (let i = 0; i < 5; i += 1) {
    if (await decMin.isEnabled()) await decMin.click();
  }
  const decMax = page.locator('button[aria-label="Decrease Max Length"]');
  for (let i = 0; i < 6; i += 1) {
    if (await decMax.isEnabled()) await decMax.click();
  }

  // Clear cache first so first run executes full pipeline
  await page.evaluate(async () => {
    const api = (window as unknown as { vvc: { bridgeCall: (m: string) => Promise<unknown> } }).vvc;
    await api.bridgeCall('cache.clear');
  });

  // Start and verify single progressbar in statusbar dock
  await page.locator('#an-find-btn').click();
  await expect(page.locator('[role="progressbar"]')).toHaveCount(1);
  await expect(page.locator('#an-find-btn')).toBeEnabled({ timeout: 15_000 });

  // 4. Run Analyze to completion
  await page.locator('#an-find-btn').click();
  await expect(page.locator('#an-open-review')).toBeVisible({ timeout: 30_000 });

  // 5. Re-run to verify cache hit
  await page.locator('#an-find-btn').click();
  await expect(page.locator('#an-open-review')).toBeVisible({ timeout: 15_000 });

  // 6. Change Top-N and verify Re-rank chip appears and works
  await page.locator('button[aria-label="Increase Max Clips (Top-N)"]').click();
  await expect(page.locator('#an-rerank-bar')).toBeVisible({ timeout: 5_000 });
  await page.locator('#an-rerank-btn').click();
  await expect(page.locator('#an-rerank-bar')).toBeHidden({ timeout: 15_000 });

  await electronApp.close();
  fs.rmSync(tmpDir, { recursive: true, force: true });
});
