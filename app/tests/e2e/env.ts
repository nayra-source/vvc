export function makeCleanEnv(extra: Record<string, string> = {}): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(process.env)) {
    if (v !== undefined && k !== 'ELECTRON_RUN_AS_NODE') {
      out[k] = v;
    }
  }
  return { ...out, VVC_ENABLE_TEST_FIXTURES: '1', ...extra };
}
