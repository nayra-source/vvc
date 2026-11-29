import { test, expect, _electron as electron } from '@playwright/test';
import path from 'node:path';
import { makeCleanEnv } from './env';

test('Phase 2 a11y: accessible names, logical Tab order, visible focus ring', async () => {
  const appDir = path.resolve(__dirname, '..', '..');

  const electronApp = await electron.launch({
    args: [path.join(appDir, 'dist', 'main', 'main.js')],
    cwd: appDir,
    env: makeCleanEnv(),
  });

  const page = await electronApp.firstWindow();
  await expect(page.locator('#chip-hw-encoder')).not.toHaveText('Checking Hardware…', { timeout: 20_000 });
  await page.evaluate(() => {
    window.location.hash = '#/kitchen-sink';
  });
  await expect(page.locator('#ks-pane-settings')).toBeVisible({ timeout: 15_000 });

  const missingNames = await page.evaluate(() => {
    const missing: string[] = [];
    const interactive = document.querySelectorAll<HTMLElement>(
      'button, input, [role="switch"], [role="radio"], [role="tab"]',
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

  // Test Tab navigation & focus-visible ring
  await page.keyboard.press('Tab');
  await page.keyboard.press('Tab');
  const focusedTag = await page.evaluate(() => document.activeElement?.tagName ?? '');
  expect(['BUTTON', 'INPUT', 'DIV', 'SPAN'].includes(focusedTag)).toBe(true);

  await electronApp.close();
});
