import type { Flag, Product, Repo, Run, Workspace } from "@shared/types";

export interface AppUser {
  uid: string;
  name: string;
  email: string;
  photoURL?: string;
}

export type WithId<T> = T & { id: string };
export type Unsub = () => void;

/** Everything the app needs from the backend. Firebase in production, an in-memory demo otherwise. */
export interface Api {
  demo: boolean;
  /** Real Google sign-in with sample data behind it (VITE_PREVIEW=1), while the backend isn't live. */
  preview?: boolean;
  onUser(cb: (u: AppUser | null) => void): Unsub;
  signInWithGoogle(): Promise<void>;
  /** Email and password, for demo accounts on a local dashboard. */
  signInWithEmail?(email: string, password: string): Promise<void>;
  signOut(): Promise<void>;
  bootstrap(): Promise<{ workspaceId: string }>;
  watchWorkspace(id: string, cb: (w: Workspace | null) => void): Unsub;
  watchRepos(id: string, cb: (r: WithId<Repo>[]) => void): Unsub;
  watchProducts(id: string, cb: (p: Product[]) => void): Unsub;
  watchFlags(id: string, cb: (f: WithId<Flag>[]) => void): Unsub;
  watchRuns(id: string, cb: (r: WithId<Run>[]) => void): Unsub;
  call<T = unknown>(name: string, data: Record<string, unknown>): Promise<T>;
}

let impl: Api | undefined;

export async function getApi(): Promise<Api> {
  if (impl) return impl;
  const env = import.meta.env;
  if (!env.VITE_FIREBASE_API_KEY) impl = (await import("./demo")).demoApi();
  else {
    const real = (await import("./firebase")).firebaseApi();
    impl = env.VITE_PREVIEW === "1" ? (await import("./demo")).demoApi(real) : real;
  }
  return impl;
}
