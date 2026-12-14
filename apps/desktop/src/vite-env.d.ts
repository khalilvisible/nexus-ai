/// <reference types="vite/client" />

interface NexusWindow {
  request?: (options: {
    method?: string;
    path: string;
    body?: unknown;
  }) => Promise<{ status: number; data: unknown }>;
  platform?: string;
  versions?: { chrome: string; node: string; electron: string };
  windowControls?: {
    minimize: () => void;
    maximize: () => void;
    close: () => void;
  };
  selectDirectory?: () => Promise<string | null>;
  openExternal?: (url: string) => Promise<void>;
  diagnostics?: () => Promise<{
    backend: {
      origin: string;
      healthy: boolean;
      running: boolean;
      pid: number | null;
      logPath: string;
      logTail: string;
    };
    packaged?: boolean;
    dataDir?: string;
  } | null>;
}

declare global {
  interface Window {
    nexus?: NexusWindow;
  }
}

export {};
