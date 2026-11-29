import fs from 'node:fs';
import path from 'node:path';
import { ICON_PATHS, iconMarkup, type IconName } from '../src/renderer/icons/paths';

const names = Object.keys(ICON_PATHS) as IconName[];
const sizes = [16, 20, 24];

const rows = names
  .map((name) => {
    const whiteCells = sizes
      .map((s) => `<span class="cell cell--white" title="${name} ${s}px">${iconMarkup(name, s)}</span>`)
      .join('');
    const blueCells = sizes
      .map((s) => `<span class="cell cell--blue" title="${name} ${s}px">${iconMarkup(name, s)}</span>`)
      .join('');
    return `
      <tr>
        <td class="name">${name}</td>
        <td>${whiteCells}</td>
        <td>${blueCells}</td>
      </tr>
    `;
  })
  .join('\n');

const html = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>VVC Icon Gallery (${names.length} icons)</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; margin: 24px; color: #0F2237; background: #E9F1FA; }
  h1 { font-size: 18px; margin-bottom: 12px; }
  table { border-collapse: collapse; width: 100%; background: #fff; border: 1px solid #D5E2F0; border-radius: 8px; overflow: hidden; }
  th, td { padding: 8px 12px; border-bottom: 1px solid #D5E2F0; text-align: left; }
  th { background: #E9F1FA; font-size: 12px; }
  .name { font-family: monospace; font-size: 12px; width: 180px; }
  .cell { display: inline-flex; align-items: center; justify-content: center; width: 34px; height: 34px; border-radius: 6px; margin-right: 6px; }
  .cell--white { background: #FFFFFF; border: 1px solid #D5E2F0; color: #0F2237; }
  .cell--blue { background: #E9F1FA; border: 1px solid #BCD0E4; color: #00729A; }
</style>
</head>
<body>
  <h1>Viral Video Clipper — Original SVG Icon Gallery (${names.length} icons at 16 / 20 / 24 px)</h1>
  <table>
    <thead>
      <tr><th>Name</th><th>On White (#FFFFFF)</th><th>On Light Blue (#E9F1FA)</th></tr>
    </thead>
    <tbody>
      ${rows}
    </tbody>
  </table>
</body>
</html>`;

const outPath = path.resolve(__dirname, '..', '..', '..', 'docs', 'icons.html');
fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, html, 'utf-8');
console.log(`Generated ${outPath} with ${names.length} icons.`);
