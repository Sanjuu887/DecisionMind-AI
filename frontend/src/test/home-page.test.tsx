import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { HomePage } from "../pages/home-page";

describe("HomePage", () => {
  it("explains the product and offers registration and sign-in paths", () => {
    render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );

    expect(
      screen.getByRole("heading", {
        name: "Think clearly. Decide confidently.",
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Start free/ })).toHaveAttribute(
      "href",
      "/register",
    );
    expect(
      within(screen.getByRole("banner")).getByRole("link", { name: "Sign in" }),
    ).toHaveAttribute(
      "href",
      "/login",
    );
    expect(
      screen.getByText("Evidence before opinion · clarity before action"),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Watch 3D hub" })).toHaveAttribute(
      "href",
      "#orbital-hub",
    );
    expect(
      screen.getByText("Move pointer to explore · focus the hub and use arrow keys"),
    ).toBeInTheDocument();
  });

  it("carries a selected example into registration as a task draft", () => {
    window.sessionStorage.clear();
    render(
      <MemoryRouter>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/register" element={<p>Registration</p>} />
        </Routes>
      </MemoryRouter>,
    );

    fireEvent.click(
      screen.getByRole("button", {
        name: /Learn a concept/,
      }),
    );

    expect(screen.getByText("Registration")).toBeInTheDocument();
    expect(window.sessionStorage.getItem("decisionmind-task-draft")).toBe(
      "Explain a machine-learning concept in simple language with an everyday example.",
    );
  });

  it("opens mobile navigation and closes it after selecting a section", () => {
    render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );

    fireEvent.click(
      screen.getByRole("button", { name: "Open main navigation" }),
    );
    const mobileNavigation = screen.getByRole("navigation", {
      name: "Mobile main navigation",
    });

    expect(
      within(mobileNavigation).getByRole("link", { name: "Use cases" }),
    ).toHaveAttribute("href", "#cases");
    fireEvent.click(
      within(mobileNavigation).getByRole("link", { name: "Use cases" }),
    );

    expect(
      screen.queryByRole("navigation", { name: "Mobile main navigation" }),
    ).not.toBeInTheDocument();
  });

  it("filters use-case examples by category", () => {
    render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Comparisons" }));

    expect(
      screen.getByRole("button", { name: /Compare technologies/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Compare constrained options/ }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Learn a concept/ }),
    ).not.toBeInTheDocument();
  });

  it("exposes a scrollable use-case rail with scroll-linked progress", () => {
    render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );

    const rail = screen.getByRole("region", { name: "Use-case examples" });
    expect(rail).toHaveAttribute("tabindex", "0");
    expect(rail).toHaveClass("overflow-x-auto", "snap-x");

    Object.defineProperty(rail, "scrollWidth", {
      configurable: true,
      value: 600,
    });
    Object.defineProperty(rail, "clientWidth", {
      configurable: true,
      value: 300,
    });
    Object.defineProperty(rail, "scrollLeft", {
      configurable: true,
      value: 150,
    });
    fireEvent.scroll(rail);

    expect(
      screen.getByRole("progressbar", { name: "Use-case carousel position" }),
    ).toHaveAttribute("aria-valuenow", "50");
  });

  it("supports keyboard navigation through use-case cards", () => {
    render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );

    const rail = screen.getByRole("region", { name: "Use-case examples" });
    const scrollBy = vi.fn();
    Object.defineProperty(rail, "scrollBy", {
      configurable: true,
      value: scrollBy,
    });

    fireEvent.keyDown(rail, { key: "ArrowRight" });

    expect(scrollBy).toHaveBeenCalledWith(
      expect.objectContaining({ left: 220 }),
    );
  });
});
