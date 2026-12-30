import { useContext } from "react";
import { ThemeContext, type ThemeContextValue } from "./theme-context-value";

export function useTheme(): ThemeContextValue {
  return useContext(ThemeContext);
}
