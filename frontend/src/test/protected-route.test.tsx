import { MemoryRouter, Route, Routes } from "react-router-dom";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { ProtectedRoute } from "../routes/protected-route";
import { useAuthStore } from "../stores/auth-store";

describe("ProtectedRoute", () => {
  beforeEach(() => {
    useAuthStore.setState({ user: null, initialized: true });
  });

  it("redirects unauthenticated users to login", () => {
    render(
      <MemoryRouter initialEntries={["/overview"]}>
        <Routes>
          <Route element={<ProtectedRoute />}>
            <Route path="/overview" element={<p>Protected content</p>} />
          </Route>
          <Route path="/login" element={<p>Login route</p>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("Login route")).toBeInTheDocument();
  });

  it("renders protected content for an initialized authenticated user", () => {
    useAuthStore.setState({
      initialized: true,
      user: {
        id: "123",
        full_name: "Test User",
        email: "test@example.com",
        is_active: true,
        is_verified: false,
        created_at: "2026-12-03T00:00:00Z",
        last_login_at: null,
      },
    });
    render(
      <MemoryRouter initialEntries={["/overview"]}>
        <Routes>
          <Route element={<ProtectedRoute />}>
            <Route path="/overview" element={<p>Protected content</p>} />
          </Route>
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("Protected content")).toBeInTheDocument();
  });
});
