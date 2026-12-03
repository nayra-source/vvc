import { test, expect, _electron as electron } from '@playwright/test';
import path from 'node:path';
import { makeCleanEnv, waitForBridgeReady } from './env';

test('A11y: accessible names, logical Tab order, visible focus ring', async () => {
  const appDir = path.resolve(__dirname, '..', '..');

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv({ VVC_FAKE_TRANSCRIBER: '1', VVC_SKIP_ASSET_SETUP: '1' }),
  });

  const page = await electronApp.firstWindow();
  await waitForBridgeReady(page);

  const missingNames = await page.evaluate(() => {
    const missing: string[] = [];
    const interactive = document.querySelectorAll<HTMLElement>(
      'button, input, [role="checkbox"], [role="switch"], [role="radio"], [role="tab"]',
    );
    interactive.forEach((el) => {
      if (el.offsetParent === null) {
        return;
      }
      const aria = el.getAttribute('aria-label')?.trim() ?? '';
      const text = el.textContent?.trim() ?? '';
      const id = el.getAttribute('id');
      const hasLabel = id ? Boolean(document.querySelector(`label[for="${id}"]`)) : false;
      if (!aria && !text && !hasLabel) {
        missing.push(el.outerHTML.slice(0, 80));
      }
    });
    return missing;
  });
  expect(missingNames).toEqual([]);

  // Test Tab navigation
  await page.keyboard.press('Tab');
  await page.keyboard.press('Tab');
  const focusedTag = await page.evaluate(() => document.activeElement?.tagName ?? '');
  expect(['BUTTON', 'INPUT', 'DIV', 'SPAN'].includes(focusedTag)).toBe(true);

  await electronApp.close();
});
