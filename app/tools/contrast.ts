interface Rgb {
  r: number;
  g: number;
  b: number;
}

const TOKENS = {
  bgApp: '#0f0f11',
  bgHeader: '#090a0b',
  bgSurface: '#131415',
  bgSurface2: '#151517',
  accent: '#e5614a',
  text: '#f6f6f6',
  textMuted: '#a6a6a6',
  textInactive: '#949494',
  textOnBadge: '#191919',
  textWhite: '#ffffff',
  ok: '#8fbf5a',
  warn: '#e5614a',
} as const;

function hexToRgb(hex: string): Rgb {
  const clean = hex.replace('#', '');
  return {
    r: Number.parseInt(clean.slice(0, 2), 16),
    g: Number.parseInt(clean.slice(2, 4), 16),
    b: Number.parseInt(clean.slice(4, 6), 16),
  };
}

function relativeLuminance(rgb: Rgb): number {
  const toLinear = (v: number): number => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * toLinear(rgb.r) + 0.7152 * toLinear(rgb.g) + 0.0722 * toLinear(rgb.b);
}

function contrastRatio(fg: Rgb, bg: Rgb): number {
  const l1 = relativeLuminance(fg);
  const l2 = relativeLuminance(bg);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

interface PairCheck {
  name: string;
  fg: Rgb;
  bg: Rgb;
  minRatio: number;
}

const checks: PairCheck[] = [
  { name: 'Primary text on app bg (#f6f6f6 on #0f0f11)', fg: hexToRgb(TOKENS.text), bg: hexToRgb(TOKENS.bgApp), minRatio: 4.5 },
  { name: 'Primary text on surface (#f6f6f6 on #131415)', fg: hexToRgb(TOKENS.text), bg: hexToRgb(TOKENS.bgSurface), minRatio: 4.5 },
  { name: 'Primary text on surface-2 (#f6f6f6 on #151517)', fg: hexToRgb(TOKENS.text), bg: hexToRgb(TOKENS.bgSurface2), minRatio: 4.5 },
  { name: 'Muted text on app bg (#a6a6a6 on #0f0f11)', fg: hexToRgb(TOKENS.textMuted), bg: hexToRgb(TOKENS.bgApp), minRatio: 4.5 },
  { name: 'Muted text on surface-2 (#a6a6a6 on #151517)', fg: hexToRgb(TOKENS.textMuted), bg: hexToRgb(TOKENS.bgSurface2), minRatio: 4.5 },
  { name: 'Inactive step label on header (#949494 on #090a0b)', fg: hexToRgb(TOKENS.textInactive), bg: hexToRgb(TOKENS.bgHeader), minRatio: 4.5 },
  { name: 'Badge text on Great (#191919 on #8fbf5a)', fg: hexToRgb(TOKENS.textOnBadge), bg: hexToRgb(TOKENS.ok), minRatio: 4.5 },
  { name: 'Badge text on Good (#191919 on #e5614a)', fg: hexToRgb(TOKENS.textOnBadge), bg: hexToRgb(TOKENS.warn), minRatio: 4.5 },
  { name: 'Button label (large/bold) on accent (#ffffff on #e5614a)', fg: hexToRgb(TOKENS.textWhite), bg: hexToRgb(TOKENS.accent), minRatio: 3.0 },
];

let failed = false;
for (const c of checks) {
  const ratio = contrastRatio(c.fg, c.bg);
  const ok = ratio >= c.minRatio;
  console.log(`${ok ? 'PASS' : 'FAIL'} [${ratio.toFixed(2)}:1 >= ${c.minRatio}:1] ${c.name}`);
  if (!ok) {
    failed = true;
  }
}

if (failed) {
  process.exit(1);
}
console.log('All contrast checks passed.');
