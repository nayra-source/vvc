import { app, BrowserWindow, clipboard, dialog, ipcMain, shell } from 'electron';
import fs from 'node:fs';
import path from 'node:path';
import { BridgeProcess } from './bridgeProcess';
import { getUncaughtExceptionCount } from './main';
import { allowMediaPath } from './mediaProtocol';

const VIDEO_EXTENSIONS = ['mp4', 'mov', 'mkv', 'avi', 'webm', 'm4v', 'flv', 'wmv', 'ts', 'mpg', 'mpeg', '3gp'];

function allowReturnedMedia(method: string, result: unknown): void {
  if (typeof result !== 'object' || result === null) {
    return;
  }
  const obj = result as Record<string, unknown>;
  if ((method === 'video.probe' || method === 'preview.clip' || method === 'download.thumb') && typeof obj.path === 'string') {
    allowMediaPath(obj.path);
  } else if (method === 'thumbs.get' && Array.isArray(obj.thumbs)) {
    for (const item of obj.thumbs) {
      if (typeof item === 'object' && item !== null && typeof (item as Record<string, unknown>).path === 'string') {
        allowMediaPath((item as Record<string, unknown>).path as string);
      }
    }
  } else if ((method === 'download.history.list' || method === 'download.history.verify') && Array.isArray(obj.entries)) {
    for (const entry of obj.entries) {
      if (typeof entry === 'object' && entry !== null) {
        const rec = entry as Record<string, unknown>;
        if (typeof rec.path === 'string' && rec.path) allowMediaPath(rec.path);
        if (typeof rec.thumb === 'string' && rec.thumb) allowMediaPath(rec.thumb);
      }
    }
  }
}

function getRpcTimeoutMs(method: string): number {
  if (method === 'assets.ensure' || method === 'selftest.run') {
    return 180_000;
  }
  if (method === 'preview.clip' || method === 'preview.play_external' || method === 'reframe.preview') {
    return 120_000;
  }
  if (method === 'video.probe' || method === 'analysis.load_cached') {
    return 60_000;
  }
  return 30_000;
}

