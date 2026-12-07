import { useEffect, useState } from "react";
import {
  BookOpen,
  ChevronDown,
  CircleHelp,
  History,
  MessageSquarePlus,
  Settings,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { Link, NavLink, Outlet, useLocation, useNavigate, useParams } from "react-router-dom";
import { authApi, setAccessToken } from "../api/client";
import { intelligenceApi } from "../api/intelligence";
import { DecisionMindLogo } from "../components/decisionmind-logo";
import { ProductTour } from "../components/product-tour";
import { isSimpleConversationTask } from "../lib/task-presentation";
import { useAuthStore } from "../stores/auth-store";
import { useAppStore } from "../store/app-store";

const navigation = [
  { label: "New chat", path: "/tasks/new", icon: MessageSquarePlus, tour: "new-chat" },
  { label: "History", path: "/tasks/history", icon: History, tour: "history" },
  { label: "Knowledge Base", path: "/knowledge-base", icon: BookOpen, tour: "knowledge-base" },
  { label: "Settings", path: "/settings", icon: Settings, tour: "settings" },
];

const progressSteps = ["Frame", "Clarify", "3D Hub", "Decision Brief"];

export function AppLayout() {
  const [loggingOut, setLoggingOut] = useState(false);
  const user = useAuthStore((state) => state.user);
  const clear = useAuthStore((state) => state.clear);
  const openTour = useAppStore((state) => state.openTour);
  const navigate = useNavigate();
  const location = useLocation();
  const { taskId } = useParams();
  const recentTasks = useQuery({
    queryKey: ["general-tasks"],
    queryFn: intelligenceApi.listTasks,
  });
  const currentTask = recentTasks.data?.items.find((task) => task.id === taskId);
  const pageTitle =
    navigation.find(({ path }) =>
      path === "/tasks/new"
        ? location.pathname.startsWith("/tasks/") &&
          location.pathname !== "/tasks/history"
        : location.pathname === path || location.pathname.startsWith(`${path}/`),
    )?.label ??
    (location.pathname.startsWith("/profile")
      ? "Profile"
      : location.pathname.startsWith("/overview")
        ? "Overview"
        : "Workspace");
  const isTaskRoute =
    location.pathname.startsWith("/tasks/") &&
    location.pathname !== "/tasks/history";
  const showTaskProgress =
    isTaskRoute &&
    Boolean(currentTask && !isSimpleConversationTask(currentTask));
  const progressIndex =
    currentTask?.result || currentTask?.status === "COMPLETED"
      ? 3
      : currentTask?.status === "RUNNING"
        ? 2
        : currentTask?.status === "NEEDS_INPUT"
          ? 1
          : 0;

  useEffect(() => {
    if (
      user?.id &&
      window.localStorage.getItem(`decisionmind-tour-completed:${user.id}`) !== "true"
    ) {
      openTour();
    }
  }, [openTour, user?.id]);

  async function logout() {
    setLoggingOut(true);
    let logoutWarning = "";
    try {
      await authApi.logout();
    } catch {
      logoutWarning =
        "The server could not confirm sign-out. Your local session has been cleared.";
    } finally {
      setAccessToken(null);
      clear();
      navigate("/login", {
        replace: true,
        state: logoutWarning ? { logoutWarning } : null,
      });
      setLoggingOut(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#07090c] text-[#f5f2eb]">
      <a
        href="#workspace-content"
        className="sr-only z-[80] focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:rounded-lg focus:bg-[#f5f2eb] focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-[#07090c] focus:shadow-lg"
      >
        Skip to content
      </a>
      <header className="sticky top-0 z-30 border-b border-white/[0.08] bg-[#07090c]/95 backdrop-blur-xl">
        <div className="mx-auto grid min-h-[68px] max-w-[1600px] grid-cols-[1fr_auto] items-center gap-x-3 px-4 sm:flex sm:gap-5 sm:px-7 lg:px-10">
          <DecisionMindLogo to="/tasks/new" className="shrink-0" />
          <nav
            id="primary-navigation"
            aria-label="Primary navigation"
            className="col-span-2 row-start-2 flex min-w-0 items-center gap-1 border-t border-white/[0.045] py-1 sm:flex-1 sm:overflow-x-auto sm:border-t-0 sm:py-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
          >
            {navigation.map(({ label, path, icon: Icon, tour }) => {
              const active =
                path === "/tasks/new"
                  ? location.pathname.startsWith("/tasks/") &&
                    location.pathname !== "/tasks/history"
                  : location.pathname === path ||
                    location.pathname.startsWith(`${path}/`);
              return (
                <NavLink
                  key={path}
                  to={path}
                  data-tour={tour}
                  aria-label={label}
                  title={label}
                  className={`flex min-w-0 flex-1 flex-col items-center justify-center gap-0 rounded-lg px-1 py-1 text-[9px] font-medium leading-tight transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300 sm:inline-flex sm:h-10 sm:flex-initial sm:flex-row sm:gap-2 sm:px-3.5 sm:py-0 sm:text-sm sm:leading-normal ${
                    active
                      ? "bg-teal-300/[0.09] text-teal-200"
                      : "text-[#9ca6b5] hover:bg-white/[0.05] hover:text-[#f5f2eb]"
                  }`}
                >
                  <Icon aria-hidden="true" size={16} />
                  <span className="max-w-full truncate sm:max-w-none">{label}</span>
                </NavLink>
              );
            })}
          </nav>
          <div className="col-start-2 row-start-1 flex shrink-0 items-center gap-2 sm:ml-auto">
            <button
              type="button"
              data-tour="help"
              aria-label="Help & tour"
              title="Help and product tour"
              className="inline-flex size-9 items-center justify-center rounded-lg border border-white/10 text-[#9ca6b5] hover:border-white/20 hover:bg-white/[0.05] hover:text-white"
              onClick={openTour}
            >
              <CircleHelp aria-hidden="true" size={17} />
            </button>
            <details className="group relative">
              <summary
                aria-label="Open profile menu"
                className="flex size-10 cursor-pointer list-none items-center gap-2 rounded-full border border-white/10 bg-[#11161d] p-1 hover:border-white/20 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300 sm:w-auto sm:rounded-lg sm:px-2"
              >
                <span className="grid size-7 shrink-0 place-items-center rounded-full bg-[#e0ae52] text-[10px] font-bold text-[#17120a]">
                  {user?.full_name
                    ?.split(/\s+/)
                    .slice(0, 2)
                    .map((part) => part[0]?.toUpperCase())
                    .join("") || "U"}
                </span>
                <span className="hidden max-w-28 truncate text-xs font-medium text-[#c2c9d1] sm:block">
                  {user?.full_name ?? "Account"}
                </span>
                <ChevronDown aria-hidden="true" size={14} className="hidden text-[#74808e] sm:block" />
              </summary>
              <div className="absolute right-0 top-full z-50 mt-2 w-52 rounded-xl border border-white/10 bg-[#11161d] p-2 text-[#dce1e6] shadow-2xl shadow-black/50">
                <Link
                  to="/profile"
                  className="block rounded-lg px-3 py-2 text-sm text-[#c2c9d1] hover:bg-white/[0.06] hover:text-white"
                >
                  Profile
                </Link>
                <button
                  type="button"
                  className="w-full rounded-lg px-3 py-2 text-left text-sm text-rose-300 hover:bg-rose-400/[0.08] disabled:opacity-50"
                  disabled={loggingOut}
                  onClick={() => void logout()}
                >
                  {loggingOut ? "Signing out…" : "Sign out"}
                </button>
              </div>
            </details>
          </div>
        </div>
        <div className="flex h-8 items-center justify-between border-t border-white/[0.045] px-4 sm:px-7 lg:px-10">
          <p className="truncate font-mono text-[9px] uppercase tracking-[0.14em] text-[#687482]">
            Workspace <span className="mx-1.5 text-[#3e4752]">/</span> {pageTitle}
          </p>
          {recentTasks.isError && (
            <button
              type="button"
              aria-label="Retry loading conversation list"
              className="text-[10px] text-teal-200 underline underline-offset-2 hover:text-white"
              onClick={() => void recentTasks.refetch()}
            >
              Retry conversations
            </button>
          )}
        </div>
      </header>

      {showTaskProgress && (
        <div
          aria-label="Conversation progress"
          className="border-b border-white/[0.06] bg-[#0a0d11]"
        >
          <ol className="mx-auto grid max-w-4xl grid-cols-4 px-4 py-3 sm:px-7">
            {progressSteps.map((step, index) => {
              const complete = index < progressIndex;
              const active = index === progressIndex;
              return (
                <li
                  key={step}
                  className={`flex min-w-0 flex-col items-start gap-1 text-[10px] sm:text-xs ${
                    active
                      ? "text-teal-200"
                      : complete
                        ? "text-[#b8c2ca]"
                        : "text-[#5d6875]"
                  }`}
                  aria-current={active ? "step" : undefined}
                >
                  <span className="relative flex w-full items-center">
                    <span
                      className={`relative z-[1] grid size-5 shrink-0 place-items-center rounded-full border bg-[#0a0d11] font-mono text-[9px] ${
                        active
                          ? "border-teal-300 bg-teal-300/10 text-teal-200"
                          : complete
                            ? "border-teal-400/35 bg-teal-400/10 text-teal-200"
                            : "border-white/10 text-[#64707e]"
                      }`}
                    >
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    {index < progressSteps.length - 1 && (
                      <span
                        aria-hidden="true"
                        className={`absolute left-5 right-0 h-px ${
                          index < progressIndex ? "bg-teal-400/60" : "bg-white/10"
                        }`}
                      />
                    )}
                  </span>
                  <span className="truncate">{step}</span>
                </li>
              );
            })}
          </ol>
        </div>
      )}

      <main
        id="workspace-content"
        tabIndex={-1}
        className="dm-workspace mx-auto min-h-[calc(100vh-108px)] max-w-[1600px] px-4 py-6 sm:px-7 sm:py-8 lg:px-10"
      >
        <Outlet />
      </main>
      {user && <ProductTour userId={user.id} />}
    </div>
  );
}
