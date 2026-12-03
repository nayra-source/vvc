import { test, expect, _electron as electron } from '@playwright/test';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { makeCleanEnv, waitForBridgeReady } from './env';

test('Boot: bridge handshake, 3-step header, CSP, reconnect, clean exit', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const screenshotPath = path.resolve(appDir, '..', 'docs', 'screenshots', 'p1_shell.png');
  fs.mkdirSync(path.dirname(screenshotPath), { recursive: true });

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv({ VVC_FAKE_TRANSCRIBER: '1', VVC_SKIP_ASSET_SETUP: '1' }),
  });

  const consoleErrors: string[] = [];
  const cspViolations: string[] = [];
  const externalRequests: string[] = [];

  const page = await electronApp.firstWindow();
  await page.setViewportSize({ width: 1440, height: 810 });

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

  // 1. Wait for bridge handshake & 3-step UI shell
  await waitForBridgeReady(page);
  await expect(page.locator('.app-header')).toBeVisible();
  await expect(page.locator('.stepper__step')).toHaveCount(3);
  await expect(page.locator('#dl-url-input')).toBeVisible();
  await expect(page.locator('#btn-create-clips')).toBeDisabled();

  // 2. Capture screenshot
  await page.screenshot({ path: screenshotPath });

  // 3. Kill Python sidecar and verify automatic recovery
  const statusBefore = await page.evaluate(async () => {
    const api = (window as unknown as { vvc: { bridgeStatus: () => Promise<{ pid: number | null }> } }).vvc;
    return api.bridgeStatus();
  });
  expect(statusBefore.pid).not.toBeNull();
  const oldPid = statusBefore.pid!;

  process.kill(oldPid, 'SIGKILL');

  await expect
    .poll(
      async () =>
        page.evaluate(async (prevPid) => {
          const api = (window as unknown as { vvc: { bridgeStatus: () => Promise<{ pid: number | null; state: string }> } }).vvc;
          const st = await api.bridgeStatus();
          return st.state === 'running' && st.pid !== null && st.pid !== prevPid ? st.pid : null;
        }, oldPid),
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
