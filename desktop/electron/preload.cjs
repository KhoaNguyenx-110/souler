// Cầu nối an toàn giữa giao diện và tiến trình chính: giao diện chỉ gọi được mấy hàm dưới đây.
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('souler', {
  api: (method, path, body) => ipcRenderer.invoke('souler:api', method, path, body),
  getAutostart: () => ipcRenderer.invoke('app:autostart:get'),
  setAutostart: (on) => ipcRenderer.invoke('app:autostart:set', !!on),
  info: () => ipcRenderer.invoke('app:info'),
  onShown: (cb) => {
    const h = () => cb();
    ipcRenderer.on('app:shown', h);
    return () => ipcRenderer.removeListener('app:shown', h);
  },
});
