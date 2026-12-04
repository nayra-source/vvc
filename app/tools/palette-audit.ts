import fs from 'node:fs';
import path from 'node:path';

const ALLOWED_HEX = new Set([
  '#0F0F11',
  '#090A0B',
  '#131415',
  '#151517',
  '#101012',
  '#161617',
  '#111113',
  '#1B1C20',
  '#1C1C1E',
  '#2A2A2C',
  '#303032',
  '#3A3A3D',
  '#000000',
  '#26262A',
  '#1F1F20',
  '#2E2E30',
  '#2F2F2F',
  '#2E2E2E',
  '#2F2F31',
  '#3A3A3A',
  '#E5E5E5',
  '#E5614A',
  '#EC6F4D',
  '#DE6146',
  '#E63B0E',
  '#FFD400',
  '#F6F6F6',
  '#A6A6A6',
  '#949494',
  '#737373',
  '#191919',
  '#FFFFFF',
  '#8FBF5A',
  '#4EA8DE',
  '#6FCF97',
]);

const DISALLOWED_NAMED_COLORS =
  /\b(?:black|white|gray|grey|red|blue|green|yellow|orange|purple|pink|brown|cyan|magenta|silver|maroon|olive|lime|aqua|teal|navy|fuchsia)\b/i;

const COLOR_PROP_RE =
  /(?:^|[;{]\s*)(?:color|background|background-color|border-color|border-top-color|border-right-color|border-bottom-color|border-left-color|outline-color|fill|stroke|accent-color|scrollbar-color|caret-color)\s*:\s*([^;}{]+)/gi;

export function auditCssContent(content: string, fileLabel: string): string[] {
  const errors: string[] = [];
  const stripped = content.replace(/\/\*[\s\S]*?\*\//g, '');

  const hexMatches = stripped.match(/#[0-9a-fA-F]{3,8}\b/g) ?? [];
  for (const hex of hexMatches) {
    const upper = hex.toUpperCase();
    if (!ALLOWED_HEX.has(upper)) {
      errors.push(`Disallowed hex color ${hex} in ${fileLabel}`);
    }
  }

  let match: RegExpExecArray | null;
  COLOR_PROP_RE.lastIndex = 0;
  while ((match = COLOR_PROP_RE.exec(stripped)) !== null) {
    const value = (match[1]?.trim() ?? '').replace(/var\(--[a-z0-9_-]+\)/gi, '');
    if (DISALLOWED_NAMED_COLORS.test(value)) {
      errors.push(`Disallowed named color "${value}" in ${fileLabel}`);
    }
  }

  return errors;
}

if (require.main === module) {
  const stylesDir = path.resolve(__dirname, '..', '..', 'src', 'renderer', 'styles');
  const files = fs.readdirSync(stylesDir).filter((f) => f.endsWith('.css'));

  let violations = 0;
  for (const file of files) {
    const content = fs.readFileSync(path.join(stylesDir, file), 'utf-8');
    const errs = auditCssContent(content, file);
    for (const err of errs) {
      console.error(err);
      violations += 1;
    }
  }

  if (violations > 0) {
    process.exit(1);
  }
  console.log(`Palette audit passed (${files.length} CSS files checked).`);
}
