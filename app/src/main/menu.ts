import { app, BrowserWindow, Menu, MenuItemConstructorOptions } from 'electron';

export function installAppMenu(win: BrowserWindow): void {
  const isMac = process.platform === 'darwin';
  const sendShortcut = (action: string): void => {
    if (!win.isDestroyed() && !win.webContents.isDestroyed()) {
      win.webContents.send('vvc:shortcut', action);
    }
  };

  const template: MenuItemConstructorOptions[] = [
    ...(isMac
      ? [
          {
            label: 'Viral Video Clipper',
            submenu: [
              { role: 'about' as const },
              { type: 'separator' as const },
              { role: 'services' as const },
              { type: 'separator' as const },
              { role: 'hide' as const },
              { role: 'hideOthers' as const },
              { role: 'unhide' as const },
              { type: 'separator' as const },
              { role: 'quit' as const },
            ],
          },
        ]
      : []),
    {
      label: 'File',
      submenu: [
        {
          label: 'Open Video…',
          accelerator: 'CmdOrCtrl+O',
          click: () => sendShortcut('open-video'),
        },
        {
          label: 'Download Video from Link…',
          accelerator: 'CmdOrCtrl+Shift+D',
          click: () => sendShortcut('download-from-link'),
        },
        { type: 'separator' },
        isMac ? { role: 'close' } : { role: 'quit' },
      ],
    },
    {
      label: 'Edit',
      submenu: [
        { role: 'undo' },
        { role: 'redo' },
        { type: 'separator' },
        { role: 'cut' },
        { role: 'copy' },
        { role: 'paste' },
        { role: 'selectAll' },
      ],
    },
    {
      label: 'View',
      submenu: [
        {
          label: 'Add Video',
          accelerator: 'CmdOrCtrl+1',
          click: () => sendShortcut('workspace:source'),
        },
        {
          label: 'Creating',
          accelerator: 'CmdOrCtrl+2',
          click: () => sendShortcut('workspace:analyze'),
        },
        {
          label: 'Export',
          accelerator: 'CmdOrCtrl+3',
          click: () => sendShortcut('workspace:export'),
        },
        { type: 'separator' },
        { role: 'togglefullscreen' },
        ...(app.isPackaged ? [] : [{ role: 'toggleDevTools' as const }]),
      ],
    },
    {
      label: 'Window',
      submenu: [{ role: 'minimize' }, { role: 'zoom' }, ...(isMac ? [{ role: 'front' as const }] : [])],
    },
  ];

  const menu = Menu.buildFromTemplate(template);
  Menu.setApplicationMenu(menu);
}
