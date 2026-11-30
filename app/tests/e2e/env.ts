import { expect, type Page } from '@playwright/test';

export function makeCleanEnv(extra: Record<string, string> = {}): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(process.env)) {
    if (v !== undefined && k !== 'ELECTRON_RUN_AS_NODE') {
      out[k] = v;
    }
  }
  return { ...out, VVC_ENABLE_TEST_FIXTURES: '1', ...extra };
}

export async function waitForBridgeReady(page: Page, timeoutMs = 30_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  let lastStatus: { state: string; pid: number | null; error: string | null; hint: string | null } | null = null;
  while (Date.now() < deadline) {
    const st = await page.evaluate(async () => {
      const api = (
        window as unknown as {
          vvc?: {
            bridgeStatus?: () => Promise<{
              state: string;
              pid: number | null;
              error: string | null;
              hint: string | null;
            }>;
          };
        }
      ).vvc;
      return api?.bridgeStatus ? api.bridgeStatus() : null;
    });
    if (st) {
      lastStatus = st;
      if (st.state === 'failed') {
        throw new Error(
          `Python bridge failed to connect: ${st.error ?? 'unknown error'}${st.hint ? ` (${st.hint})` : ''}`,
        );
      }
      if (st.state === 'running' && st.pid !== null) {
        await expect(page.locator('#chip-hw-encoder')).toHaveAttribute('data-state', 'ready', { timeout: 10_000 });
        return;
      }
    }
    await page.waitForTimeout(150);
  }
  throw new Error(
    `Python bridge did not connect within ${timeoutMs}ms (last status: ${JSON.stringify(lastStatus)})`,
  );
}

export async function openSourceTab(page: Page): Promise<void> {
  const sourceBtn = page.locator('button[data-ws="source"]');
  if (await sourceBtn.isVisible()) {
    await sourceBtn.click();
  }
  const openFileBtn = page.locator('#src-mode-switch button', { hasText: 'Open file' });
  if (await openFileBtn.isVisible()) {
    await openFileBtn.click();
  }
  await expect(page.locator('#src-path-input')).toBeVisible({ timeout: 15_000 });
}
