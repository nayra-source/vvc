import { app, screen } from 'electron';
import fs from 'node:fs';
import path from 'node:path';

export interface WindowBounds {
  width: number;
  height: number;
  x?: number;
  y?: number;
  isMaximized?: boolean;
}

const DEFAULT_BOUNDS: WindowBounds = {
  width: 1240,
  height: 820,
  isMaximized: false,
};

const MIN_WIDTH = 1040;
const MIN_HEIGHT = 680;

function stateFilePath(): string {
  return path.join(app.getPath('userData'), 'window-state.json');
}

export function loadWindowState(): WindowBounds {
  try {
    const raw = fs.readFileSync(stateFilePath(), 'utf-8');
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null) {
      return { ...DEFAULT_BOUNDS };
    }
    const obj = parsed as Record<string, unknown>;
    const width = typeof obj.width === 'number' ? Math.max(MIN_WIDTH, Math.round(obj.width)) : DEFAULT_BOUNDS.width;
    const height = typeof obj.height === 'number' ? Math.max(MIN_HEIGHT, Math.round(obj.height)) : DEFAULT_BOUNDS.height;
    const isMaximized = typeof obj.isMaximized === 'boolean' ? obj.isMaximized : false;

    if (typeof obj.x === 'number' && typeof obj.y === 'number') {
      const posX = obj.x;
      const posY = obj.y;
      const displays = screen.getAllDisplays();
      const visible = displays.some((d) => {
        const b = d.workArea;
        return posX >= b.x - 100 && posX < b.x + b.width - 100 && posY >= b.y - 50 && posY < b.y + b.height - 50;
      });
      if (visible) {
        return { width, height, x: Math.round(posX), y: Math.round(posY), isMaximized };
      }
    }
    return { width, height, isMaximized };
  } catch {
    return { ...DEFAULT_BOUNDS };
  }
}

export function saveWindowState(bounds: WindowBounds): void {
  try {
    const file = stateFilePath();
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify(bounds, null, 2), 'utf-8');
  } catch {
    // Ignore non-fatal persistence errors
  }
}
