import { useState, type FocusEvent, type MouseEvent } from "react";

/** Shared hover/focus tooltip anchor state for collapsed sidebar controls. */
export function useTooltipAnchor() {
  const [hovered, setHovered] = useState(false);
  const [tooltipAnchor, setTooltipAnchor] = useState<HTMLElement | null>(null);

  const showTooltip = (event: MouseEvent<HTMLElement> | FocusEvent<HTMLElement>) => {
    setHovered(true);
    setTooltipAnchor(event.currentTarget);
  };

  const hideTooltip = () => {
    setHovered(false);
    setTooltipAnchor(null);
  };

  return { hovered, tooltipAnchor, showTooltip, hideTooltip };
}
