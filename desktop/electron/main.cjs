// Souler: app trên máy (giai đoạn 7). Tiến trình chính của Electron.
//
// - Một cửa sổ duy nhất; bấm X thì thu xuống khay, thoát hẳn bằng chuột phải biểu tượng ở khay.
// - Ctrl + Alt + S: hiện / ẩn cửa sổ ở bất cứ đâu.
// - Tự mở cùng Windows (chạy ngầm ở khay, không bật cửa sổ): bật sẵn ở lần chạy đầu, đổi được trong Cài đặt.
// - Nói chuyện với Souler qua cổng nội bộ 127.0.0.1. Số cổng và mã bí mật đọc từ app-api.json trong thư mục dữ
//   liệu (tài khoản task không đọc được). Mã chỉ nằm ở tiến trình này, giao diện không bao giờ thấy.

const { app, BrowserWindow, Menu, Tray, globalShortcut, ipcMain, nativeImage, shell } = require('electron');
const fs = require('node:fs');
const path = require('node:path');

const DATA_DIR = process.env.SOULER_DATA || 'D:\\Souler\\souler-data';
const API_FILE = path.join(DATA_DIR, 'app-api.json');
const HOTKEY = 'Control+Alt+S';
const HOTKEY_LABEL = 'Ctrl + Alt + S';
const DEV_URL = process.env.SOULER_DEV_URL || '';
const START_HIDDEN = process.argv.includes('--hidden');
const ASSETS = path.join(__dirname, '..', 'assets');
const METHODS = new Set(['GET', 'POST', 'PUT', 'PATCH', 'DELETE']);

// Dữ liệu của Electron (cache, localStorage) để trên ổ D, trong thư mục dữ liệu của Souler (tài khoản task bị chặn).
app.setPath('userData', path.join(DATA_DIR, 'desktop'));
app.setAppUserModelId('Souler');
// Ô ngày hiện dạng ngày/tháng/năm. (Ô giờ là ô tự làm 24 giờ, xem TimeInput.tsx.)
app.commandLine.appendSwitch('lang', 'en-GB');

let win = null;
let tray = null;
let quitting = false;

// ------------------------------------------------------------------ một bản duy nhất
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => showWindow());
  app.whenReady().then(start);
}

function prefsFile() {
  return path.join(app.getPath('userData'), 'prefs.json');
}

function readPrefs() {
  try {
    return JSON.parse(fs.readFileSync(prefsFile(), 'utf8'));
  } catch {
    return {};
  }
}

function writePrefs(p) {
  try {
    fs.mkdirSync(path.dirname(prefsFile()), { recursive: true });
    fs.writeFileSync(prefsFile(), JSON.stringify(p, null, 2), 'utf8');
  } catch (e) {
    console.error('Không ghi được prefs.json', e);
  }
}

// ------------------------------------------------------------------ mở cùng Windows
function loginItemArgs() {
  // Chạy từ mã nguồn: electron.exe <thư mục app> --hidden. (Đóng gói thành .exe thì chỉ cần --hidden.)
  return app.isPackaged ? ['--hidden'] : [app.getAppPath(), '--hidden'];
}

function getAutostart() {
  return app.getLoginItemSettings({ path: process.execPath, args: loginItemArgs() }).openAtLogin;
}

function setAutostart(on) {
  app.setLoginItemSettings({ openAtLogin: !!on, path: process.execPath, args: loginItemArgs() });
  return getAutostart();
}

// ------------------------------------------------------------------ cửa sổ & khay
function createWindow() {
  win = new BrowserWindow({
    width: 1320,
    height: 880,
    minWidth: 920,
    minHeight: 640,
    show: false,
    title: 'Souler',
    backgroundColor: '#0C0D0F',
    icon: path.join(ASSETS, 'icon-256.png'),
    titleBarStyle: 'hidden',
    titleBarOverlay: { color: '#0C0D0F', symbolColor: '#B3B9BF', height: 36 },
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      spellcheck: false,
    },
  });
  win.removeMenu();

  // Không cho mở trang lạ trong app: link ngoài mở bằng trình duyệt, còn lại chặn.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https:\/\//.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
  win.webContents.on('will-navigate', (e, url) => {
    if (!DEV_URL || !url.startsWith(DEV_URL)) e.preventDefault();
  });

  if (DEV_URL) win.loadURL(DEV_URL);
  else win.loadFile(path.join(__dirname, '..', 'dist', 'index.html'));

  win.once('ready-to-show', () => {
    if (!START_HIDDEN) showWindow();
  });
  win.on('close', (e) => {
    if (!quitting) {
      e.preventDefault(); // X = thu xuống khay
      win.hide();
    }
  });
  win.on('show', () => win.webContents.send('app:shown'));
  win.on('focus', () => win.webContents.send('app:shown'));
}

