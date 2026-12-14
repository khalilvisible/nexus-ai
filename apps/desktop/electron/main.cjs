const { app, BrowserWindow, Menu, dialog, ipcMain, session, shell } = require("electron");
const path = require("node:path");
const fs = require("node:fs");
const net = require("node:net");
const { spawn } = require("node:child_process");
const crypto = require("node:crypto");
const { resolvePythonCommand } = require("./python-resolve.cjs");

const DEV_URL = process.env.VITE_DEV_SERVER_URL || "";
const isPackaged = app.isPackaged;
const MAX_STARTUP_ATTEMPTS = 3;
const STARTUP_TIMEOUT_MS = 30000;
const HEALTH_TIMEOUT_MS = 1500;
const LOG_ROTATE_BYTES = 5 * 1024 * 1024;

let apiPort = Number(process.env.NEXUS_PORT || 0);
let apiOrigin = "";
let mainWindow = null;
let backendProcess = null;
let sessionToken = null;
let backendLogStream = null;
let backendLogPath = "";
let backendLogTail = "";
let intentionalShutdown = false;
let backendReady = false;
let backendSpawnError = null;
let backendExitCode = null;

function resolveBackendExecutable() {
  if (process.env.NEXUS_BACKEND_EXE) {
    return process.env.NEXUS_BACKEND_EXE;
  }
  if (!isPackaged) {
    return null;
  }
  const executable = process.platform === "win32" ? "nexus-api.exe" : "nexus-api";
  return path.join(process.resourcesPath, "backend", executable);
}

// Dev-mode only (packaged builds spawn the bundled nexus-api binary):
// probe py/python/python3 because bare `python` on Windows is often the
// Microsoft Store stub. See python-resolve.cjs.
function resolvePython() {
  return resolvePythonCommand();
}

function resolveStaticDir() {
  if (!isPackaged) {
    return "";
  }
  return path.join(process.resourcesPath, "renderer");
}

function resolveDataDir() {
  return process.env.NEXUS_DATA_DIR || path.join(app.getPath("userData"), "data");
}

function delay(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const port = typeof address === "object" && address ? address.port : 0;
      server.close(() => resolve(port));
    });
  });
}

function setupBackendLogging() {
  const logDir = path.join(app.getPath("userData"), "logs");
  fs.mkdirSync(logDir, { recursive: true });
  backendLogPath = path.join(logDir, "backend.log");
  try {
    if (
      fs.existsSync(backendLogPath) &&
      fs.statSync(backendLogPath).size > LOG_ROTATE_BYTES
    ) {
      const previous = path.join(logDir, "backend.previous.log");
      if (fs.existsSync(previous)) {
        fs.unlinkSync(previous);
      }
      fs.renameSync(backendLogPath, previous);
    }
  } catch (error) {
    console.warn("Could not rotate backend log", error);
  }
  backendLogStream = fs.createWriteStream(backendLogPath, { flags: "a" });
  backendLogStream.on("error", (error) => {
    console.warn("Could not write backend log", error);
  });
  appendBackendLog(`\n===== NEXUS backend ${new Date().toISOString()} =====\n`);
}

function appendBackendLog(text) {
  backendLogTail = (backendLogTail + text).slice(-8000);
  if (backendLogStream && !backendLogStream.destroyed) {
    backendLogStream.write(text);
  }
}

function readBackendLogTail(maxChars = 4000) {
  try {
    if (!backendLogPath || !fs.existsSync(backendLogPath)) {
      return backendLogTail.slice(-maxChars);
    }
    const stat = fs.statSync(backendLogPath);
    const size = Math.min(stat.size, maxChars * 4);
    const descriptor = fs.openSync(backendLogPath, "r");
    try {
      const buffer = Buffer.alloc(size);
      fs.readSync(descriptor, buffer, 0, size, stat.size - size);
      return buffer.toString("utf8").slice(-maxChars);
    } finally {
      fs.closeSync(descriptor);
    }
  } catch (error) {
    console.warn("Could not read backend log", error);
    return backendLogTail.slice(-maxChars);
  }
}

