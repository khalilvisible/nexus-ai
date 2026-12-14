from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    path: str = Field(min_length=1)
    description: str = ""
    create_if_missing: bool = False


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    settings: dict[str, Any] | None = None


class ProjectOut(ORMModel):
    id: str
    name: str
    path: str
    description: str
    settings: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class SessionCreate(BaseModel):
    project_id: str | None = None
    title: str = "New session"
    mode: Literal["chat", "agent", "plan"] = "agent"
    model_id: str | None = None


class SessionUpdate(BaseModel):
    title: str | None = None
    status: str | None = None
    summary: str | None = None
    model_id: str | None = None


class MessageOut(ORMModel):
    id: str
    session_id: str
    role: str
    content: str
    reasoning: str
    tool_calls: list[dict[str, Any]]
    tool_call_id: str | None
    model_id: str | None
    provider_id: str | None
    usage: dict[str, Any]
    metadata: dict[str, Any] = Field(
        default_factory=dict, validation_alias=AliasChoices("metadata", "metadata_")
    )
    created_at: datetime


class SessionOut(ORMModel):
    id: str
    project_id: str | None
    title: str
    mode: str
    status: str
    summary: str
    model_id: str | None
    created_at: datetime
    updated_at: datetime
    messages: list[MessageOut] = Field(default_factory=list)
    project: ProjectOut | None = None


class ProviderCreate(BaseModel):
    id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["ollama", "openai_compatible", "gemini", "anthropic"] = "openai_compatible"
    base_url: str = Field(min_length=1)
    api_key: str | None = Field(default=None, repr=False)
    enabled: bool = True
    is_local: bool = False
    settings: dict[str, Any] = Field(default_factory=dict)


class ProviderUpdate(BaseModel):
    name: str | None = None
    base_url: str | None = None
    api_key: str | None = Field(default=None, repr=False)
    enabled: bool | None = None
    is_local: bool | None = None
    settings: dict[str, Any] | None = None


class ProviderOut(ORMModel):
    id: str
    name: str
    kind: str
    base_url: str
    enabled: bool
    is_local: bool
    has_api_key: bool = False
    settings: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class ModelOut(ORMModel):
    id: str
    provider_id: str
    name: str
    display_name: str
    family: str
    context_length: int | None
    capabilities: dict[str, Any]
    metadata: dict[str, Any] = Field(
        default_factory=dict, validation_alias=AliasChoices("metadata", "metadata_")
    )
    installed: bool
    available: bool
    last_seen_at: datetime | None
    size_bytes: int | None


class ChatMessageIn(BaseModel):
    role: Literal["user", "assistant", "system", "tool"]
    content: str
    tool_call_id: str | None = None
    tool_calls: list[dict[str, Any]] | None = None


class ChatRequest(BaseModel):
    session_id: str | None = None
    project_id: str | None = None
    model_id: str | None = None
    messages: list[ChatMessageIn] = Field(min_length=1)
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int = Field(default=2048, ge=1, le=128000)


class ModelRouteRequest(BaseModel):
    task: str = "general"
    prompt: str = ""
    prefer_local: bool = True
    require_vision: bool = False
    require_tools: bool = False
    max_context: int | None = None


class ModelRouteOut(BaseModel):
    model: ModelOut
    score: float
    rationale: list[str]
    alternatives: list[ModelOut] = Field(default_factory=list)


class AgentRunCreate(BaseModel):
    project_id: str | None = None
    session_id: str | None = None
    agent_id: str = "orchestrator"
    goal: str = Field(min_length=1)
    model_id: str | None = None
    permission_mode: Literal["safe", "workspace", "full"] | None = None


class RunEventOut(ORMModel):
    id: str
    run_id: str
    type: str
    payload: dict[str, Any]
    created_at: datetime


class AgentRunOut(ORMModel):
    id: str
    session_id: str | None
    project_id: str | None
    agent_id: str
    goal: str
    status: str
    model_id: str | None
    current_task: str
    progress: int
    plan: list[dict[str, Any]]
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    metrics: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    events: list[RunEventOut] = Field(default_factory=list)


