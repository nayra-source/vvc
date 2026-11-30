import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv, openSourceTab, waitForBridgeReady } from './env';

function probeMedia(filePath: string): { width: number; height: number; hasAudio: boolean } {
  const out = execSync(
    `ffprobe -v error -show_entries stream=codec_type,width,height -of json "${filePath}"`,
    { encoding: 'utf-8' },
  );
  const parsed = JSON.parse(out) as { streams?: Array<{ codec_type?: string; width?: number; height?: number }> };
  const streams = parsed.streams ?? [];
  const v = streams.find((s) => s.codec_type === 'video');
  const a = streams.find((s) => s.codec_type === 'audio');
  return { width: v?.width ?? 0, height: v?.height ?? 0, hasAudio: Boolean(a) };
}

test('Stage 2: Non-injected 3-min 1080p E2E (analyze -> approve 3 -> export 9:16 crop + blur, ffprobe & RSS)', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc_real_e2e_'));
  const videoPath = path.join(tmpDir, 'real_3min_1080p.mp4');
  const outDir = path.join(tmpDir, 'exports');
  fs.mkdirSync(outDir, { recursive: true });

  // Generate 3-minute (180s) 1920x1080 video with audio
  execSync(
    `ffmpeg -y -f lavfi -i testsrc2=size=1920x1080:rate=30:duration=180 -f lavfi -i sine=frequency=440:duration=180 -c:v libx264 -preset ultrafast -crf 35 -c:a aac -b:a 64k "${videoPath}"`,
    { stdio: 'ignore' },
  );

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv({ VVC_FAKE_TRANSCRIBER: '1' }),
  });

  const page = await electronApp.firstWindow();
  await page.setViewportSize({ width: 1280, height: 820 });
  await waitForBridgeReady(page);

  let peakRendererRssMb = 0;
  let peakSidecarRssMb = 0;
  const sampleRss = async (): Promise<void> => {
    const rMb = await electronApp.evaluate(() => Math.round(process.memoryUsage().rss / (1024 * 1024)));
    if (rMb > peakRendererRssMb) peakRendererRssMb = rMb;
    const pid = await page.evaluate(async () => {
      const api = (window as unknown as { vvc: { bridgeStatus: () => Promise<{ pid: number | null }> } }).vvc;
      return (await api.bridgeStatus()).pid;
    });
    if (pid) {
      try {
        const kb = Number(execSync(`ps -o rss= -p ${pid}`, { encoding: 'utf-8' }).trim());
        const sMb = Math.round(kb / 1024);
        if (sMb > peakSidecarRssMb) peakSidecarRssMb = sMb;
      } catch {
        // Ignore if exited
      }
    }
  };

  // 1. Open video & set output folder
  await openSourceTab(page);
  await page.locator('#src-path-input').fill(videoPath);
  await page.locator('button', { hasText: 'Load' }).click();
  await expect(page.locator('#src-video-name')).toContainText('real_3min_1080p.mp4', { timeout: 20_000 });
  await page.evaluate(async (dir) => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<Record<string, unknown>> };
    }).vvc;
    const s = await api.bridgeCall('settings.get');
    const exp = (s.export as Record<string, unknown>) ?? {};
    exp.output_dir = dir;
    await api.bridgeCall('settings.set', { settings: { ...s, export: exp } });
  }, outDir);

  // 2. Analyze (real probe + audio + visual + rank, fake transcriber since Whisper model is not cached)
  await page.locator('#src-continue-analyze').click();
  await expect(page.locator('#analyze-left-col')).toBeVisible();
  await page.locator('button', { hasText: '15–30s' }).click();
  await page.evaluate(async () => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<unknown> };
    }).vvc;
    await api.bridgeCall('settings.set', { settings: { analysis: { min_score: 0, top_n: 10 } } });
    await api.bridgeCall('cache.clear');
  });
  await page.locator('#an-find-btn').click();
  await expect(page.locator('button[data-ws="review"]')).toBeEnabled({ timeout: 90_000 });
  await sampleRss();

  // 3. Review: approve 3 clips
  await page.locator('button[data-ws="review"]').click();
  await expect(page.locator('.rev-clip-card').first()).toBeVisible({ timeout: 10_000 });
  await page.locator('.rev-cliplist-hdr .rev-bulk-row button', { hasText: 'None' }).click();
  for (let i = 0; i < 3; i++) {
    await page.locator('.rev-clip-card').nth(i).locator('.rev-approve-btn').click();
  }
  await expect(page.locator('#rev-clip-summary')).toContainText('3 approved of');

  // 4. Export 3 clips as 9:16 Crop to fill (with captions if libass enabled)
  await page.locator('button[data-ws="export"]').click();
  await expect(page.locator('#exp-start-btn')).toBeVisible();
  await page.locator('#exp-output-input').fill(outDir);
  await page.locator('#exp-output-input').press('Tab');
  await expect(page.locator('#exp-output-input')).toHaveValue(outDir);
  await page.locator('.exp-aspect-btn[data-aspect-key="9:16 Vertical"]').click();
  await page.locator('.vvc-seg-btn', { hasText: 'Crop to fill' }).click();
  await page.locator('.vvc-seg-btn', { hasText: 'MP4' }).click();
  await page.locator('#exp-customize-captions').click();
  const capSwitch = page.locator('#rev-cap-burn-switch button[role="switch"]');
  if (await capSwitch.isEnabled()) {
    const checked = await capSwitch.getAttribute('aria-checked');
    if (checked !== 'true') await capSwitch.click();
  }
  await page.locator('button[data-ws="export"]').click();
  await page.locator('#exp-start-btn').click();
  const replaceBtn = page.locator('#exp-conflict-replace');
  if (await replaceBtn.isVisible({ timeout: 3_000 }).catch(() => false)) {
    await replaceBtn.click();
  }
  await expect(page.locator('#exp-queue-list .exp-queue-row')).toHaveCount(3);
  await expect
    .poll(() => page.locator('#exp-queue-list .vvc-badge', { hasText: /done/i }).count(), { timeout: 90_000 })
    .toBe(3);
  await sampleRss();

  const cropFiles = fs.readdirSync(outDir).filter((f) => f.endsWith('.mp4'));
  expect(cropFiles.length).toBe(3);
  for (const f of cropFiles) {
    const info = probeMedia(path.join(outDir, f));
    expect(info.width % 2).toBe(0);
    expect(info.height % 2).toBe(0);
    expect(Math.abs(info.width / info.height - 0.5625)).toBeLessThan(0.01);
    expect(info.hasAudio).toBe(true);
  }
  expect(fs.readdirSync(outDir).some((f) => f.endsWith('.part'))).toBe(false);
  await expect(page.locator('#exp-queue-list')).toContainText(/Done|Replaced/i);

  // 5. Export 1 clip as Blur background
  await page.locator('button[data-ws="review"]').click();
  await page.locator('button', { hasText: 'None' }).click();
  await page.locator('.rev-clip-card').first().locator('.rev-approve-btn').click();
  await page.locator('button[data-ws="export"]').click();
  await page.locator('.vvc-seg-btn', { hasText: 'Blur background' }).click();
  await page.locator('#exp-start-btn').click();
  if (await page.locator('#exp-conflict-replace').isVisible({ timeout: 3_000 }).catch(() => false)) {
    await page.locator('#exp-conflict-replace').click();
  }
  await expect
    .poll(() => page.locator('#exp-queue-list .vvc-badge', { hasText: /done|replaced/i }).count(), { timeout: 60_000 })
    .toBe(1);
  await sampleRss();
  await expect(page.locator('#exp-queue-list')).toContainText('Blur background');

  console.log(`REAL_E2E_PEAK_RSS renderer=${peakRendererRssMb}MB sidecar=${peakSidecarRssMb}MB`);

  await electronApp.close();
  fs.rmSync(tmpDir, { recursive: true, force: true });
});
