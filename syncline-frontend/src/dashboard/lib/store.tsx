import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import type { Flag, Product, Repo, Run, Workspace } from "@shared/types";
import { can, type Feature } from "@shared/plans";
import { getApi, type Api, type AppUser, type WithId } from "./api";

interface State {
  api: Api | null;
  user: AppUser | null | undefined; // undefined while loading
  workspaceId: string | null;
  w: Workspace | null;
  repos: WithId<Repo>[];
  products: Product[];
  flags: WithId<Flag>[];
  runs: WithId<Run>[];
  has: (f: Feature) => boolean;
  /** Signed in, but the API couldn't be reached. */
  serverDown: boolean;
  retry: () => void;
}

const Ctx = createContext<State | null>(null);

export function StoreProvider({ children }: { children: ReactNode }) {
  const [api, setApi] = useState<Api | null>(null);
  const [user, setUser] = useState<AppUser | null | undefined>(undefined);
  const [workspaceId, setWorkspaceId] = useState<string | null>(null);
  const [w, setW] = useState<Workspace | null>(null);
  const [repos, setRepos] = useState<WithId<Repo>[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [flags, setFlags] = useState<WithId<Flag>[]>([]);
  const [runs, setRuns] = useState<WithId<Run>[]>([]);
  const [serverDown, setServerDown] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let off: (() => void) | undefined;
    getApi().then((a) => {
      setApi(a);
      off = a.onUser(setUser);
    });
    return () => off?.();
  }, []);

  useEffect(() => {
    if (!api || !user) {
      setWorkspaceId(null);
      setW(null);
      return;
    }
    setServerDown(false);
    api.bootstrap().then((r) => setWorkspaceId(r.workspaceId)).catch(() => setServerDown(true));
  }, [api, user, attempt]);

  useEffect(() => {
    if (!api || !workspaceId) return;
    const offs = [api.watchWorkspace(workspaceId, setW), api.watchRepos(workspaceId, setRepos), api.watchProducts(workspaceId, setProducts), api.watchFlags(workspaceId, setFlags), api.watchRuns(workspaceId, setRuns)];
    return () => offs.forEach((o) => o());
  }, [api, workspaceId]);

  const has = (f: Feature) => Boolean(w && (w.planStatus === "active" || w.plan === "enterprise") && can(w.plan, f));

  return <Ctx.Provider value={{ api, user, workspaceId, w, repos, products, flags, runs, has, serverDown, retry: () => setAttempt((n) => n + 1) }}>{children}</Ctx.Provider>;
}

export function useStore() {
  const s = useContext(Ctx);
  if (!s) throw new Error("useStore outside StoreProvider");
  return s;
}

/** Calls a backend action with the current workspace and tracks busy/error state. */
export function useAction() {
  const { api, workspaceId } = useStore();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async <T,>(name: string, data: Record<string, unknown> = {}, key = name): Promise<T | undefined> => {
    if (!api || !workspaceId) return;
    setBusy(key);
    setError(null);
    try {
      return await api.call<T>(name, { workspaceId, ...data });
    } catch (e) {
      const msg = (e as { message?: string }).message ?? "Something went wrong.";
      setError(msg);
      return undefined;
    } finally {
      setBusy(null);
    }
  };
  return { run, busy, error, setError };
}

/** Hash router: #/overview, #/flags, ... */
export function useRoute() {
  const read = () => window.location.hash.replace(/^#\/?/, "").split("?")[0] || "overview";
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => setRoute(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

export const go = (route: string) => {
  window.location.hash = `/${route}`;
};
