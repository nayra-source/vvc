import { test, expect, _electron as electron } from '@playwright/test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeCleanEnv, waitForBridgeReady } from './env';

test('Human-friendly error messages: corrupt video, offline download, and Copy details modal', async () => {
  test.setTimeout(120_000);
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc-e2e-errors-'));
  const corruptVideo = path.join(tmpDir, 'corrupt.mp4');
  fs.writeFileSync(corruptVideo, Buffer.from('not-a-real-mp4-file'));

  const appDir = path.resolve(__dirname, '..', '..');
  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv({
      VVC_SKIP_ASSET_SETUP: '1',
    }),
  });

  try {
    const page = await electronApp.firstWindow();
    await page.setViewportSize({ width: 1280, height: 800 });
    await waitForBridgeReady(page);
    await expect(page.locator('#vvc-splash')).toBeHidden({ timeout: 8_000 });

    // 1. Open corrupt/unsupported video -> friendly toast + Copy details modal
    await electronApp.evaluate(({ dialog }, vp) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [vp] });
    }, corruptVideo);

    const modKey = process.platform === 'darwin' ? 'Meta' : 'Control';
    await page.keyboard.press(`${modKey}+o`);

    const toast = page.locator('.vvc-toast--danger').first();
    await expect(toast).toBeVisible({ timeout: 10_000 });
    const toastText = await toast.innerText();
    expect(toastText).not.toMatch(/Error invoking remote method|Traceback|moov atom|VVCError/i);

    // Click Details on toast -> alertdialog opens with Copy details & Open logs folder
    await toast.locator('.vvc-toast__action').click();
    const errModal = page.locator('.vvc-error-modal-backdrop .vvc-modal');
    await expect(errModal).toBeVisible({ timeout: 5_000 });
    await expect(errModal).toHaveAttribute('role', 'alertdialog');
    await expect(errModal.locator('button:has-text("Open logs folder")')).toBeVisible();

    await errModal.locator('button:has-text("Copy details")').click();
    const copied = await electronApp.evaluate(({ clipboard }) => clipboard.readText());
    expect(copied).toMatch(/Code:\s+\w+/);
    expect(copied).toMatch(/Technical details:/);

    await errModal.locator('.vvc-modal__close').click();
    await expect(errModal).toBeHidden();

    // 2. Invalid/unreachable link download -> friendly error in download modal
    const urlInput = page.locator('#src-url-input, input[placeholder*="link" i]').first();
    if (await urlInput.isVisible()) {
      await urlInput.fill('https://127.0.0.1:1/unreachable-video.mp4');
      await page.locator('button:has-text("Download")').first().click();
      await page.waitForTimeout(1500);
      const bodyText = await page.locator('body').innerText();
      expect(bodyText).not.toMatch(/Error invoking remote method|Traceback|yt-dlp|ConnectionRefusedError/i);
    }

    // 3. Bridge RPC error via direct IPC call -> formatted cleanly without raw IPC prefix
    const rpcErr = await page.evaluate(async () => {
      try {
        await (window as unknown as { vvc: { bridgeCall: (m: string, p: Record<string, unknown>) => Promise<unknown> } }).vvc.bridgeCall('analysis.start', { path: '' });
        return null;
      } catch (e) {
        return e instanceof Error ? e.message : String(e);
      }
    });
    expect(rpcErr).toBeTruthy();
    expect(rpcErr).toContain('VVC_ERR:');
  } finally {
    await electronApp.close();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
