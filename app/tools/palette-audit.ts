import fs from 'node:fs';
import path from 'node:path';

const ALLOWED_HEX = new Set([
  '#E9F1FA',
  '#00ABE4',
  '#FFFFFF',
  '#0F2237',
  '#4A5D73',
  '#7A8BA0',
  '#D5E2F0',
  '#BCD0E4',
  '#0097CB',
  '#0084B3',
  '#00729A',
  '#1E9E6A',
  '#C98A0B',
  '#D64550',
]);

// Named CSS colours that must never be used in place of design tokens.
const DISALLOWED_NAMED_COLORS =
  /\b(?:black|white|gray|grey|red|blue|green|yellow|orange|purple|pink|brown|cyan|magenta|silver|maroon|olive|lime|aqua|teal|navy|fuchsia)\b/i;

const COLOR_PROP_RE =
  /(?:^|[;{]\s*)(?:color|background|background-color|border-color|border-top-color|border-right-color|border-bottom-color|border-left-color|outline-color|fill|stroke|accent-color|scrollbar-color|caret-color)\s*:\s*([^;}{]+)/gi;

export function auditCssContent(content: string, fileLabel: string): string[] {
  const errors: string[] = [];
  // Strip comments so prose doesn't trigger false positives.
  const stripped = content.replace(/\/\*[\s\S]*?\*\//g, '');

  const hexMatches = stripped.match(/#[0-9a-fA-F]{3,8}\b/g) ?? [];
  for (const hex of hexMatches) {
    const upper = hex.toUpperCase();
    if (!ALLOWED_HEX.has(upper)) {
      errors.push(`Disallowed hex color ${hex} in ${fileLabel}`);
    }
  }

  if (fileLabel !== 'tokens.css' && /(?:rgba?|hsla?)\(/i.test(stripped)) {
    errors.push(`Raw rgb()/rgba()/hsl()/hsla() found outside tokens.css in ${fileLabel}`);
  }

  // Check colour properties (including inside ::-webkit-*, ::-moz-*, ::placeholder, ::selection)
  let match: RegExpExecArray | null;
  COLOR_PROP_RE.lastIndex = 0;
  while ((match = COLOR_PROP_RE.exec(stripped)) !== null) {
    const value = match[1]?.trim() ?? '';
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