function showWindow() {
  if (!win) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function toggleWindow() {
  if (!win) return;
  if (win.isVisible() && win.isFocused()) win.hide();
  else showWindow();
}

function trayMenu() {
  return Menu.buildFromTemplate([
    { label: `Mở Souler (${HOTKEY_LABEL})`, click: showWindow },
    { type: 'separator' },
    {
      label: 'Mở cùng Windows',
      type: 'checkbox',
      checked: getAutostart(),
      click: (item) => {
        setAutostart(item.checked);
        tray.setContextMenu(trayMenu());
      },
    },
    { type: 'separator' },
    {
      label: 'Thoát hẳn',
      click: () => {
        quitting = true;
        app.quit();
      },
    },
  ]);
}

function createTray() {
  const img = nativeImage.createFromPath(path.join(ASSETS, 'tray-32.png')).resize({ width: 16, height: 16 });
  tray = new Tray(img);
  tray.setToolTip(`Souler · ${HOTKEY_LABEL}`);
  tray.setContextMenu(trayMenu());
  tray.on('click', toggleWindow);
}

// ------------------------------------------------------------------ cổng nội bộ
let conn = null;

function loadConn() {
  try {
    const j = JSON.parse(fs.readFileSync(API_FILE, 'utf8'));
    if (Number.isInteger(j.port) && typeof j.token === 'string') return { port: j.port, token: j.token };
  } catch {
    /* Souler chưa chạy */
  }
  return null;
}

async function callApi(method, apiPath, body) {
  if (!METHODS.has(method) || typeof apiPath !== 'string' || !/^\/api\/[\w\-/?=&.%]*$/.test(apiPath)) {
    return { ok: false, status: 0, error: 'Yêu cầu không hợp lệ.' };
  }
  for (let attempt = 0; attempt < 2; attempt++) {
    if (!conn || attempt > 0) conn = loadConn(); // Souler khởi động lại thì mã đổi: đọc lại file
    if (!conn) return { ok: false, status: 0, offline: true, error: 'Souler chưa chạy.' };
    try {
      const res = await fetch(`http://127.0.0.1:${conn.port}${apiPath}`, {
        method,
        headers: { Authorization: `Bearer ${conn.token}`, 'Content-Type': 'application/json' },
        body: body === undefined || body === null ? undefined : JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 401 && attempt === 0) continue;
      return { ok: res.ok, status: res.status, data, error: res.ok ? undefined : data.error || `Lỗi ${res.status}` };
    } catch {
      if (attempt === 0) continue;
      return { ok: false, status: 0, offline: true, error: 'Không kết nối được Souler.' };
    }
  }
  return { ok: false, status: 0, offline: true, error: 'Không kết nối được Souler.' };
}

// ------------------------------------------------------------------ khởi động
function start() {
  const prefs = readPrefs();
  if (!prefs.autostartInitialized && !process.env.SOULER_SHOT_DIR) {
    setAutostart(true); // chủ đã chốt: tự mở cùng Windows, chạy ngầm ở khay
    writePrefs({ ...prefs, autostartInitialized: true });
  }

  ipcMain.handle('souler:api', (_e, method, apiPath, body) => callApi(method, apiPath, body));
  ipcMain.handle('app:autostart:get', () => getAutostart());
  ipcMain.handle('app:autostart:set', (_e, on) => {
    const v = setAutostart(!!on);
    if (tray) tray.setContextMenu(trayMenu());
    return v;
  });
  ipcMain.handle('app:info', () => ({ hotkey: HOTKEY_LABEL, version: app.getVersion() }));

  createWindow();
  createTray();
  if (process.env.SOULER_SHOT_DIR) void screenshots(process.env.SOULER_SHOT_DIR);
  if (!globalShortcut.register(HOTKEY, toggleWindow)) {
    console.error(`Không đăng ký được phím tắt ${HOTKEY_LABEL} (có thể app khác đang dùng).`);
  }
}

// Chỉ dùng khi phát triển: chụp ảnh từng trang rồi thoát (SOULER_SHOT_DIR=<thư mục>).
async function screenshots(dir) {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  fs.mkdirSync(dir, { recursive: true });
  await new Promise((r) => win.webContents.once('did-finish-load', r));
  win.setSize(1440, 960);
  win.show();
  await wait(2500);
  const pages = (process.env.SOULER_SHOT_PAGES || 'Hôm nay,Lịch tuần,Deadline,Hỏi đáp,Cài đặt').split(',');
  for (const label of pages) {
    await win.webContents.executeJavaScript(`document.querySelector('[aria-label="${label}"]')?.click()`);
    await wait(1800);
    const img = await win.webContents.capturePage();
    fs.writeFileSync(path.join(dir, `${label.replace(/\s+/g, '-')}.png`), img.toPNG());
  }
  if (process.env.SOULER_SHOT_SCRIPT) {
    await win.webContents.executeJavaScript(process.env.SOULER_SHOT_SCRIPT);
    await wait(Number(process.env.SOULER_SHOT_WAIT || 4000));
    fs.writeFileSync(path.join(dir, 'script.png'), (await win.webContents.capturePage()).toPNG());
  }
  quitting = true;
  app.quit();
}

app.on('before-quit', () => {
  quitting = true;
});
app.on('will-quit', () => globalShortcut.unregisterAll());
app.on('window-all-closed', () => {
  /* giữ chạy ở khay */
});
