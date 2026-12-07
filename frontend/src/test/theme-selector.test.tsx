import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ThemeSelector } from "../components/theme-selector";
import {
  THEME_STORAGE_KEY,
  getInitialTheme,
  useThemeStore,
} from "../stores/theme-store";

describe("ThemeSelector", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.dataset.theme = "dark";
    document.documentElement.style.colorScheme = "dark";
    useThemeStore.setState({ theme: "dark" });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("restores a saved preference when no initial document theme is present", () => {
    document.documentElement.removeAttribute("data-theme");
    localStorage.setItem(THEME_STORAGE_KEY, "light");

    expect(getInitialTheme()).toBe("light");
  });

  it("applies and persists the selected theme", () => {
    render(<ThemeSelector />);

    fireEvent.click(screen.getByRole("radio", { name: /light/i }));

    expect(document.documentElement.dataset.theme).toBe("light");
    expect(document.documentElement.style.colorScheme).toBe("light");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");
    expect(screen.getByRole("radio", { name: /light/i })).toBeChecked();
  });

  it("reports when the browser cannot save the preference", () => {
    const setItem = vi
      .spyOn(Storage.prototype, "setItem")
      .mockImplementation(() => {
        throw new DOMException("Storage is unavailable", "QuotaExceededError");
      });
    render(<ThemeSelector />);

    fireEvent.click(screen.getByRole("radio", { name: /light/i }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "could not save your theme preference",
    );
    expect(document.documentElement.dataset.theme).toBe("dark");
    setItem.mockRestore();
  });
});