function isSmokeMode() {
  return process.env.NEXUS_SMOKE_TEST === "1" || process.argv.includes("--smoke");
}

function writeSmokeResult(payload) {
  const target = process.env.NEXUS_SMOKE_RESULT;
  if (!target) return;
  try {
    fs.mkdirSync(path.dirname(target), { recursive: true });
    const temporary = `${target}.tmp`;
    fs.writeFileSync(temporary, JSON.stringify(payload, null, 2));
    fs.renameSync(temporary, target);
  } catch (error) {
    console.error("Could not write smoke result", error);
  }
}

function closeBackendLog() {
  if (backendLogStream && !backendLogStream.destroyed) {
    backendLogStream.end();
  }
  backendLogStream = null;
}

function stopBackend() {
  const child = backendProcess;
  backendProcess = null;
  if (!child || child.killed) {
    return;
  }
  try {
    child.kill();
  } catch (error) {
    console.warn("Could not stop backend", error);
  }
}

async function isApiHealthy() {
  if (!apiOrigin) {
    return false;
  }
  try {
    const response = await fetch(`${apiOrigin}/api/health`, {
      signal: AbortSignal.timeout(HEALTH_TIMEOUT_MS),
    });
    if (!response.ok) {
      return false;
    }
    const payload = await response.json();
    return payload?.app === "NEXUS AI";
  } catch {
    return false;
  }
}

async function isApiReusable() {
  if (!apiOrigin) {
    return false;
  }
  try {
    const response = await fetch(`${apiOrigin}/api/settings`, {
      signal: AbortSignal.timeout(HEALTH_TIMEOUT_MS),
    });
    return response.ok;
  } catch {
    return false;
  }
}

function isAllowedOrigin(url) {
  try {
    const origin = new URL(url).origin;
    if (apiOrigin && origin === new URL(apiOrigin).origin) return true;
    if (DEV_URL && origin === new URL(DEV_URL).origin) return true;
  } catch {
    return false;
  }
  return false;
}

async function waitForApi(timeoutMs = STARTUP_TIMEOUT_MS) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (backendSpawnError) {
      throw backendSpawnError;
    }
    if (backendExitCode !== null) {
      throw new Error(`Backend exited before becoming healthy (code ${backendExitCode})`);
    }
    if (await isApiHealthy()) {
      return true;
    }
    await delay(350);
  }
  return false;
}

function spawnBackendOnce() {
  backendSpawnError = null;
  backendExitCode = null;
  const executable = resolveBackendExecutable();
  const env = {
    ...process.env,
    NEXUS_PORT: String(apiPort),
    NEXUS_PARENT_PID: String(process.pid),
    NEXUS_DATA_DIR: resolveDataDir(),
    NEXUS_STATIC_DIR: resolveStaticDir(),
    NEXUS_LOG_LEVEL: process.env.NEXUS_LOG_LEVEL || "info",
    NEXUS_BACKEND_LOG: backendLogPath,
  };
  if (sessionToken) {
    env.NEXUS_API_TOKEN = sessionToken;
  }
  // Bundled Node.js runtime (resources/node) for PTC batch execution.
  // scripts/fetch-node-runtime places the binary there at packaging time;
  // an explicit NEXUS_NODE_PATH from the environment always wins.
  if (!env.NEXUS_NODE_PATH && isPackaged) {
    const bundledNode = path.join(
      process.resourcesPath,
      "node",
      process.platform === "win32" ? "node.exe" : "node",
    );
    if (fs.existsSync(bundledNode)) {
      env.NEXUS_NODE_PATH = bundledNode;
    }
  }

  if (executable) {
    backendProcess = spawn(executable, [], {
      cwd: path.dirname(executable),
      env,
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
    });
  } else {
    const apiDirectory = path.resolve(__dirname, "../../services/api");
    const python = resolvePython();
    backendProcess = spawn(
      python.command,
      [...python.args, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(apiPort)],
      {
        cwd: apiDirectory,
        env,
        stdio: ["ignore", "pipe", "pipe"],
        windowsHide: true,
      }
    );
  }

  backendProcess.stdout?.on("data", (chunk) => {
    process.stdout.write(chunk);
    appendBackendLog(chunk.toString());
  });
  backendProcess.stderr?.on("data", (chunk) => {
    process.stderr.write(chunk);
    appendBackendLog(chunk.toString());
  });
  backendProcess.on("error", (error) => {
    backendSpawnError = error;
    appendBackendLog(`spawn error: ${error.message}\n`);
  });
  backendProcess.on("exit", (code, signal) => {
    backendExitCode = code;
    appendBackendLog(`backend exited code=${code ?? "null"} signal=${signal ?? "none"}\n`);
    if (
      backendReady &&
      !intentionalShutdown &&
      !app.isQuitting &&
      mainWindow &&
      !mainWindow.isDestroyed()
    ) {
      dialog.showErrorBox(
        "NEXUS backend stopped",
        "The local AI service stopped unexpectedly. Restart NEXUS AI to recover.\n\n" +
          `Log: ${backendLogPath}`
      );
    }
  });
}

