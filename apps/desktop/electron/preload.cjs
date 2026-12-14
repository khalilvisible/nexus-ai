const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("nexus", {
  platform: process.platform,
  versions: {
    chrome: process.versions.chrome,
    node: process.versions.node,
    electron: process.versions.electron,
  },
  windowControls: {
    minimize: () => ipcRenderer.invoke("nexus:window", "minimize"),
    maximize: () => ipcRenderer.invoke("nexus:window", "maximize"),
    close: () => ipcRenderer.invoke("nexus:window", "close"),
  },
  selectDirectory: () => ipcRenderer.invoke("nexus:select-directory"),
  openExternal: (url) => ipcRenderer.invoke("nexus:open-external", url),
  appInfo: () => ipcRenderer.invoke("nexus:app-info"),
  diagnostics: () => ipcRenderer.invoke("nexus:diagnostics"),
});
