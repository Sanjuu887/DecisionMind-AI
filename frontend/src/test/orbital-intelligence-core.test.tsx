import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OrbitalIntelligenceCore } from "../components/orbital-intelligence-core";

describe("OrbitalIntelligenceCore", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows a visible accessible fallback when WebGL is unavailable", async () => {
    vi.stubGlobal("WebGLRenderingContext", undefined);

    render(<OrbitalIntelligenceCore label="Test orbital core" />);

    expect(
      await screen.findByText("3D rendering is unavailable in this browser."),
    ).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Test orbital core" })).toHaveClass(
      "orbital-core",
    );
    expect(document.querySelectorAll(".orbital-fallback-ring")).toHaveLength(3);
  });
});