class AgentOut(ORMModel):
    id: str
    name: str
    role: str
    description: str
    system_prompt: str
    model_id: str | None
    tools: list[str]
    skills: list[str]
    permissions: dict[str, Any]
    is_builtin: bool
    enabled: bool


class AgentUpdate(BaseModel):
    model_id: str | None = None
    tools: list[str] | None = None
    skills: list[str] | None = None
    enabled: bool | None = None
    system_prompt: str | None = None


class MemoryCreate(BaseModel):
    project_id: str | None = None
    scope: Literal["global", "project", "session", "agent", "task"] = "project"
    key: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryUpdate(BaseModel):
    key: str | None = Field(default=None, min_length=1, max_length=160)
    content: str | None = Field(default=None, min_length=1)
    metadata: dict[str, Any] | None = None


class MemoryOut(ORMModel):
    id: str
    project_id: str | None
    scope: str
    key: str
    content: str
    metadata: dict[str, Any] = Field(
        default_factory=dict, validation_alias=AliasChoices("metadata", "metadata_")
    )
    created_at: datetime
    updated_at: datetime


class SkillOut(BaseModel):
    id: str
    name: str
    description: str
    category: str
    source: str
    path: str
    version: str = "0.1.0"
    permissions: list[str] = Field(default_factory=list)
    enabled: bool = True


class GameScaffoldRequest(BaseModel):
    project_id: str = Field(min_length=1)
    engine: str = Field(min_length=1)
    template: str = ""
    name: str = Field(default="", max_length=120)
    overwrite: bool = False


class MCPConfigCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    command: str = Field(min_length=1)
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True
    permissions: list[str] = Field(default_factory=list)


class MCPConfigOut(BaseModel):
    id: str
    name: str
    command: str
    args: list[str]
    env_keys: list[str]
    enabled: bool
    permissions: list[str]
    status: str = "not_connected"
    tools: list[dict[str, Any]] = Field(default_factory=list)
    last_error: str | None = None


class CommandOut(BaseModel):
    name: str
    description: str
    category: str
    args: str = ""
    agent_mode: bool = False


class CommandExecuteRequest(BaseModel):
    command: str = Field(min_length=1)
    args: str = ""
    project_id: str | None = None
    session_id: str | None = None


class WorkflowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    definition: dict[str, Any]
    enabled: bool = True


class WorkflowUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    definition: dict[str, Any] | None = None
    enabled: bool | None = None


class WorkflowOut(ORMModel):
    id: str
    name: str
    description: str
    definition: dict[str, Any]
    enabled: bool
    version: int
    created_at: datetime
    updated_at: datetime


class WorkflowRunOut(ORMModel):
    id: str
    workflow_id: str
    status: str
    context: dict[str, Any]
    node_states: dict[str, Any]
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class SettingsOut(BaseModel):
    permissions: dict[str, Any]
    appearance: dict[str, Any]
    router: dict[str, Any]
    data_dir: str
    version: str


class FileNode(BaseModel):
    name: str
    path: str
    type: Literal["file", "directory"]
    size: int | None = None
    modified_at: float | None = None
    children: list[FileNode] | None = None


class FileReadOut(BaseModel):
    path: str
    content: str
    size: int
    modified_at: float
    language: str


class FileWriteRequest(BaseModel):
    path: str = Field(min_length=1)
    content: str
    create_backup: bool = True


class PathRequest(BaseModel):
    path: str = Field(min_length=1)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    max_results: int = Field(default=100, ge=1, le=500)


class SearchResult(BaseModel):
    path: str
    line: int
    column: int
    preview: str


class ApprovalOut(ORMModel):
    id: str
    run_id: str
    tool_name: str
    arguments: dict[str, Any]
    reason: str
    status: str
    created_at: datetime
    resolved_at: datetime | None


class ApprovalDecision(BaseModel):
    approved: bool
    reason: str = ""
