import { test, expect, _electron as electron } from '@playwright/test';
import { execFileSync, execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv, openSourceTab, waitForBridgeReady } from './env';

test('Phase 4: Export preview, aspect/fit/face-aware, .mp4 9:16 crop & .mov blur export, ffprobe & no black box', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const shotsDir = path.resolve(appDir, '..', 'docs', 'screenshots');
  fs.mkdirSync(shotsDir, { recursive: true });

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc_p4_'));
  const videoPath = path.join(tmpDir, 'hd_12s.mp4');
  const outDir = path.join(tmpDir, 'exports');
  fs.mkdirSync(outDir, { recursive: true });

  execSync(
    `ffmpeg -y -f lavfi -i testsrc2=size=1920x1080:rate=30:duration=12 -f lavfi -i sine=frequency=440:duration=12 -c:v libx264 -preset ultrafast -c:a aac "${videoPath}"`,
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

  // Probe & run analysis
  await openSourceTab(page);
  await page.locator('#src-path-input').fill(videoPath);
  await page.locator('button', { hasText: 'Load' }).click();
  await expect(page.locator('#src-video-name')).toContainText('hd_12s.mp4', { timeout: 15_000 });

  await page.locator('#src-continue-analyze').click();

  // Set min=5, max=10 and output_dir so 12s video analyzes and exports to outDir
  await page.evaluate(async (dir) => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<Record<string, unknown>> };
    }).vvc;
    const s = await api.bridgeCall('settings.get');
    const analysis = (s.analysis as Record<string, unknown>) ?? {};
    analysis.min_duration = 5;
    analysis.max_duration = 10;
    analysis.whisper_model = 'tiny';
    const exp = (s.export as Record<string, unknown>) ?? {};
    exp.output_dir = dir;
    await api.bridgeCall('settings.set', { settings: { ...s, analysis, export: exp } });
  }, outDir);

  await page.locator('#an-find-btn').click();
  await expect(page.locator('#an-open-review')).toBeVisible({ timeout: 30_000 });

  // Inject 2 approved clips via clips.update so export always has 2 clips
  await page.evaluate(async () => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<unknown> };
    }).vvc;
    await api.bridgeCall('clips.update', {
      clips: [
        { id: 1, rank: 1, start: 0.5, end: 4.5, final_score: 90, text_score: 0.9, audio_score: 0.8, visual_score: 0.8, sentiment: 0.5, wpm: 140, boundary_quality: 0.9, hook_text: 'Clip 1', text: 'Clip 1', hook_mode: 'heuristic', approved: true },
        { id: 2, rank: 2, start: 5.5, end: 9.5, final_score: 80, text_score: 0.8, audio_score: 0.7, visual_score: 0.7, sentiment: 0.4, wpm: 130, boundary_quality: 0.8, hook_text: 'Clip 2', text: 'Clip 2', hook_mode: 'heuristic', approved: true },
      ],
    });
  });

  // Navigate to Export
  await page.locator('button[data-ws="export"]').click();
  await expect(page.locator('#exp-start-btn')).toBeVisible();
  await page.locator('#exp-output-input').fill(outDir);
  await page.locator('#exp-output-input').press('Tab');
  await expect(page.locator('#exp-output-input')).toHaveValue(outDir);

  // 1. Test aspect cards + face-aware enable/disable + preview spec
  await page.locator('.exp-aspect-btn[data-aspect-key="Original"]').click();
  await expect(page.locator('#exp-face-switch [role="switch"]')).toBeDisabled();

  await page.locator('.exp-aspect-btn[data-aspect-key="9:16 Vertical"]').click();
  await page.locator('.vvc-seg-btn', { hasText: 'Crop to fill' }).click();
  await expect(page.locator('#exp-face-switch [role="switch"]')).toBeEnabled();
  await expect(page.locator('#exp-preview-spec')).toContainText('606×1080', { timeout: 10_000 });
  await expect(page.locator('.exp-preview-cell img').first()).toHaveAttribute('src', /^data:image\/png;base64,/, { timeout: 10_000 });

  // 2. Export 2 clips as .mp4 9:16 Crop to fill
  await page.locator('.vvc-seg-btn', { hasText: 'MP4' }).click();
  await page.locator('#exp-start-btn').click();
  await expect(page.locator('#exp-queue-list')).toContainText(/done/i, { timeout: 45_000 });
  await expect(page.locator('h3.vvc-card-title', { hasText: 'Export Complete' })).toBeVisible({ timeout: 15_000 });

  const mp4Files = fs.readdirSync(outDir).filter((f) => f.endsWith('.mp4') && !f.includes('.partial'));
  expect(mp4Files.length).toBe(2);
  expect(fs.readdirSync(outDir).some((f) => f.includes('.partial'))).toBe(false);

  for (const f of mp4Files) {
    const probeOut = execSync(
      `ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0 "${path.join(outDir, f)}"`,
      { encoding: 'utf-8' },
    ).trim();
    const [w, h] = probeOut.split(',').map(Number);
    const ratio = (w ?? 0) / (h ?? 1);
    expect(Math.abs(ratio - 0.5625) / 0.5625).toBeLessThan(0.01);
  }

  // 3. Export as .mov 9:16 Blur background
  await page.locator('.vvc-seg-btn', { hasText: 'MOV' }).click();
  await page.locator('.vvc-seg-btn', { hasText: 'Blur background' }).click();
  await page.locator('#exp-start-btn').click();
  await expect(page.locator('#exp-queue-list')).toContainText('.mov', { timeout: 45_000 });
  await expect(page.locator('.exp-queue-row[data-status="done"]')).toHaveCount(2, { timeout: 45_000 });
  await expect(page.locator('h3.vvc-card-title', { hasText: 'Export Complete' })).toBeVisible({ timeout: 15_000 });

  const movFiles = fs.readdirSync(outDir).filter((f) => f.endsWith('.mov') && !f.includes('.partial'));
  expect(movFiles.length).toBe(2);

  // 4. Screenshot + verify no black rectangle over bottom-right of queue card
  await page.locator('#exp-queue-list').scrollIntoViewIfNeeded();
  const shotPath = path.join(shotsDir, 'p4_export.png');
  await page.screenshot({ path: shotPath });

  const py =
    process.env.VVC_PYTHON?.trim() ||
    path.resolve(
      appDir,
      '..',
      '.venv',
      process.platform === 'win32' ? 'Scripts' : 'bin',
      process.platform === 'win32' ? 'python.exe' : 'python',
    );
  const queueBox = await page.locator('#exp-queue-list').boundingBox();
  expect(queueBox).not.toBeNull();
  const pxX = Math.round(queueBox!.x + queueBox!.width - 12);
  const pxY = Math.round(queueBox!.y + queueBox!.height - 12);
  const rgb = execFileSync(
    py,
    [
      '-c',
      'import sys; from PIL import Image; im=Image.open(sys.argv[1]); x=min(im.width-1, int(sys.argv[2])); y=min(im.height-1, int(sys.argv[3])); print(im.getpixel((x, y))[:3])',
      shotPath,
      String(pxX),
      String(pxY),
    ],
    { encoding: 'utf-8' },
  ).trim();
  expect(rgb).not.toBe('(0, 0, 0)');

  await electronApp.close();
  fs.rmSync(tmpDir, { recursive: true, force: true });
});
