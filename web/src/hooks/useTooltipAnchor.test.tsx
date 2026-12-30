// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it } from "vitest";

import { useTooltipAnchor } from "./useTooltipAnchor";

function Harness() {
  const { hovered, tooltipAnchor, showTooltip, hideTooltip } = useTooltipAnchor();
  return (
    <div>
      <button data-testid="trigger" onClick={showTooltip as never}>open</button>
      <button data-testid="close" onClick={hideTooltip}>close</button>
      <span data-testid="state">{hovered ? "on" : "off"}</span>
      <span data-testid="anchor">{tooltipAnchor?.tagName ?? "none"}</span>
    </div>
  );
}

describe("useTooltipAnchor", () => {
  it("toggles hover and captures the anchor element", () => {
    const host = document.createElement("div");
    document.body.appendChild(host);
    const root = createRoot(host);
    act(() => root.render(<Harness />));
    expect(host.querySelector('[data-testid="state"]')?.textContent).toBe("off");

    act(() => host.querySelector<HTMLButtonElement>('[data-testid="trigger"]')?.click());
    expect(host.querySelector('[data-testid="state"]')?.textContent).toBe("on");
    expect(host.querySelector('[data-testid="anchor"]')?.textContent).toBe("BUTTON");

    act(() => host.querySelector<HTMLButtonElement>('[data-testid="close"]')?.click());
    expect(host.querySelector('[data-testid="state"]')?.textContent).toBe("off");
    expect(host.querySelector('[data-testid="anchor"]')?.textContent).toBe("none");

    act(() => root.unmount());
    host.remove();
  });
});
