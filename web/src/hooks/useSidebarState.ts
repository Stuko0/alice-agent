import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "@/lib/api";
import { useBelowBreakpoint } from "@nous-research/ui/hooks/use-below-breakpoint";

export const SIDEBAR_COLLAPSED_KEY = "alice-sidebar-collapsed";

/** Sidebar mobile/collapsed state + token-analytics config gate for App(). */
export function useSidebarState() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const closeMobile = useCallback(() => setMobileOpen(false), []);

  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "true";
    } catch {
      return false;
    }
  });
  const toggleCollapsed = useCallback(() => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(SIDEBAR_COLLAPSED_KEY, String(next));
      } catch { /* localStorage may be unavailable in private browsing */ }
      return next;
    });
  }, []);

  const isMobile = useBelowBreakpoint(1024);
  const isDesktopCollapsed = collapsed && !isMobile;
  const tooltipWarmRef = useRef(0);

  const [showTokenAnalytics, setShowTokenAnalytics] = useState(false);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- async config load on mount
    api
      .getConfig()
      .then((cfg) => {
        const dash = (cfg?.dashboard ?? {}) as { show_token_analytics?: unknown };
        setShowTokenAnalytics(dash.show_token_analytics === true);
      })
      .catch(() => setShowTokenAnalytics(false));
  }, []);

  return {
    mobileOpen,
    setMobileOpen,
    closeMobile,
    collapsed,
    toggleCollapsed,
    isDesktopCollapsed,
    tooltipWarmRef,
    showTokenAnalytics,
  };
}