async function ensureBackend() {
  if (await isApiHealthy()) {
    if (await isApiReusable()) {
      sessionToken = null;
      return apiOrigin;
    }
    // A healthy but token-protected backend belongs to another session.
    apiPort = await getFreePort();
    apiOrigin = `http://127.0.0.1:${apiPort}`;
  }
  sessionToken = crypto.randomBytes(32).toString("hex");
  let lastError = null;
  for (let attempt = 1; attempt <= MAX_STARTUP_ATTEMPTS; attempt += 1) {
    try {
      spawnBackendOnce();
      if (await waitForApi(STARTUP_TIMEOUT_MS)) {
        backendReady = true;
        appendBackendLog(`backend healthy on ${apiOrigin}\n`);
        return apiOrigin;
      }
      throw new Error("Backend did not become healthy within 30 seconds");
    } catch (error) {
      lastError = error;
      appendBackendLog(`startup attempt ${attempt} failed: ${error.message}\n`);
      stopBackend();
      if (attempt < MAX_STARTUP_ATTEMPTS) {
        if (!process.env.NEXUS_PORT) {
          apiPort = await getFreePort();
          apiOrigin = `http://127.0.0.1:${apiPort}`;
        }
        await delay(1000 * attempt);
      }
    }
  }
  const detail = backendLogTail.trim().split("\n").slice(-20).join("\n");
  throw new Error(
    `${lastError?.message || "NEXUS backend failed to start"}\n\n` +
      `Backend log: ${backendLogPath}\n\n${detail}`
  );
}

function applyContentSecurityPolicy() {
  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    const isAppOrigin = isAllowedOrigin(details.url);
    if (!isAppOrigin) {
      callback({ responseHeaders: details.responseHeaders });
      return;
    }
    const socketOrigin = apiOrigin.replace("http", "ws");
    callback({
      responseHeaders: {
        ...details.responseHeaders,
        "Content-Security-Policy": [
          DEV_URL
            ? `default-src 'self' 'unsafe-inline' 'unsafe-eval' data:; connect-src 'self' ${apiOrigin} ${socketOrigin}; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:`
            : `default-src 'self'; connect-src 'self' ${socketOrigin}; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; object-src 'none'; base-uri 'none'`,
        ],
      },
    });
  });
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1560,
    height: 1000,
    minWidth: 1120,
    minHeight: 720,
    show: false,
    frame: false,
    backgroundColor: "#080b0a",
    titleBarStyle: "hidden",
    trafficLightPosition: { x: 16, y: 14 },
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      allowRunningInsecureContent: false,
      spellcheck: false,
    },
  });

  mainWindow.once("ready-to-show", () => mainWindow?.show());
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) {
      shell.openExternal(url);
    }
    return { action: "deny" };
  });
  mainWindow.webContents.on("will-navigate", (event, url) => {
    if (!isAllowedOrigin(url)) {
      event.preventDefault();
    }
  });
  mainWindow.webContents.on("will-attach-webview", (event) => event.preventDefault());
  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

