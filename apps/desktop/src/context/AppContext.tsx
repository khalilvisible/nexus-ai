import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api } from "../lib/api";
import type { Agent, Model, Project, RunEvent, Settings } from "../lib/types";

interface Toast {
  id: number;
  message: string;
  tone: "info" | "success" | "error";
}

interface AppContextValue {
  projects: Project[];
  activeProject: Project | null;
  activeProjectId: string | null;
  setActiveProjectId: (id: string | null) => void;
  refreshProjects: () => Promise<void>;
  settings: Settings;
  updateSettings: (patch: Record<string, unknown>) => Promise<void>;
  models: Model[];
  refreshModels: () => Promise<void>;
  agents: Agent[];
  refreshAgents: () => Promise<void>;
  events: RunEvent[];
  toasts: Toast[];
  toast: (message: string, tone?: Toast["tone"]) => void;
  dismissToast: (id: number) => void;
  commandOpen: boolean;
  setCommandOpen: (open: boolean) => void;
  pendingPrompt: string | null;
  setPendingPrompt: (prompt: string | null) => void;
  loading: boolean;
}

const defaultSettings: Settings = {
  permissions: {
    command_mode: "safe",
    allow_file_writes: true,
    allow_network: true,
    allow_browser: false,
    allow_computer_use: false,
    allow_screenshots: false,
    require_approval_for_writes: false,
  },
  appearance: { theme: "dark", accent: "emerald", density: "comfortable", reduce_motion: false },
  router: { prefer_local: true, allow_cloud_fallback: true, max_cost_usd: null, auto_route: true },
  data_dir: "",
  version: "0.4.0",
};

const AppContext = createContext<AppContextValue | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [activeProjectId, setActiveProjectIdState] = useState<string | null>(() => {
    return localStorage.getItem("nexus.activeProject");
  });
  const [settings, setSettings] = useState<Settings>(defaultSettings);
  const [models, setModels] = useState<Model[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [commandOpen, setCommandOpen] = useState(false);
  const [pendingPrompt, setPendingPrompt] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const toastId = useRef(0);
  const socketRef = useRef<WebSocket | null>(null);
  const reconnectRef = useRef<number | null>(null);

  const toast = useCallback((message: string, tone: Toast["tone"] = "info") => {
    const id = ++toastId.current;
    setToasts((current) => [...current, { id, message, tone }]);
    window.setTimeout(() => {
      setToasts((current) => current.filter((item) => item.id !== id));
    }, 5000);
  }, []);

  const refreshProjects = useCallback(async () => {
    try {
      const value = await api<Project[]>("/api/projects");
      setProjects(value);
      setActiveProjectIdState((current) => {
        if (current && value.some((project) => project.id === current)) return current;
        return value[0]?.id ?? null;
      });
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not load projects", "error");
    }
  }, [toast]);

  const refreshModels = useCallback(async () => {
    try {
      setModels(await api<Model[]>("/api/providers/models/registry"));
    } catch {
      setModels([]);
    }
  }, []);

  const refreshAgents = useCallback(async () => {
    try {
      setAgents(await api<Agent[]>("/api/agents"));
    } catch {
      setAgents([]);
    }
  }, []);

  const refreshSettings = useCallback(async () => {
    try {
      setSettings(await api<Settings>("/api/settings"));
    } catch {
      /* The app remains usable with safe defaults. */
    }
  }, []);

  useEffect(() => {
    Promise.all([refreshProjects(), refreshModels(), refreshAgents(), refreshSettings()]).finally(() =>
      setLoading(false)
    );
  }, [refreshProjects, refreshModels, refreshAgents, refreshSettings]);

  useEffect(() => {
    const theme = settings.appearance.theme;
    document.documentElement.classList.toggle("dark", theme === "dark");
    document.documentElement.style.colorScheme = theme;
    document.documentElement.style.setProperty(
      "--reduce-motion",
      settings.appearance.reduce_motion ? "1" : "0"
    );
  }, [settings.appearance.theme, settings.appearance.reduce_motion]);

  useEffect(() => {
    let closedByCleanup = false;
    const connect = () => {
      if (socketRef.current?.readyState === WebSocket.OPEN) return;
      const protocol = location.protocol === "https:" ? "wss:" : "ws:";
      const socket = new WebSocket(`${protocol}//${location.host}/ws/events`);
      socketRef.current = socket;
      socket.onmessage = (message) => {
        try {
          const event = JSON.parse(message.data) as RunEvent & { type: string };
          if (event.type === "ping") return;
          setEvents((current) => [event, ...current].slice(0, 100));
          if (event.type === "approval_required") {
            toast("A command is waiting for your approval", "info");
          }
          if (event.type === "error") {
            toast(String(event.payload.message || "Agent error"), "error");
          }
          if (event.type === "run_completed") {
            toast("Agent completed its task", "success");
          }
        } catch {
          /* Ignore malformed events. */
        }
      };
      socket.onclose = () => {
        if (!closedByCleanup) {
          reconnectRef.current = window.setTimeout(connect, 3500);
        }
      };
    };
    connect();
    return () => {
      closedByCleanup = true;
      if (reconnectRef.current) window.clearTimeout(reconnectRef.current);
      socketRef.current?.close();
    };
  }, [toast]);

  const setActiveProjectId = useCallback((id: string | null) => {
    setActiveProjectIdState(id);
    if (id) localStorage.setItem("nexus.activeProject", id);
    else localStorage.removeItem("nexus.activeProject");
  }, []);

  const updateSettings = useCallback(
    async (patch: Record<string, unknown>) => {
      const previous = settings;
      setSettings({ ...settings, ...patch } as Settings);
      try {
        setSettings(await api<Settings>("/api/settings", { method: "PUT", body: JSON.stringify(patch) }));
        toast("Settings saved", "success");
      } catch (err) {
        setSettings(previous);
        toast(err instanceof Error ? err.message : "Could not save settings", "error");
      }
    },
    [settings, toast]
  );

  const dismissToast = useCallback((id: number) => {
    setToasts((current) => current.filter((item) => item.id !== id));
  }, []);

  const activeProject = useMemo(
    () => projects.find((project) => project.id === activeProjectId) ?? projects[0] ?? null,
    [projects, activeProjectId]
  );

  const value = useMemo<AppContextValue>(
    () => ({
      projects,
      activeProject,
      activeProjectId: activeProject?.id ?? null,
      setActiveProjectId,
      refreshProjects,
      settings,
      updateSettings,
      models,
      refreshModels,
      agents,
      refreshAgents,
      events,
      toasts,
      toast,
      dismissToast,
      commandOpen,
      setCommandOpen,
      pendingPrompt,
      setPendingPrompt,
      loading,
    }),
    [
      projects,
      activeProject,
      setActiveProjectId,
      refreshProjects,
      settings,
      updateSettings,
      models,
      refreshModels,
      agents,
      refreshAgents,
      events,
      toasts,
      toast,
      dismissToast,
      commandOpen,
      pendingPrompt,
      loading,
    ]
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp() {
  const context = useContext(AppContext);
  if (!context) throw new Error("useApp must be used inside AppProvider");
  return context;
}