export function registerIpcHandlers(
  getWindow: () => BrowserWindow | null,
  bridge: BridgeProcess,
  onRendererReady: () => void,
): void {
  ipcMain.handle('vvc:bridge-call', async (_event, method: unknown, params: unknown) => {
    if (typeof method !== 'string') {
      throw new Error('Invalid RPC method name');
    }
    const safeParams = typeof params === 'object' && params !== null ? (params as Record<string, unknown>) : {};
    const res = await bridge.call(method, safeParams, getRpcTimeoutMs(method));
    allowReturnedMedia(method, res);
    return res;
  });

  ipcMain.handle('vvc:disk-space', (_event, targetDir: unknown) => {
    if (typeof targetDir !== 'string' || !targetDir.trim()) {
      return { exists: false, writable: false, freeBytes: 0 };
    }
    const resolved = path.resolve(targetDir);
    const exists = fs.existsSync(resolved);
    let writable = false;
    if (exists) {
      try {
        fs.accessSync(resolved, fs.constants.W_OK);
        writable = true;
      } catch {
        writable = false;
      }
    }
    let probePath = resolved;
    while (!fs.existsSync(probePath)) {
      const parent = path.dirname(probePath);
      if (parent === probePath) {
        return { exists, writable, freeBytes: 0 };
      }
      probePath = parent;
    }
    try {
      const st = fs.statfsSync(probePath);
      return { exists, writable, freeBytes: Number(st.bavail) * Number(st.bsize) };
    } catch {
      return { exists, writable, freeBytes: 0 };
    }
  });

  ipcMain.handle('vvc:mkdir', (_event, targetDir: unknown) => {
    if (typeof targetDir !== 'string' || !targetDir.trim()) {
      throw new Error('Invalid directory path');
    }
    fs.mkdirSync(path.resolve(targetDir), { recursive: true });
    return true;
  });

  ipcMain.handle('vvc:bridge-status', () => bridge.getStatus());
  ipcMain.handle('vvc:debug-main-errors', () => ({ count: getUncaughtExceptionCount() }));

  ipcMain.handle('vvc:python-config-get', () => ({
    pythonPath: app.isPackaged ? '' : bridge.getUserPythonPath(),
  }));
  ipcMain.handle('vvc:python-config-set', (_event, pythonPath: unknown) => {
    if (app.isPackaged) {
      return false;
    }
    bridge.setUserConfig({ pythonPath: typeof pythonPath === 'string' ? pythonPath : '' });
    return true;
  });
  ipcMain.handle('vvc:python-test', (_event, candidatePath: unknown) => {
    return bridge.testPython(typeof candidatePath === 'string' ? candidatePath : undefined);
  });
  ipcMain.handle('vvc:bridge-restart', () => {
    bridge.restart();
    return true;
  });

  ipcMain.handle('vvc:dialog-open-video', async () => {
    const win = getWindow();
    const opts: Electron.OpenDialogOptions = {
      title: 'Select Video File',
      properties: ['openFile'],
      filters: [
        { name: 'Video Files', extensions: VIDEO_EXTENSIONS },
        { name: 'All Files', extensions: ['*'] },
      ],
    };
    const res = win ? await dialog.showOpenDialog(win, opts) : await dialog.showOpenDialog(opts);
    return res.canceled ? null : (res.filePaths[0] ?? null);
  });

  ipcMain.handle('vvc:dialog-choose-folder', async (_event, initialDir: unknown) => {
    const win = getWindow();
    const opts: Electron.OpenDialogOptions = {
      title: 'Choose Output Folder',
      properties: ['openDirectory', 'createDirectory'],
    };
    if (typeof initialDir === 'string' && initialDir.length > 0) {
      opts.defaultPath = initialDir;
    }
    const res = win ? await dialog.showOpenDialog(win, opts) : await dialog.showOpenDialog(opts);
    return res.canceled ? null : (res.filePaths[0] ?? null);
  });

  ipcMain.handle('vvc:reveal-in-folder', (_event, targetPath: unknown) => {
    if (typeof targetPath === 'string' && targetPath.length > 0) {
      shell.showItemInFolder(targetPath);
    }
  });

  ipcMain.handle('vvc:trash-item', async (_event, targetPath: unknown) => {
    if (typeof targetPath === 'string' && targetPath.length > 0) {
      await shell.trashItem(path.resolve(targetPath));
      return true;
    }
    return false;
  });

  ipcMain.handle('vvc:ui-prefs-get', () => bridge.getUiPrefs());
  ipcMain.handle('vvc:ui-prefs-set', (_event, prefs: unknown) => {
    if (typeof prefs !== 'object' || prefs === null) {
      return bridge.getUiPrefs();
    }
    return bridge.setUiPrefs(prefs as Record<string, unknown>);
  });

  ipcMain.handle('vvc:open-path', async (_event, targetPath: unknown) => {
    if (typeof targetPath === 'string' && targetPath.length > 0) {
      return shell.openPath(targetPath);
    }
    return '';
  });

  ipcMain.handle('vvc:clipboard-write', (_event, text: unknown) => {
    if (typeof text === 'string') {
      clipboard.writeText(text);
    }
  });

  ipcMain.handle('vvc:clipboard-read', () => clipboard.readText());

  ipcMain.handle('vvc:app-paths', () => ({
    userData: app.getPath('userData'),
    logs: app.getPath('logs'),
    temp: app.getPath('temp'),
    home: app.getPath('home'),
    videos: app.getPath('videos'),
    platform: process.platform,
    arch: process.arch,
    isPackaged: app.isPackaged,
  }));

  ipcMain.handle('vvc:window-control', (_event, action: unknown) => {
    const win = getWindow();
    if (!win || win.isDestroyed()) {
      return false;
    }
    if (action === 'minimize') {
      win.minimize();
    } else if (action === 'maximize') {
      if (win.isMaximized()) {
        win.unmaximize();
      } else {
        win.maximize();
      }
    } else if (action === 'close') {
      win.close();
    }
    return win.isMaximized();
  });

  ipcMain.handle('vvc:window-is-maximized', () => {
    const win = getWindow();
    return win ? win.isMaximized() : false;
  });

  ipcMain.on('vvc:renderer-ready', () => {
    onRendererReady();
  });
}
