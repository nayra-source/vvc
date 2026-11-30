import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv, waitForBridgeReady } from './env';

test('Downloader E2E & Chain: Paste link, offline reselect, preflight, download+analyze chain, cancel, history, settings, 0 renderer requests', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const shotsDir = path.resolve(appDir, '..', 'docs', 'screenshots');
  fs.mkdirSync(shotsDir, { recursive: true });

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc_dl_e2e_'));
  const mediaDir = path.join(tmpDir, 'media');
  const outDir = path.join(tmpDir, 'downloads');
  fs.mkdirSync(mediaDir, { recursive: true });
  fs.mkdirSync(outDir, { recursive: true });

  const sampleMp4 = path.join(mediaDir, 'sample_dl.mp4');
  execSync(
    `ffmpeg -y -f lavfi -i testsrc2=size=320x240:rate=24:duration=20 -f lavfi -i sine=frequency=440:duration=20 -c:v libx264 -preset ultrafast -pix_fmt yuv420p -c:a aac "${sampleMp4}"`,
    { stdio: 'ignore' },
  );

  const server = http.createServer((req, res) => {
    if (req.url === '/slow.mp4') {
      const buf = fs.readFileSync(sampleMp4);
      res.writeHead(200, { 'Content-Type': 'video/mp4', 'Content-Length': buf.length });
      let off = 0;
      const timer = setInterval(() => {
        if (off >= buf.length) {
          clearInterval(timer);
          res.end();
          return;
        }
        res.write(buf.subarray(off, off + 2048));
        off += 2048;
      }, 40);
      req.on('close', () => clearInterval(timer));
      return;
    }
    if (req.url === '/sample_dl.mp4') {
      const buf = fs.readFileSync(sampleMp4);
      res.writeHead(200, { 'Content-Type': 'video/mp4', 'Content-Length': buf.length });
      res.end(buf);
      return;
    }
    res.writeHead(404);
    res.end('Not found');
  });

  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  const addr = server.address();
  const port = typeof addr === 'object' && addr ? addr.port : 0;
  const baseUrl = `http://127.0.0.1:${port}`;

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv({ VVC_FAKE_TRANSCRIBER: '1' }),
  });

  const rendererNetRequests: string[] = [];
  try {
    const page = await electronApp.firstWindow();
    page.on('request', (req) => {
      const u = req.url();
      if (u.startsWith('http://') || u.startsWith('https://')) {
        rendererNetRequests.push(u);
      }
    });

    await page.setViewportSize({ width: 1040, height: 680 });
    await waitForBridgeReady(page);

    // Configure fast deterministic analysis settings and reset downloader prefs
    await page.evaluate(async () => {
      const api = (window as unknown as {
        vvc: {
          setUiPrefs: (p: Record<string, unknown>) => Promise<unknown>;
          bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<Record<string, unknown>>;
        };
      }).vvc;
      await api.setUiPrefs({ downloader_terms_accepted: false, download_source_mode: 'file' });
      await api.bridgeCall('download.history.clear');
      const s = await api.bridgeCall('settings.get');
      const analysis = (s.analysis as Record<string, unknown>) ?? {};
      analysis.min_duration = 5;
      analysis.max_duration = 15;
      analysis.top_n = 3;
      analysis.min_score = 0;
      await api.bridgeCall('settings.set', { settings: { ...s, analysis } });
    });
    await page.reload();
    await waitForBridgeReady(page);

    // Switch to Paste link mode
    await page.locator('#src-mode-switch button', { hasText: 'Paste link' }).click();
    await expect(page.locator('#dl-url-input')).toBeVisible();
    await page.screenshot({ path: path.join(shotsDir, 'dl_empty.png') });

    // Visual baseline: empty link mode at 1040x680
    await page.mouse.move(0, 0);
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.waitForLoadState('networkidle');
    await page.evaluate(() => document.fonts.ready);
    await expect(page).toHaveScreenshot('dl-empty-1040x680.png', {
      maxDiffPixelRatio: 0.002,
      mask: [page.locator('.vvc-toast-host'), page.locator('#chip-hw-encoder'), page.locator('#chip-hw-whisper'), page.locator('#dl-history-card')],
    });

    // Fetch link
    await page.locator('#dl-url-input').fill(`${baseUrl}/sample_dl.mp4`);
    await page.locator('#dl-fetch-btn').click();
    await expect(page.locator('#dl-summary-card')).toBeVisible({ timeout: 15_000 });
    await expect(page.locator('#dl-summary-title')).toContainText('sample_dl', { timeout: 15_000 });
    await page.screenshot({ path: path.join(shotsDir, 'dl_fetched.png') });

    // Folder empty & Download disabled
    await expect(page.locator('#dl-folder-input')).toHaveValue('');
    await expect(page.locator('#dl-start-btn')).toBeDisabled();
    await expect(page.locator('#dl-disabled-reason')).toBeVisible();

    // Format cards show/hide ProRes profile
    await page.locator('.dl-format-card[data-mode="prores"]').click();
    await expect(page.locator('#dl-prores-profile-wrap')).toBeVisible();
    await page.locator('.dl-format-card[data-mode="original_mkv"]').click();
    await expect(page.locator('#dl-prores-profile-wrap')).toHaveCount(0);
    await page.locator('.dl-format-card[data-mode="auto"]').click();

    // Accept first-use notice
    await page.locator('#dl-review-notice-btn').click();
    await page.locator('button', { hasText: 'I understand' }).click();

    // Set folder
    await page.locator('#dl-folder-input').fill(outDir);
    await page.locator('#dl-folder-input').press('Tab');
    await expect(page.locator('#dl-start-btn')).toBeEnabled({ timeout: 5_000 });
    await page.screenshot({ path: path.join(shotsDir, 'dl_ready.png') });

    // Cancel mid-download MUST NOT start analysis even if Download and analyze was clicked
    await page.locator('#dl-url-input').fill(`${baseUrl}/slow.mp4`);
    await page.locator('#dl-fetch-btn').click();
    await expect(page.locator('#dl-summary-title')).toContainText('slow', { timeout: 15_000 });
    await expect(page.locator('#dl-folder-input')).toHaveValue('');
    await page.locator('#dl-folder-input').fill(outDir);
    await page.locator('#dl-folder-input').press('Tab');
    await expect(page.locator('#dl-start-analyze-btn')).toBeEnabled({ timeout: 5_000 });
    await page.locator('#dl-start-analyze-btn').click();
    await expect(page.locator('#task-cancel-btn')).toBeVisible({ timeout: 5_000 });
    expect(await page.locator('[role="progressbar"]').count()).toBe(1);
    await page.locator('#task-cancel-btn').click();
    await expect(page.locator('#task-cancel-btn')).toBeHidden({ timeout: 10_000 });
    // Verify we stayed in Source (analysis did NOT start)
    await expect(page.locator('#ws-title')).toContainText('Source');

    // Download and analyze chain: download -> auto-probe -> Analyze -> Review shows clips
    await page.locator('#dl-url-input').fill(`${baseUrl}/sample_dl.mp4`);
    await page.locator('#dl-fetch-btn').click();
    await expect(page.locator('#dl-summary-title')).toContainText('sample_dl', { timeout: 15_000 });
    await page.locator('#dl-folder-input').fill(outDir);
    await page.locator('#dl-folder-input').press('Tab');
    await expect(page.locator('#dl-start-analyze-btn')).toBeEnabled({ timeout: 5_000 });
    await page.locator('#dl-start-analyze-btn').click();

    // Wait for chain to auto-switch to Analyze and finish into Review
    await expect(page.locator('button[data-ws="review"]')).toBeEnabled({ timeout: 30_000 });
    await page.locator('button[data-ws="review"]').click();
    await expect(page.locator('.rev-clip-card').first()).toBeVisible({ timeout: 10_000 });
    // Project chip tooltip carries origin "from link"
    const chipTitle = await page.locator('#chip-project').getAttribute('title');
    expect(chipTitle).toContain('from link');

    // Return to Source -> Paste link at 1440x900
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.locator('button[data-ws="source"]').click();
    await expect(page.locator('#dl-history-card')).toBeVisible();
    await expect(page.locator('#dl-exists-chip')).toBeVisible({ timeout: 5_000 });
    await expect(page.locator('#dl-use-existing-btn')).toBeVisible();
    await page.screenshot({ path: path.join(shotsDir, 'dl_1440.png') });

    // Visual baseline: ready state at 1440x900
    await page.mouse.move(0, 0);
    await page.evaluate(() => {
      (document.activeElement as HTMLElement | null)?.blur();
      const ws = document.getElementById('workspace-scroll');
      if (ws) ws.scrollTop = 0;
    });
    await page.waitForLoadState('networkidle');
    await page.evaluate(() => document.fonts.ready);
    await expect(page).toHaveScreenshot('dl-fetched-1440x900.png', {
      maxDiffPixelRatio: 0.002,
      mask: [
        page.locator('.vvc-toast-host'),
        page.locator('#chip-hw-encoder'),
        page.locator('#chip-hw-whisper'),
        page.locator('#chip-project'),
        page.locator('#dl-url-input'),
        page.locator('#dl-folder-input'),
        page.locator('#dl-history-card'),
      ],
    });

    // Settings -> Downloader section
    await page.locator('#ribbon-setup-btn').click();
    await expect(page.locator('#setup-dl-status')).toHaveText(/yt-dlp|Version \d{4}\./, { timeout: 10_000 });
    await page.screenshot({ path: path.join(shotsDir, 'dl_settings.png') });
    await page.keyboard.press('Escape');

    // Assert zero renderer network requests
    expect(rendererNetRequests).toEqual([]);
  } finally {
    await electronApp.close();
    server.close();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
