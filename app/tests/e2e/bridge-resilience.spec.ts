import { test, expect, _electron as electron } from '@playwright/test';
import { execSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv } from './env';

test('Stage 3: Bridge resilience (bad Python, rapid kill/restart, packaged app independence)', async () => {
  const appDir = path.resolve(__dirname, '..', '..');
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc_resil_'));

  // 1. Sidecar exits immediately / bad Python -> zero uncaught exceptions, Setup modal shown
  const badPy = path.join(tmpDir, 'bad_python.sh');
  fs.writeFileSync(badPy, '#!/bin/sh\nexit 1\n', { mode: 0o755 });

  const badApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv({ VVC_PYTHON: badPy }),
  });
  const badPage = await badApp.firstWindow();
  await expect(badPage.locator('#error-banner')).toBeVisible({ timeout: 10_000 });
  const errCount = await badPage.evaluate(async () => {
    const api = (window as unknown as { vvc: { debugMainErrors?: () => Promise<{ count: number }> } }).vvc;
    return (await api.debugMainErrors?.())?.count ?? 0;
  });
  expect(errCount).toBe(0);
  await badApp.close();

  // 2. Rapid kill/restart cycles -> zero uncaught exceptions, recovers cleanly
  const goodApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv(),
  });
  const page = await goodApp.firstWindow();
  await expect(page.locator('#chip-hw-encoder')).not.toHaveText('Checking Hardware…', { timeout: 20_000 });

  for (let i = 0; i < 3; i++) {
    const pid = await page.evaluate(async () => {
      const api = (window as unknown as { vvc: { bridgeStatus: () => Promise<{ pid: number | null }> } }).vvc;
      return (await api.bridgeStatus()).pid;
    });
    expect(pid).not.toBeNull();
    process.kill(pid!, 'SIGKILL');

    // Call bridge immediately while disconnected -> must reject cleanly, never crash main process
    const callErr = await page.evaluate(async () => {
      const api = (window as unknown as { vvc: { bridgeCall: (m: string) => Promise<unknown> } }).vvc;
      try {
        await api.bridgeCall('cache.info');
        return null;
      } catch (e) {
        return e instanceof Error ? e.message : String(e);
      }
    });
    expect(callErr).toMatch(/BridgeUnavailableError|not connected|exited|unavailable/i);

    await expect
      .poll(
        async () =>
          page.evaluate(async (prev: number) => {
            const api = (window as unknown as {
              vvc: { bridgeStatus: () => Promise<{ state: string; pid: number | null }> };
            }).vvc;
            const st = await api.bridgeStatus();
            return st.state === 'running' && st.pid !== null && st.pid !== prev;
          }, pid!),
        { timeout: 15_000 },
      )
      .toBe(true);
  }

  const goodErrCount = await page.evaluate(async () => {
    const api = (window as unknown as { vvc: { debugMainErrors?: () => Promise<{ count: number }> } }).vvc;
    return (await api.debugMainErrors?.())?.count ?? 0;
  });
  expect(goodErrCount).toBe(0);
  await goodApp.close();

  // 3. Packaged-app independence smoke test (if release/mac-arm64 exists)
  const pkgBin = path.join(appDir, 'release', 'mac-arm64', 'Viral Video Clipper.app', 'Contents', 'MacOS', 'Viral Video Clipper');
  if (fs.existsSync(pkgBin)) {
    const child = spawn(pkgBin, ['--headless'], {
      cwd: tmpDir,
      env: { HOME: os.homedir(), PATH: '/usr/bin:/bin' },
      stdio: 'ignore',
    });
    let exitedEarly = false;
    child.once('exit', () => {
      exitedEarly = true;
    });
    await expect.poll(() => child.pid ?? 0, { timeout: 5_000 }).toBeGreaterThan(0);
    expect(exitedEarly).toBe(false);
    expect(child.exitCode).toBeNull();
    child.kill('SIGTERM');
    try {
      execSync(`pkill -f "${pkgBin}"`, { stdio: 'ignore' });
    } catch {
      // Already exited
    }
  }

  fs.rmSync(tmpDir, { recursive: true, force: true });
});
