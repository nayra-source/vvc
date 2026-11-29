import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { makeCleanEnv, waitForBridgeReady } from './env';

test('Phase 1 boot: handshake, hardware chips, CSP, reconnect, clean exit', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const screenshotPath = path.resolve(appDir, '..', 'docs', 'screenshots', 'p1_shell.png');
  fs.mkdirSync(path.dirname(screenshotPath), { recursive: true });

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv(),
  });

  const consoleErrors: string[] = [];
  const cspViolations: string[] = [];
  const externalRequests: string[] = [];

  const page = await electronApp.firstWindow();
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text());
    }
  });
  page.on('pageerror', (err) => {
    consoleErrors.push(err.message);
  });
  page.on('request', (req) => {
    const url = req.url();
    if (!url.startsWith('file://') && !url.startsWith('vvc-media://') && !url.startsWith('data:')) {
      externalRequests.push(url);
    }
  });

  await page.evaluate(() => {
    document.addEventListener('securitypolicyviolation', (e) => {
      (window as unknown as { __csp?: string[] }).__csp = [
        ...((window as unknown as { __csp?: string[] }).__csp ?? []),
        `${e.violatedDirective}:${e.blockedURI}`,
      ];
    });
  });

  // 1. Wait for bridge handshake & real hardware chips
  await waitForBridgeReady(page);
  const hwChip = page.locator('#chip-hw-encoder');
  const hwText = await hwChip.innerText();
  expect(hwText).toMatch(/^(Fast Export · GPU|Standard Export · CPU|Setup Needed|Encode · |GPU · |CPU · |Tools Missing)/);

  const whisperChip = page.locator('#chip-hw-whisper');
  await expect(whisperChip).toHaveText(/Whisper|Speech AI/);

  // 2. Capture screenshot
  await page.screenshot({ path: screenshotPath });

  // 3. Kill Python sidecar and verify "Reconnecting…" + automatic recovery
  const statusBefore = await page.evaluate(async () => {
    const api = (window as unknown as { vvc: { bridgeStatus: () => Promise<{ pid: number | null }> } }).vvc;
    return api.bridgeStatus();
  });
  expect(statusBefore.pid).not.toBeNull();
  const oldPid = statusBefore.pid!;

  process.kill(oldPid, 'SIGKILL');

  const banner = page.locator('#bridge-banner');
  await expect(banner).toBeVisible({ timeout: 5_000 });
  await expect(banner).toContainText('Reconnecting…');

  // Wait for recovery
  await expect(banner).toBeHidden({ timeout: 15_000 });
  await expect
    .poll(
      async () =>
        page.evaluate(async () => {
          const api = (window as unknown as { vvc: { bridgeStatus: () => Promise<{ pid: number | null; state: string }> } }).vvc;
          const st = await api.bridgeStatus();
          return st.state === 'running' && st.pid !== null ? st.pid : null;
        }),
      { timeout: 15_000 },
    )
    .toBeGreaterThan(0);
  const statusAfter = await page.evaluate(async () => {
    const api = (window as unknown as { vvc: { bridgeStatus: () => Promise<{ pid: number | null; state: string }> } }).vvc;
    return api.bridgeStatus();
  });
  expect(statusAfter.state).toBe('running');
  expect(statusAfter.pid).not.toBeNull();
  expect(statusAfter.pid).not.toBe(oldPid);

  const recordedCsp = await page.evaluate(() => (window as unknown as { __csp?: string[] }).__csp ?? []);
  cspViolations.push(...recordedCsp);

  expect(consoleErrors).toEqual([]);
  expect(cspViolations).toEqual([]);
  expect(externalRequests).toEqual([]);

  const finalPid = statusAfter.pid!;
  await electronApp.close();

  // 4. Verify no orphan Python bridge process remains
  await expect
    .poll(
      () => {
        try {
          execSync(`ps -p ${finalPid}`, { stdio: 'ignore' });
          return true;
        } catch {
          return false;
        }
      },
      { timeout: 5_000 },
    )
    .toBe(false);
});
