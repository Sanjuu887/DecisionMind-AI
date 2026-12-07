import { useState } from "react";
import {
  useThemeStore,
  type ThemePreference,
} from "../stores/theme-store";

const themes: Array<{ value: ThemePreference; label: string; detail: string }> = [
  { value: "light", label: "Light", detail: "Soft grey canvas and white surfaces" },
  { value: "dark", label: "Dark", detail: "The original deep charcoal workspace" },
];

export function ThemeSelector() {
  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);
  const [error, setError] = useState("");

  const selectTheme = (value: ThemePreference) => {
    try {
      setTheme(value);
      setError("");
    } catch {
      setError("This browser could not save your theme preference. Please check its storage settings and try again.");
    }
  };

  return (
    <fieldset className="min-w-0">
      <legend className="text-sm font-semibold text-[#f5f2eb]">
        Appearance
      </legend>
      <p className="mt-1 text-sm leading-6 text-[#9ca6b5]">
        Choose a theme for this browser. Your choice is saved on this device.
      </p>
      <div
        role="radiogroup"
        aria-label="Color theme"
        className="mt-4 grid gap-3 sm:grid-cols-2"
      >
        {themes.map((option) => (
          <label
            key={option.value}
            className="flex min-w-0 cursor-pointer items-start gap-3 rounded-xl border border-white/10 bg-[#080b0f] p-3 hover:border-teal-300/30"
          >
            <input
              type="radio"
              name="color-theme"
              value={option.value}
              checked={theme === option.value}
              onChange={() => selectTheme(option.value)}
              className="mt-1 size-4 shrink-0 accent-teal-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-400"
            />
            <span className="min-w-0">
              <span className="block text-sm font-semibold text-[#e2e7ec]">
                {option.label}
              </span>
              <span className="mt-0.5 block text-xs leading-5 text-[#74808e]">
                {option.detail}
              </span>
            </span>
          </label>
        ))}
      </div>
      {error ? (
        <p role="alert" className="mt-3 text-sm text-rose-200">
          {error}
        </p>
      ) : (
        <p role="status" aria-live="polite" className="sr-only">
          Using {theme} theme.
        </p>
      )}
    </fieldset>
  );
}
