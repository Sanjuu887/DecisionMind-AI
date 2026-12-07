import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { AuthLayout } from "../layouts/auth-layout";

describe("AuthLayout", () => {
  it("prioritizes the account form on small screens and preserves desktop order", () => {
    const { container } = render(
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route element={<AuthLayout />}>
            <Route path="/" element={<p>Account form</p>} />
          </Route>
        </Routes>
      </MemoryRouter>,
    );
    const sections = container.querySelectorAll("main > section");

    expect(sections).toHaveLength(2);
    expect(sections[0]).toHaveClass("order-2", "lg:order-1");
    expect(sections[1]).toHaveClass("order-1", "lg:order-2");
  });
});
