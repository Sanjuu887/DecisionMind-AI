import { useEffect, type PropsWithChildren } from "react";
import { authApi } from "../../api/client";
import { setAccessToken } from "../../api/client";
import { useAuthStore } from "../../stores/auth-store";

export function AuthProvider({ children }: PropsWithChildren) {
  const setUser = useAuthStore((state) => state.setUser);
  const setInitialized = useAuthStore((state) => state.setInitialized);

  useEffect(() => {
    let active = true;
    async function initialize() {
      try {
        const refreshed = await authApi.refresh();
        if (!active) return;
        if (!refreshed) {
          setAccessToken(null);
          setUser(null);
          setInitialized(true);
          return;
        }
        setAccessToken(refreshed.access_token);
        const user = await authApi.me();
        if (!active) return;
        setUser(user);
      } catch {
        setAccessToken(null);
        setUser(null);
      } finally {
        if (active) setInitialized(true);
      }
    }
    void initialize();
    return () => {
      active = false;
    };
  }, [setInitialized, setUser]);

  return children;
}
