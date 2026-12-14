export interface Project {
  id: string;
  name: string;
  path: string;
  description: string;
  settings: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface MemoryEntry {
  id: string;
  project_id: string | null;
  scope: string;
  key: string;
  content: string;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface Message {
  id: string;
  session_id: string;
  role: "user" | "assistant" | "system" | "tool";
  content: string;
  reasoning: string;
  tool_calls: ToolCall[];
  tool_call_id?: string | null;
  model_id?: string | null;
  provider_id?: string | null;
  usage: Record<string, number>;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
}

export interface Session {
  id: string;
  project_id: string | null;
  title: string;
  mode: "chat" | "agent" | "plan";
  status: string;
  summary: string;
  model_id: string | null;
  created_at: string;
  updated_at: string;
  messages: Message[];
  project?: Project | null;
}

export interface Model {
  id: string;
  provider_id: string;
  name: string;
  display_name: string;
  family: string;
  context_length: number | null;
  capabilities: {
    tools?: boolean;
    vision?: boolean;
    reasoning?: boolean;
    source?: string;
  };
  metadata: Record<string, unknown>;
  installed: boolean;
  available: boolean;
  last_seen_at: string | null;
  size_bytes: number | null;
  provider_name?: string;
  is_local?: boolean;
}

export interface Provider {
  id: string;
  name: string;
  kind: "ollama" | "openai_compatible" | "gemini" | "anthropic";
  base_url: string;
  enabled: boolean;
  is_local: boolean;
  has_api_key: boolean;
  settings: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface Agent {
  id: string;
  name: string;
  role: string;
  description: string;
  system_prompt: string;
  model_id: string | null;
  tools: string[];
  skills: string[];
  permissions: Record<string, unknown>;
  is_builtin: boolean;
  enabled: boolean;
}

export interface RunEvent {
  id: string;
  run_id: string;
  type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface AgentRun {
  id: string;
  session_id: string | null;
  project_id: string | null;
  agent_id: string;
  goal: string;
  status: "queued" | "running" | "waiting_approval" | "completed" | "failed" | "cancelled" | string;
  model_id: string | null;
  current_task: string;
  progress: number;
  plan: Array<{ title: string; status: string }>;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  metrics: Record<string, number>;
  created_at: string;
  updated_at: string;
  events: RunEvent[];
}

export interface Approval {
  id: string;
  run_id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  reason: string;
  status: string;
  created_at: string;
  resolved_at: string | null;
}

export interface Skill {
  id: string;
  name: string;
  description: string;
  category: string;
  source: string;
  path: string;
  version: string;
  permissions: string[];
  enabled: boolean;
}

export interface MCPConfig {
  id: string;
  name: string;
  command: string;
  args: string[];
  env_keys: string[];
  enabled: boolean;
  permissions: string[];
  status: string;
  tools: Array<Record<string, unknown>>;
  last_error: string | null;
}

export interface WorkflowNode {
  id: string;
  type: string;
  name?: string;
  config?: Record<string, unknown>;
  position?: { x: number; y: number };
}

export interface WorkflowEdge {
  from: string;
  to: string;
}

export interface Workflow {
  id: string;
  name: string;
  description: string;
  definition: { nodes: WorkflowNode[]; edges: WorkflowEdge[] };
  enabled: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface WorkflowRun {
  id: string;
  workflow_id: string;
  status: string;
  context: Record<string, unknown>;
  node_states: Record<string, { status: string; error?: string }>;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface Settings {
  permissions: {
    command_mode: "safe" | "workspace" | "full";
    allow_file_writes: boolean;
    allow_network: boolean;
    allow_browser: boolean;
    allow_computer_use: boolean;
    allow_screenshots: boolean;
    require_approval_for_writes: boolean;
  };
  appearance: {
    theme: "dark" | "light";
    accent: string;
    density: string;
    reduce_motion: boolean;
  };
  router: {
    prefer_local: boolean;
    allow_cloud_fallback: boolean;
    max_cost_usd: number | null;
    auto_route: boolean;
  };
  data_dir: string;
  version: string;
}

export interface FileNode {
  name: string;
  path: string;
  type: "file" | "directory";
  size: number | null;
  modified_at: number | null;
  children: FileNode[] | null;
}

export interface FileRead {
  path: string;
  content: string;
  size: number;
  modified_at: number;
  language: string;
}

export interface DashboardData {
  projects: Array<Pick<Project, "id" | "name" | "path" | "updated_at">>;
  sessions: Array<Pick<Session, "id" | "title" | "status" | "mode" | "updated_at">>;
  active_runs: Array<Pick<AgentRun, "id" | "goal" | "status" | "agent_id" | "model_id" | "progress" | "current_task" | "created_at">>;
  recent_activity: RunEvent[];
  models: Array<Pick<Model, "id" | "display_name" | "provider_id" | "capabilities">>;
  counts: Record<string, number>;
  resources: {
    cpu_percent: number;
    memory_percent: number;
    gpu: { available: boolean; name: string | null; vram_total_mb: number | null; vram_used_mb: number | null; utilization_percent?: number };
  };
}

export interface SystemInfo {
  os: string;
  machine: string;
  python: string;
  cpu: { cores: number | null; threads: number | null };
  cpu_percent: number;
  memory: { total_gb: number; available_gb: number; percent: number };
  disk: { total_gb: number; free_gb: number; percent: number };
  gpu: { available: boolean; name: string | null; vram_total_mb: number | null; vram_used_mb: number | null; utilization_percent?: number };
  tools: Record<string, string | null>;
}

export interface SlashCommand {
  name: string;
  description: string;
  category: string;
  args: string;
  agent_mode: boolean;
}

export interface CommandResult {
  message: string;
  open?: string;
  agent_prompt?: string;
  agent_mode?: string;
  model_id?: string;
  command?: string;
  metadata?: Record<string, unknown>;
}

export interface McpPreset {
  id: string;
  name: string;
  category: string;
  description: string;
  command: string;
  args: string[];
  env: Record<string, string>;
  permissions: string[];
  requirements: string[];
  setup: string;
  docs: string;
}

export interface GameEngine {
  id: string;
  name: string;
  description: string;
  templates: Record<string, string>;
  requirements: string[];
  run_command: string;
  mcp_presets: string[];
  next_steps: string[];
}

export interface GameScaffoldResult {
  engine: string;
  template: string;
  name: string;
  files: string[];
  checks: string[];
  next_steps: string[];
  run_command: string;
  mcp_presets: string[];
  project_id: string;
  project_path: string;
}
