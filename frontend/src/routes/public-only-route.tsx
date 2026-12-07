import { Navigate, Outlet } from "react-router-dom";
import { useAuthStore } from "../stores/auth-store";

export function PublicOnlyRoute() {
  const initialized = useAuthStore((state) => state.initialized);
  const user = useAuthStore((state) => state.user);

  if (!initialized) {
    return <main className="flex min-h-screen items-center justify-center">Loading...</main>;
  }
  if (user) return <Navigate to="/tasks/new" replace />;
  return <Outlet />;
}