function registerIpc() {
  ipcMain.handle("nexus:window", (event, action) => {
    if (!mainWindow || event.sender !== mainWindow.webContents) return;
    if (action === "minimize") mainWindow.minimize();
    if (action === "maximize") {
      if (mainWindow.isMaximized()) mainWindow.unmaximize();
      else mainWindow.maximize();
    }
    if (action === "close") mainWindow.close();
  });
  ipcMain.handle("nexus:select-directory", async (event) => {
    if (!mainWindow || event.sender !== mainWindow.webContents) return null;
    const result = await dialog.showOpenDialog(mainWindow, {
      properties: ["openDirectory", "createDirectory"],
    });
    return result.canceled ? null : result.filePaths[0];
  });
  ipcMain.handle("nexus:open-external", async (event, url) => {
    if (!mainWindow || event.sender !== mainWindow.webContents) return;
    if (/^https?:\/\//i.test(url)) await shell.openExternal(url);
  });
  ipcMain.handle("nexus:app-info", (event) => {
    if (!mainWindow || event.sender !== mainWindow.webContents) return null;
    return {
      platform: process.platform,
      versions: {
        chrome: process.versions.chrome,
        node: process.versions.node,
        electron: process.versions.electron,
      },
      packaged: isPackaged,
      backend: {
        origin: apiOrigin,
        logPath: backendLogPath,
        running: Boolean(backendProcess && !backendProcess.killed),
      },
    };
  });
  ipcMain.handle("nexus:diagnostics", async (event) => {
    if (!mainWindow || event.sender !== mainWindow.webContents) return null;
    return {
      backend: {
        origin: apiOrigin,
        healthy: await isApiHealthy(),
        running: Boolean(backendProcess && !backendProcess.killed),
        pid: backendProcess?.pid ?? null,
        logPath: backendLogPath,
        logTail: readBackendLogTail(),
      },
      packaged: isPackaged,
      dataDir: resolveDataDir(),
    };
  });
}

async function setSessionCookie() {
  if (!sessionToken) {
    return;
  }
  await session.defaultSession.cookies.set({
    url: apiOrigin,
    name: "nexus_session",
    value: sessionToken,
    httpOnly: true,
    sameSite: "strict",
    secure: false,
  });
}

if (isSmokeMode()) {
  app.disableHardwareAcceleration();
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    app.setAppUserModelId("ai.nexus.desktop");
    setupBackendLogging();
    registerIpc();
    try {
      if (!apiPort) {
        apiPort = await getFreePort();
      }
      apiOrigin = `http://127.0.0.1:${apiPort}`;
      applyContentSecurityPolicy();
      await ensureBackend();
      await setSessionCookie();
      if (isSmokeMode()) {
        writeSmokeResult({
          ok: true,
          app: "NEXUS AI",
          version: app.getVersion(),
          origin: apiOrigin,
          dataDir: resolveDataDir(),
          packaged: isPackaged,
        });
        intentionalShutdown = true;
        app.isQuitting = true;
        stopBackend();
        app.exit(0);
        return;
      }
      createWindow();
      if (DEV_URL) {
        await mainWindow.loadURL(DEV_URL);
      } else {
        await mainWindow.loadURL(apiOrigin);
      }
    } catch (error) {
      if (isSmokeMode()) {
        writeSmokeResult({
          ok: false,
          error: String(error?.message || error),
          logPath: backendLogPath,
        });
        intentionalShutdown = true;
        app.isQuitting = true;
        stopBackend();
        app.exit(1);
        return;
      }
      dialog.showErrorBox(
        "NEXUS AI could not start",
        `${error.message}\n\n` +
          "The packaged application includes its own backend runtime. In development, " +
          "Python 3.11+ with the API dependencies is required.\n" +
          `Backend log: ${backendLogPath}`
      );
      app.quit();
    }
  });
}

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", () => {
  intentionalShutdown = true;
  app.isQuitting = true;
  stopBackend();
});

app.on("will-quit", () => {
  stopBackend();
  closeBackendLog();
});
