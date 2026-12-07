import { MemoryRouter, Route, Routes } from "react-router-dom";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { authApi } from "../api/client";
import { LoginPage } from "../pages/auth/login-page";

describe("LoginPage", () => {
  beforeEach(() => {
    vi.spyOn(authApi, "demoStatus").mockResolvedValue({
      enabled: false,
      environment: "test",
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows validation feedback for incomplete credentials", () => {
    render(
      <MemoryRouter>
        <LoginPage />
      </MemoryRouter>,
    );
    const form = screen.getByRole("button", { name: "Sign in" }).closest("form");
    if (!form) throw new Error("Login form was not found");
    fireEvent.submit(form);
    expect(screen.getByRole("alert")).toHaveTextContent("valid email");
  });

  it("allows the password visibility control to change input type", () => {
    render(
      <MemoryRouter>
        <LoginPage />
      </MemoryRouter>,
    );
    const password = screen.getByLabelText("Password");
    expect(password).toHaveAttribute("type", "password");
    fireEvent.click(screen.getByRole("button", { name: "Show" }));
    expect(password).toHaveAttribute("type", "text");
  });

  it("shows a sign-out warning passed from the authenticated workspace", () => {
    render(
      <MemoryRouter
        initialEntries={[
          {
            pathname: "/login",
            state: {
              logoutWarning:
                "The server could not confirm sign-out. Your local session has been cleared.",
            },
          },
        ]}
      >
        <LoginPage />
      </MemoryRouter>,
    );

    expect(screen.getByRole("status")).toHaveTextContent(
      "The server could not confirm sign-out",
    );
  });

  it("authenticates through the explicitly enabled development demo", async () => {
    const user = {
      id: "demo-user",
      full_name: "DecisionMind Demo",
      email: "decisionmind-demo@example.test",
      is_active: true,
      is_verified: false,
      created_at: "2026-12-01T00:00:00Z",
      last_login_at: null,
    };
    vi.mocked(authApi.demoStatus).mockResolvedValue({
      enabled: true,
      environment: "development",
    });
    vi.spyOn(authApi, "demoLogin").mockResolvedValue({
      access_token: "demo-access-token",
      token_type: "bearer",
      expires_in: 900,
      user,
    });
    render(
      <MemoryRouter initialEntries={["/login"]}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/tasks/new" element={<p>Authenticated task composer</p>} />
        </Routes>
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByRole("button", { name: "Demo for Testing" }));

    expect(await screen.findByText("Authenticated task composer")).toBeInTheDocument();
    expect(authApi.demoLogin).toHaveBeenCalledOnce();
  });

  it("does not offer demo login when the backend reports it disabled", async () => {
    render(
      <MemoryRouter>
        <LoginPage />
      </MemoryRouter>,
    );

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Development demo sign-in is disabled",
    );
    expect(
      screen.queryByRole("button", { name: "Demo for Testing" }),
    ).not.toBeInTheDocument();
  });
});
