import { afterEach, describe, expect, it, vi } from "vitest";
import { apiRequest, authApi, setAccessToken } from "../api/client";

afterEach(() => {
  setAccessToken(null);
  document.cookie = "dm_csrf=; Max-Age=0; path=/";
  vi.unstubAllGlobals();
});

describe("auth API refresh", () => {
  it("does not call refresh when there is no CSRF cookie", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(authApi.refresh()).resolves.toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("includes the CSRF token when refreshing an authenticated session", async () => {
    document.cookie = "dm_csrf=csrf-test-token; path=/";
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          access_token: "refreshed-access-token",
          token_type: "bearer",
          expires_in: 900,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(authApi.refresh()).resolves.toMatchObject({
      access_token: "refreshed-access-token",
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8000/api/v1/auth/refresh",
      expect.objectContaining({
        credentials: "include",
        headers: { "X-CSRF-Token": "csrf-test-token" },
      }),
    );
  });

  it("does not override the browser multipart boundary for form uploads", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 201,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const body = new FormData();
    body.append("file", new File(["text"], "notes.txt", { type: "text/plain" }));

    await apiRequest("/knowledge-documents", { method: "POST", body });

    const request = fetchMock.mock.calls[0][1] as RequestInit;
    expect(new Headers(request.headers).has("Content-Type")).toBe(false);
  });
});
