import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppLayout } from "../layouts/app-layout";
import { SettingsPage } from "../pages/settings-page";
import { useAuthStore } from "../stores/auth-store";
import { useAppStore } from "../store/app-store";

vi.mock("../api/intelligence", () => ({
  intelligenceApi: {
    listTasks: vi.fn().mockResolvedValue({ items: [] }),
  },
}));

describe("product tour", () => {
  beforeEach(() => {
    window.localStorage.clear();
    useAuthStore.setState({
      initialized: true,
      user: {
        id: "tour-user",
        full_name: "Tour User",
        email: "tour@example.test",
        is_active: true,
        is_verified: true,
        created_at: "2026-12-01T00:00:00Z",
        last_login_at: null,
      },
    });
    useAppStore.setState({ isTourOpen: false, isNavigationOpen: false });
  });

  it("opens on first login, saves a skip, and can be replayed from Settings", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={["/tasks/new"]}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="/tasks/new" element={<p>New chat workspace</p>} />
              <Route path="/settings" element={<SettingsPage />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(await screen.findByTestId("product-tour-pointer")).toHaveAttribute(
      "data-placement",
      expect.stringMatching(/^(above|below)$/),
    );
    fireEvent.click(screen.getByRole("button", { name: "Skip tour" }));
    expect(window.localStorage.getItem("decisionmind-tour-completed:tour-user")).toBe(
      "true",
    );

    fireEvent.click(screen.getByRole("link", { name: "Settings" }));
    fireEvent.click(
      await within(screen.getByRole("main")).findByRole("button", {
        name: "Replay product tour",
      }),
    );
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("returns to the starting task for its real result spotlight", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    useAuthStore.setState({
      initialized: true,
      user: {
        id: "tour-user",
        full_name: "Tour User",
        email: "tour@example.test",
        is_active: true,
        is_verified: true,
        created_at: "2026-12-01T00:00:00Z",
        last_login_at: "2026-12-02T00:00:00Z",
      },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={["/tasks/task-1/workflow/run-1"]}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route
                path="/tasks/:taskId/workflow/:runId"
                element={
                  <section>
                    <header data-tour="final-result">Saved task result</header>
                  </section>
                }
              />
              <Route path="/tasks/new" element={<p>New chat workspace</p>} />
              <Route
                path="/agent-activity"
                element={<section data-tour="agent-activity">Saved activity</section>}
              />
              <Route
                path="/knowledge-base"
                element={<section data-tour="research-evidence">Knowledge Base</section>}
              />
              <Route
                path="/tasks/history"
                element={<section data-tour="history-page">History</section>}
              />
              <Route path="/settings" element={<SettingsPage />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    fireEvent.click(await screen.findByRole("button", { name: "Help & tour" }));
    for (let step = 2; step <= 8; step += 1) {
      fireEvent.click(await screen.findByRole("button", { name: "Next" }));
      await screen.findByText(`${step} / 11`);
    }

    expect(await screen.findByText("Saved task result")).toBeInTheDocument();
    expect(
      await screen.findByTestId("product-tour-pointer"),
    ).toHaveAttribute("data-placement", expect.stringMatching(/^(above|below)$/));
    expect(
      screen.queryByText(/This part is not available on the current screen/),
    ).not.toBeInTheDocument();
  });
});
