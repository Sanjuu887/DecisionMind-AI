import type { AuthResponse, RefreshResponse, UserProfile } from "../types/auth";

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000/api/v1";

export function getWebSocketUrl(path: string): string {
  const url = new URL(`${API_BASE_URL}${path}`);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.toString();
}

let accessToken: string | null = null;
let refreshPromise: Promise<RefreshResponse | null> | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

function getCsrfToken(): string | null {
  const match = document.cookie
    .split("; ")
    .find((item) => item.startsWith("dm_csrf="));
  return match ? decodeURIComponent(match.split("=")[1]) : null;
}

async function parseJson(response: Response): Promise<any> {
  const contentType = response.headers.get("content-type");
  if (contentType?.includes("application/json")) {
    return response.json();
  }
  return null;
}

async function refreshAccessToken(): Promise<RefreshResponse | null> {
  if (refreshPromise) return refreshPromise;
  const csrf = getCsrfToken();
  if (!csrf) return null;
  refreshPromise = (async () => {
    const response = await fetch(`${API_BASE_URL}/auth/refresh`, {
      method: "POST",
      credentials: "include",
      headers: { "X-CSRF-Token": csrf },
    });
    if (!response.ok) return null;
    return parseJson(response) as Promise<RefreshResponse>;
  })();
  try {
    return await refreshPromise;
  } finally {
    refreshPromise = null;
  }
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  allowRefresh = true,
): Promise<T> {
  const method = options.method?.toUpperCase() ?? "GET";
  const headers = new Headers(options.headers);
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  if (method !== "GET" && method !== "HEAD") {
    const csrf = getCsrfToken();
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }
  if (
    options.body &&
    !(options.body instanceof FormData) &&
    !headers.has("Content-Type")
  ) {
    headers.set("Content-Type", "application/json");
  }

  let response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
    credentials: "include",
  });

  if (response.status === 401 && allowRefresh && !path.startsWith("/auth/login") && !path.startsWith("/auth/register")) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      setAccessToken(refreshed.access_token);
      headers.set("Authorization", `Bearer ${refreshed.access_token}`);
      response = await fetch(`${API_BASE_URL}${path}`, {
        ...options,
        headers,
        credentials: "include",
      });
    }
  }

  const payload = await parseJson(response);
  if (!response.ok) {
    const error = payload?.error;
    throw new Error(error?.message ?? "The request could not be completed");
  }
  return payload as T;
}

export async function apiDownload(path: string): Promise<Blob> {
  const headers = new Headers();
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const csrf = getCsrfToken();
  if (csrf) headers.set("X-CSRF-Token", csrf);
  let response = await fetch(`${API_BASE_URL}${path}`, {
    headers,
    credentials: "include",
  });
  if (response.status === 401) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      setAccessToken(refreshed.access_token);
      headers.set("Authorization", `Bearer ${refreshed.access_token}`);
      response = await fetch(`${API_BASE_URL}${path}`, {
        headers,
        credentials: "include",
      });
    }
  }
  if (!response.ok) {
    const payload = await parseJson(response);
    throw new Error(
      payload?.error?.message ?? "The download could not be completed",
    );
  }
  return response.blob();
}

export const authApi = {
  register(body: { full_name: string; email: string; password: string; confirm_password: string }) {
    return apiRequest<AuthResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify(body),
    }, false);
  },
  login(body: { email: string; password: string }) {
    return apiRequest<AuthResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify(body),
    }, false);
  },
  demoStatus() {
    return apiRequest<{ enabled: boolean; environment: string }>(
      "/auth/demo/status",
      {},
      false,
    );
  },
  demoLogin() {
    return apiRequest<AuthResponse>("/auth/demo", {
      method: "POST",
    }, false);
  },
  me() {
    return apiRequest<UserProfile>("/auth/me");
  },
  refresh() {
    return refreshAccessToken();
  },
  logout() {
    return apiRequest<{ message: string }>("/auth/logout", { method: "POST" }, false);
  },
  updateProfile(full_name: string) {
    return apiRequest<UserProfile>("/auth/me", {
      method: "PATCH",
      body: JSON.stringify({ full_name }),
    });
  },
  forgotPassword(email: string) {
    return apiRequest<{ message: string; reset_token?: string }>("/auth/forgot-password", {
      method: "POST",
      body: JSON.stringify({ email }),
    });
  },
  resetPassword(body: { token: string; password: string; confirm_password: string }) {
    return apiRequest<{ message: string }>("/auth/reset-password", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
};
