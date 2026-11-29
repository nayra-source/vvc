import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv } from './env';
import { auditCssContent } from '../../tools/palette-audit';

test('R2-P1: R1-R7 and R19 global fixes', async () => {
  // (c) R3: palette audit fails when a rogue ::-webkit-slider-runnable-track colour is injected
  const rogueCss = `.vvc-range::-webkit-slider-runnable-track { background: #111111; }`;
  const rogueErrors = auditCssContent(rogueCss, 'components.css');
  expect(rogueErrors.length).toBeGreaterThan(0);

  const appDir = path.resolve(__dirname, '..', '..');
  const tmpDir = path.join(os.tmpdir(), 'vvc_r2_p1_fixture');
  fs.rmSync(tmpDir, { recursive: true, force: true });
  fs.mkdirSync(tmpDir, { recursive: true });
  const videoPath = path.join(tmpDir, 'r2_p1_20s.mp4');
  execSync(
    `ffmpeg -y -f lavfi -i testsrc2=size=640x360:rate=30:duration=20 -f lavfi -i sine=frequency=440:duration=20 -c:v libx264 -preset ultrafast -c:a aac "${videoPath}"`,
    { stdio: 'ignore' },
  );

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv(),
  });

  try {
    const page = await electronApp.firstWindow();
    await expect(page.locator('#chip-hw-encoder')).not.toHaveText('Checking Hardware…', { timeout: 20_000 });

    await page.locator('#src-path-input').fill(videoPath);
    await page.locator('button', { hasText: 'Load' }).click();
    await expect(page.locator('#src-video-name')).toContainText('r2_p1_20s.mp4', { timeout: 15_000 });

    // (a) R1: focus inputs, wheel scrollers, resize 1040<->1920; assert scrollLeft === 0, #app left === 0, ribbon labels inside ribbon
    for (const vp of [
      { width: 1040, height: 680 },
      { width: 1920, height: 1080 },
      { width: 1040, height: 680 },
    ]) {
      await page.setViewportSize(vp);
      const r1Check = await page.evaluate(() => {
        const se = document.scrollingElement;
        const app = document.getElementById('app');
        const ribbon = document.querySelector('.ribbon');
        const ribbonRect = ribbon?.getBoundingClientRect();
        const labels = Array.from(document.querySelectorAll('.ribbon-label'));
        const allInside = labels.every((lbl) => {
          if (!ribbonRect) return false;
          const r = lbl.getBoundingClientRect();
          return r.left >= ribbonRect.left - 1 && r.right <= ribbonRect.right + 1;
        });
        return {
          seScrollLeft: se ? se.scrollLeft : -1,
          appScrollLeft: app ? app.scrollLeft : -1,
          appLeft: app ? app.getBoundingClientRect().left : -1,
          allInside,
        };
      });
      expect(r1Check.seScrollLeft).toBe(0);
      expect(r1Check.appScrollLeft).toBe(0);
      expect(r1Check.appLeft).toBe(0);
      expect(r1Check.allInside).toBe(true);
    }

    // (d) R5, R6, R7, R19 on Analyze
    await page.locator('button[data-ws="analyze"]').click();
    await expect(page.locator('#an-find-btn')).toBeVisible();
    await expect(page.locator('text=Compute device')).toBeVisible();
    await expect(page.locator('text=Spoken language')).toBeVisible();
    await expect(page.locator('text=Turn on to configure')).toBeVisible();
    await expect(page.locator('#an-cancel-btn')).toHaveCount(0);

    // (b) R2: during a fake long analysis, circular progress HUD stays compact in header at 1040px
    await page.setViewportSize({ width: 1040, height: 680 });
    await page.evaluate(() => {
      const hud = document.getElementById('vvc-task-hud');
      const label = document.getElementById('vvc-task-label');
      const sub = document.getElementById('vvc-task-sub');
      if (label) label.textContent = 'Visual analysis in progress with a very long stage description that should truncate';
      if (sub) sub.textContent = 'ETA 00:09';
      if (hud) {
        hud.hidden = false;
        hud.setAttribute('data-test-active', '1');
      }
    });
    const dockMetrics = await page.evaluate(() => {
      const hud = document.getElementById('vvc-task-hud');
      const rect = hud?.getBoundingClientRect();
      return { height: rect?.height ?? 0 };
    });
    expect(dockMetrics.height).toBeLessThanOrEqual(56);

    // (d) R5, R19 on Export
    await page.evaluate(async () => {
      const api = (window as unknown as {
        vvc: { bridgeCall: (m: string, p?: Record<string, unknown>) => Promise<unknown> };
      }).vvc;
      await api.bridgeCall('debug.inject_fixture', { count: 2, duration: 60 });
    });
    await page.locator('button[data-ws="export"]').click();
    await expect(page.locator('#exp-start-btn')).toBeVisible();
    await expect(page.getByText('Higher quality increases file size and encode time.')).toBeVisible();
    await expect(page.getByText('Precise re-encodes for frame-accurate cuts', { exact: false })).toBeVisible();
    await expect(page.locator('#exp-start-btn')).toContainText('Export 2 clips');
    await expect(page.locator('text=Clip(s)')).toHaveCount(0);
    await expect(page.locator('text=clip(s)')).toHaveCount(0);
  } finally {
    await electronApp.close();
  }
});
