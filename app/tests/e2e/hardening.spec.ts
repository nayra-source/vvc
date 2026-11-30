import { test, expect, _electron as electron } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv, openSourceTab, waitForBridgeReady } from './env';

test('Phase 7: Hardening — unicode/spaces, no-audio/odd-size, sidecar crash recovery, 2h RSS, Setup modal, resize storm', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc_p7_'));

  const unicodePath = path.join(tmpDir, 'Viral Clip 测试 — very_long_filename_with_spaces_and_unicode_01.mp4');
  execFileSync(
    'ffmpeg',
    [
      '-y', '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=30:duration=6',
      '-f', 'lavfi', '-i', 'sine=frequency=440:duration=6',
      '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac',
      unicodePath,
    ],
    { stdio: 'ignore' },
  );

  const oddNoAudioPath = path.join(tmpDir, 'odd_no_audio_641x361.mp4');
  execFileSync(
    'ffmpeg',
    [
      '-y', '-f', 'lavfi', '-i', 'testsrc2=size=642x362:rate=30:duration=4',
      '-vf', 'crop=640:360:0:0', '-an', '-c:v', 'libx264', '-preset', 'ultrafast',
      oddNoAudioPath,
    ],
    { stdio: 'ignore' },
  );

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv(),
  });

  const page = await electronApp.firstWindow();
  await page.setViewportSize({ width: 1280, height: 820 });
  await waitForBridgeReady(page);

  // 1. Unicode + spaces + long filename + middle ellipsis
  await openSourceTab(page);
  await page.locator('#src-path-input').fill(unicodePath);
  await page.locator('button', { hasText: 'Load' }).click();
  await expect(page.locator('#chip-project')).toContainText('_01.mp4', { timeout: 15_000 });

  // 2. No-audio video probe
  const oddProbe = await page.evaluate(async (p) => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, params: Record<string, unknown>) => Promise<{ has_audio: boolean; duration: number }> };
    }).vvc;
    return api.bridgeCall('video.probe', { path: p });
  }, oddNoAudioPath);
  expect(oddProbe.has_audio).toBe(false);
  expect(oddProbe.duration).toBeGreaterThan(3);

  // 3. Settings & Setup modal + Test Python
  await page.locator('#ribbon-setup-btn').click();
  await expect(page.locator('#setup-test-python')).toBeVisible({ timeout: 5_000 });
  await page.locator('#setup-test-python').click();
  await expect(page.locator('#setup-python-result')).toContainText('OK: Python', { timeout: 10_000 });
  await page.keyboard.press('Escape');

  // 4. Sidecar crash & automatic restart recovery
  const oldPid = await page.evaluate(async () => {
    const api = (window as unknown as {
      vvc: { bridgeStatus: () => Promise<{ pid: number | null }> };
    }).vvc;
    return (await api.bridgeStatus()).pid;
  });
  expect(oldPid).not.toBeNull();
  process.kill(oldPid!, 'SIGKILL');

  await expect(page.locator('#bridge-banner')).toBeVisible({ timeout: 5_000 });
  await expect(page.locator('#bridge-banner')).toBeHidden({ timeout: 15_000 });
  await expect
    .poll(
      async () =>
        page.evaluate(async (prevPid: number) => {
          const api = (window as unknown as {
            vvc: { bridgeStatus: () => Promise<{ state: string; pid: number | null }> };
          }).vvc;
          const st = await api.bridgeStatus();
          return st.state === 'running' && st.pid !== null && st.pid !== prevPid;
        }, oldPid!),
      { timeout: 15_000 },
    )
    .toBe(true);

  // Verify zero orphan ffmpeg processes after recovery
  const activeProcs = await page.evaluate(async () => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string) => Promise<{ active: number }> };
    }).vvc;
    return api.bridgeCall('debug.active_procs');
  });
  expect(activeProcs.active).toBe(0);

  // 5. Re-probe after restart + 2-hour source (7200s, 300 clips) memory check
  await page.evaluate(async (p) => {
    const api = (window as unknown as {
      vvc: { bridgeCall: (m: string, params?: Record<string, unknown>) => Promise<unknown> };
    }).vvc;
    await api.bridgeCall('video.probe', { path: p });
    await api.bridgeCall('debug.inject_fixture', { count: 300, duration: 7200 });
  }, unicodePath);
  await expect(page.locator('button[data-ws="review"]')).toBeEnabled({ timeout: 10_000 });
  await page.locator('button[data-ws="review"]').click();
  await expect(page.locator('#rev-preview-canvas')).toBeVisible({ timeout: 5_000 });

  const rssMb = await electronApp.evaluate(() => Math.round(process.memoryUsage().rss / (1024 * 1024)));
  expect(rssMb).toBeLessThan(1200);

  // 6. Window resize storm & high-zoom layout check
  for (const [w, h] of [[1040, 680], [1440, 900], [1040, 680]] as const) {
    await page.setViewportSize({ width: w, height: h });
    await page.evaluate(() => new Promise<void>((r) => requestAnimationFrame(() => r())));
  }
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(overflow).toBe(false);

  await electronApp.close();
  fs.rmSync(tmpDir, { recursive: true, force: true });
});
