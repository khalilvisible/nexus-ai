import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/AppShell";

const AgentsPage = lazy(() =>
  import("./pages/AgentsPage").then((module) => ({ default: module.AgentsPage }))
);
const ChatPage = lazy(() =>
  import("./pages/ChatPage").then((module) => ({ default: module.ChatPage }))
);
const Dashboard = lazy(() =>
  import("./pages/Dashboard").then((module) => ({ default: module.Dashboard }))
);
const GameStudioPage = lazy(() =>
  import("./pages/GameStudioPage").then((module) => ({ default: module.GameStudioPage }))
);
const FilesPage = lazy(() =>
  import("./pages/FilesPage").then((module) => ({ default: module.FilesPage }))
);
const NotFound = lazy(() =>
  import("./pages/NotFound").then((module) => ({ default: module.NotFound }))
);
const ProjectsPage = lazy(() =>
  import("./pages/ProjectsPage").then((module) => ({ default: module.ProjectsPage }))
);
const SettingsPage = lazy(() =>
  import("./pages/SettingsPage").then((module) => ({ default: module.SettingsPage }))
);
const SkillsPage = lazy(() =>
  import("./pages/SkillsPage").then((module) => ({ default: module.SkillsPage }))
);
const TerminalPage = lazy(() =>
  import("./pages/TerminalPage").then((module) => ({ default: module.TerminalPage }))
);
const WorkflowsPage = lazy(() =>
  import("./pages/WorkflowsPage").then((module) => ({ default: module.WorkflowsPage }))
);
const IntelligencePage = lazy(() =>
  import("./pages/IntelligencePage").then((module) => ({ default: module.IntelligencePage }))
);
const ModelHubPage = lazy(() =>
  import("./pages/ModelHubPage").then((module) => ({ default: module.ModelHubPage }))
);

function RouteFallback() {
  return (
    <div className="flex h-full items-center justify-center">
      <div className="h-5 w-5 animate-spin rounded-full border-2 border-[var(--border)] border-t-[var(--accent)]" />
    </div>
  );
}

export function App() {
  return (
    <Suspense fallback={<RouteFallback />}>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<Dashboard />} />
          <Route path="chat" element={<ChatPage />} />
          <Route path="projects" element={<ProjectsPage />} />
          <Route path="files" element={<FilesPage />} />
          <Route path="games" element={<GameStudioPage />} />
          <Route path="agents" element={<AgentsPage />} />
          <Route path="workflows" element={<WorkflowsPage />} />
          <Route path="intelligence" element={<IntelligencePage />} />
          <Route path="hub" element={<ModelHubPage />} />
          <Route path="skills" element={<SkillsPage />} />
          <Route path="terminal" element={<TerminalPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="index.html" element={<Navigate to="/" replace />} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
