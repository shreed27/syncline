import { createContext, useContext } from "react";

export type Route = "overview" | "flags" | "prs" | "repos" | "settings" | "billing";

type ConsoleState = {
  /** Prefix for element ids. */
  uid: string;
  /** The flag shown in the side panel. */
  selected: string | null;
  openFlag: (id: string) => void;
  navigate: (route: Route) => void;
  /** Start a check now; "audit" compares every docs page with the code as it is today. */
  runCheck: (mode?: "audit") => void;
};

export const ConsoleContext = createContext<ConsoleState | null>(null);

export function useConsole() {
  const ctx = useContext(ConsoleContext);
  if (!ctx) throw new Error("useConsole outside <Console>");
  return ctx;
}
