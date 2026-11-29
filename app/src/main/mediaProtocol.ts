import { protocol } from 'electron';
import fs from 'node:fs';
import path from 'node:path';
import { Readable } from 'node:stream';

const allowedPaths = new Set<string>();

const MIME_TYPES: Record<string, string> = {
  '.mp4': 'video/mp4',
  '.m4v': 'video/mp4',
  '.mov': 'video/quicktime',
  '.webm': 'video/webm',
  '.mkv': 'video/x-matroska',
  '.avi': 'video/x-msvideo',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.webp': 'image/webp',
};

export function allowMediaPath(filePath: string): void {
  try {
    const resolved = fs.realpathSync(path.resolve(filePath));
    allowedPaths.add(resolved);
  } catch {
    allowedPaths.add(path.resolve(filePath));
  }
}

export function isMediaPathAllowed(resolvedPath: string): boolean {
  return allowedPaths.has(resolvedPath);
}

export function registerMediaProtocolSchema(): void {
  protocol.registerSchemesAsPrivileged([
    {
      scheme: 'vvc-media',
      privileges: {
        standard: true,
        secure: true,
        supportFetchAPI: true,
        stream: true,
      },
    },
  ]);
}

function parseUrlToLocalPath(rawUrl: string): string | null {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== 'vvc-media:') {
      return null;
    }
    const rawPath = decodeURIComponent(parsed.pathname);
    if (rawPath.includes('..')) {
      return null;
    }
    // On Windows vvc-media://local/C:/... -> strip leading slash before drive letter
    const normalized = process.platform === 'win32' && /^\/[A-Za-z]:/.test(rawPath)
      ? rawPath.slice(1)
      : rawPath;
    return path.resolve(normalized);
  } catch {
    return null;
  }
}

export function installMediaProtocolHandler(): void {
  protocol.handle('vvc-media', async (request) => {
    const candidate = parseUrlToLocalPath(request.url);
    if (!candidate) {
      return new Response('Bad Request', { status: 400 });
    }

    let resolved: string;
    try {
      resolved = fs.realpathSync(candidate);
    } catch {
      return new Response('Not Found', { status: 404 });
    }

    if (!isMediaPathAllowed(resolved)) {
      return new Response('Forbidden', { status: 403 });
    }

    let stat: fs.Stats;
    try {
      stat = fs.statSync(resolved);
    } catch {
      return new Response('Not Found', { status: 404 });
    }

    if (!stat.isFile()) {
      return new Response('Not Found', { status: 404 });
    }

    const ext = path.extname(resolved).toLowerCase();
    const contentType = MIME_TYPES[ext] ?? 'application/octet-stream';
    const total = stat.size;
    const rangeHeader = request.headers.get('range');

    if (rangeHeader) {
      const match = /^bytes=(\d*)-(\d*)$/.exec(rangeHeader.trim());
      if (!match) {
        return new Response('Range Not Satisfiable', {
          status: 416,
          headers: { 'Content-Range': `bytes */${total}` },
        });
      }
      const start = match[1] ? Number.parseInt(match[1], 10) : 0;
      const end = match[2] ? Math.min(total - 1, Number.parseInt(match[2], 10)) : total - 1;
      if (Number.isNaN(start) || Number.isNaN(end) || start > end || start >= total) {
        return new Response('Range Not Satisfiable', {
          status: 416,
          headers: { 'Content-Range': `bytes */${total}` },
        });
      }

      const chunkSize = end - start + 1;
      const nodeStream = fs.createReadStream(resolved, { start, end });
      const webStream = Readable.toWeb(nodeStream) as unknown as ReadableStream<Uint8Array>;

      return new Response(webStream, {
        status: 206,
        headers: {
          'Content-Type': contentType,
          'Content-Range': `bytes ${start}-${end}/${total}`,
          'Accept-Ranges': 'bytes',
          'Content-Length': String(chunkSize),
        },
      });
    }

    const nodeStream = fs.createReadStream(resolved);
    const webStream = Readable.toWeb(nodeStream) as unknown as ReadableStream<Uint8Array>;
    return new Response(webStream, {
      status: 200,
      headers: {
        'Content-Type': contentType,
        'Accept-Ranges': 'bytes',
        'Content-Length': String(total),
      },
    });
  });
}
