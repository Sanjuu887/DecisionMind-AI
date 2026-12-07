import { lazy, Suspense } from "react";
import { createBrowserRouter } from "react-router-dom";
import { ProtectedRoute } from "./routes/protected-route";
import { PublicOnlyRoute } from "./routes/public-only-route";
import { AppLayout } from "./layouts/app-layout";
import { AuthLayout } from "./layouts/auth-layout";
import { LoginPage } from "./pages/auth/login-page";
import { RegisterPage } from "./pages/auth/register-page";
import { ForgotPasswordPage } from "./pages/auth/forgot-password-page";
import { ResetPasswordPage } from "./pages/auth/reset-password-page";
import { HomePage } from "./pages/home-page";

const DecisionWorkspacePage = lazy(() =>
  import("./pages/decision-workspace-page").then((module) => ({
    default: module.DecisionWorkspacePage,
  })),
);
const OverviewPage = lazy(() =>
  import("./pages/overview-page").then((module) => ({
    default: module.OverviewPage,
  })),
);
const ProfilePage = lazy(() =>
  import("./pages/profile-page").then((module) => ({
    default: module.ProfilePage,
  })),
);
const DecisionEditorPage = lazy(() =>
  import("./pages/decision-editor-page").then((module) => ({
    default: module.DecisionEditorPage,
  })),
);
const DecisionHistoryPage = lazy(() =>
  import("./pages/decision-history-page").then((module) => ({
    default: module.DecisionHistoryPage,
  })),
);
const UnderstandingPage = lazy(() =>
  import("./pages/understanding-page").then((module) => ({
    default: module.UnderstandingPage,
  })),
);
const KnowledgeBasePage = lazy(() =>
  import("./pages/knowledge-base-page").then((module) => ({
    default: module.KnowledgeBasePage,
  })),
);
const TaskWorkspacePage = lazy(() =>
  import("./pages/task-workspace-page").then((module) => ({
    default: module.TaskWorkspacePage,
  })),
);
const TaskHistoryPage = lazy(() =>
  import("./pages/task-history-page").then((module) => ({
    default: module.TaskHistoryPage,
  })),
);
const AgentActivityPage = lazy(() =>
  import("./pages/agent-activity-page").then((module) => ({
    default: module.AgentActivityPage,
  })),
);
const AnalyticsPage = lazy(() =>
  import("./pages/analytics-page").then((module) => ({
    default: module.AnalyticsPage,
  })),
);
const ReportsPage = lazy(() =>
  import("./pages/reports-page").then((module) => ({
    default: module.ReportsPage,
  })),
);
const SettingsPage = lazy(() =>
  import("./pages/settings-page").then((module) => ({
    default: module.SettingsPage,
  })),
);

function DecisionWorkspaceRoute() {
  return (
    <Suspense fallback={<p role="status">Loading decision workspace...</p>}>
      <DecisionWorkspacePage />
    </Suspense>
  );
}

export const router = createBrowserRouter([
  {
    element: <PublicOnlyRoute />,
    children: [
      { path: "/", element: <HomePage /> },
      {
        element: <AuthLayout />,
        children: [
          { path: "/login", element: <LoginPage /> },
          { path: "/register", element: <RegisterPage /> },
          { path: "/forgot-password", element: <ForgotPasswordPage /> },
          { path: "/reset-password", element: <ResetPasswordPage /> },
        ],
      },
    ],
  },
  {
    element: (
      <Suspense fallback={<p role="status">Loading workspace...</p>}>
        <ProtectedRoute />
      </Suspense>
    ),
    children: [
      {
        element: <AppLayout />,
        children: [
          { path: "/overview", element: <OverviewPage /> },
          { path: "/tasks/new", element: <TaskWorkspacePage /> },
          { path: "/tasks/history", element: <TaskHistoryPage /> },
          { path: "/tasks/:taskId", element: <TaskWorkspacePage /> },
          { path: "/tasks/:taskId/workflow/:runId", element: <TaskWorkspacePage /> },
          { path: "/decisions/new", element: <DecisionEditorPage /> },
          { path: "/decisions/workspace", element: <DecisionWorkspaceRoute /> },
          { path: "/decisions/:decisionId/workspace/*", element: <DecisionWorkspaceRoute /> },
          { path: "/decisions/history", element: <DecisionHistoryPage /> },
          { path: "/decisions/:decisionId/understanding", element: <UnderstandingPage /> },
          { path: "/decisions/:decisionId", element: <DecisionEditorPage /> },
          { path: "/knowledge-base", element: <KnowledgeBasePage /> },
          { path: "/agent-activity", element: <AgentActivityPage /> },
          { path: "/analytics", element: <AnalyticsPage /> },
          { path: "/reports", element: <ReportsPage /> },
          { path: "/settings", element: <SettingsPage /> },
          { path: "/profile", element: <ProfilePage /> },
        ],
      },
    ],
  },
]);
