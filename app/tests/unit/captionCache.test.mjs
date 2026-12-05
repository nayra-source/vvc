/* global process, setTimeout */
import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { createRequire } from 'node:module';
import esbuild from '../../node_modules/esbuild/lib/main.js';

const require = createRequire(import.meta.url);

function loadCaptionCacheModule() {
  const entry = path.resolve(process.cwd(), 'src/renderer/utils/captionCache.ts');
  const out = esbuild.buildSync({
    entryPoints: [entry],
    bundle: true,
    write: false,
    platform: 'node',
    format: 'cjs',
  });
  const code = out.outputFiles[0].text;
  const mod = { exports: {} };
  const fn = new Function('exports', 'require', 'module', code);
  fn(mod.exports, require, mod);
  return mod.exports;
}

const {
  buildCaptionEventsCacheKey,
  CaptionEventsLruCache,
  waitForEventsReady,
  seedCaptionCacheFromBatch,
} = loadCaptionCacheModule();

test('buildCaptionEventsCacheKey ignores position and colors, changes on event inputs', () => {
  const base = {
    videoPath: '/tmp/v.mp4',
    clipId: 1,
    start: 1.0,
    end: 5.0,
    lang: 'en',
    style: {
      position: 'bottom',
      primary_color: '#FFFFFF',
      highlight_color: '#FFD400',
      words_per_line: 4,
      size_ratio: 0.055,
      uppercase: true,
      highlight_active_word: true,
      font: '',
    },
    aspect: '9:16 Vertical',
    fit: 'Crop to fill',
    outputHeight: 0,
  };

  const k1 = buildCaptionEventsCacheKey(base);
  const kPosColor = buildCaptionEventsCacheKey({
    ...base,
    style: { ...base.style, position: 'top', primary_color: '#00FF00', highlight_color: '#FF0000' },
  });
  assert.equal(k1, kPosColor);

  assert.notEqual(k1, buildCaptionEventsCacheKey({ ...base, end: 4.5 }));
  assert.notEqual(k1, buildCaptionEventsCacheKey({ ...base, lang: 'hi-deva' }));
  assert.notEqual(k1, buildCaptionEventsCacheKey({ ...base, style: { ...base.style, words_per_line: 2 } }));
});

test('CaptionEventsLruCache enforces maxEntries and refreshes recency on get', () => {
  const lru = new CaptionEventsLruCache(3);
  const mk = (id) => ({ out_w: 608, out_h: 1080, font_family: 'Noto Sans', events: [{ start: 0, end: 1, line_index: 0, words: [{ text: String(id), start: 0, end: 1, active: true }] }] });

  lru.set('a', mk(1));
  lru.set('b', mk(2));
  lru.set('c', mk(3));
  assert.equal(lru.size, 3);

  // Touch 'a' so 'b' becomes oldest
  assert.ok(lru.get('a'));
  lru.set('d', mk(4));
  assert.equal(lru.size, 3);
  assert.equal(lru.get('b'), undefined);
  assert.ok(lru.get('a'));
  assert.ok(lru.get('c'));
  assert.ok(lru.get('d'));
});

test('waitForEventsReady resolves immediately, on callback, or after timeout without throwing', async () => {
  assert.equal(await waitForEventsReady(() => true, () => () => undefined, 50), true);

  let ready = false;
  let listener = null;
  const p = waitForEventsReady(
    () => ready,
    (cb) => {
      listener = cb;
      return () => { listener = null; };
    },
    500,
  );
  setTimeout(() => {
    ready = true;
    if (listener) listener();
  }, 10);
  assert.equal(await p, true);

  const timedOut = await waitForEventsReady(() => false, () => () => undefined, 15);
  assert.equal(timedOut, false);
});

test('seedCaptionCacheFromBatch populates LRU cache by clip id', () => {
  const lru = new CaptionEventsLruCache(10);
  const clips = [{ id: 1, start: 0.5, end: 3.0 }];
  const batch = {
    '1': { out_w: 608, out_h: 1080, font_family: 'Noto Sans', events: [] },
  };
  const n = seedCaptionCacheFromBatch(lru, '/tmp/v.mp4', clips, 'en', undefined, batch);
  assert.equal(n, 1);
  const k = buildCaptionEventsCacheKey({ videoPath: '/tmp/v.mp4', clipId: 1, start: 0.5, end: 3.0, lang: 'en' });
  assert.ok(lru.get(k));
});
