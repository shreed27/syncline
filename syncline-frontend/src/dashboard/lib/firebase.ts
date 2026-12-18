import { initializeApp } from "firebase/app";
import { getAuth, GoogleAuthProvider, onAuthStateChanged, signInWithEmailAndPassword, signInWithPopup, signOut } from "firebase/auth";
import { collection, doc, getFirestore, limit, onSnapshot, orderBy, query, where } from "firebase/firestore";
import type { Flag, Product, Repo, Run, Workspace } from "@shared/types";
import type { Api, WithId } from "./api";

export function firebaseApi(): Api {
  const env = import.meta.env;
  const app = initializeApp({
    apiKey: env.VITE_FIREBASE_API_KEY,
    authDomain: env.VITE_FIREBASE_AUTH_DOMAIN,
    projectId: env.VITE_FIREBASE_PROJECT_ID,
    appId: env.VITE_FIREBASE_APP_ID,
  });
  const auth = getAuth(app);
  const db = getFirestore(app);
  const apiUrl = (env.VITE_API_URL || "http://localhost:8000").replace(/\/+$/, "");

  /** POST to the Python API with the signed-in user's Firebase ID token. */
  const post = async <T,>(path: string, body: unknown): Promise<T> => {
    const token = await auth.currentUser?.getIdToken();
    const res = await fetch(`${apiUrl}${path}`, {
      method: "POST",
      headers: { "content-type": "application/json", ...(token ? { authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify(body ?? {}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const msg = data.error ?? (Array.isArray(data.detail) ? "Some of those details aren't valid." : data.detail) ?? `Request failed (${res.status}).`;
      throw new Error(msg);
    }
    return data as T;
  };
  const provider = new GoogleAuthProvider();
  provider.setCustomParameters({ prompt: "select_account" });

  const list = <T,>(snap: { docs: { id: string; data(): unknown }[] }) => snap.docs.map((d) => ({ id: d.id, ...(d.data() as T) })) as WithId<T>[];

  return {
    demo: false,
    onUser: (cb) =>
      onAuthStateChanged(auth, (u) => cb(u ? { uid: u.uid, name: u.displayName ?? "", email: u.email ?? "", photoURL: u.photoURL ?? undefined } : null)),
    signInWithGoogle: async () => {
      await signInWithPopup(auth, provider);
    },
    signInWithEmail: async (email, password) => {
      await signInWithEmailAndPassword(auth, email, password);
    },
    signOut: () => signOut(auth),
    bootstrap: () => post<{ workspaceId: string }>("/api/bootstrap", {}),
    watchWorkspace: (id, cb) => onSnapshot(doc(db, "workspaces", id), (s) => cb(s.exists() ? (s.data() as Workspace) : null)),
    watchRepos: (id, cb) => onSnapshot(query(collection(db, "workspaces", id, "repos"), where("enabled", "==", true)), (s) => cb(list<Repo>(s))),
    watchProducts: (id, cb) => onSnapshot(query(collection(db, "workspaces", id, "products"), where("enabled", "==", true)), (s) => cb(list<Product>(s))),
    watchFlags: (id, cb) => onSnapshot(query(collection(db, "workspaces", id, "flags"), orderBy("createdAt", "desc"), limit(300)), (s) => cb(list<Flag>(s))),
    watchRuns: (id, cb) => onSnapshot(query(collection(db, "workspaces", id, "runs"), orderBy("startedAt", "desc"), limit(20)), (s) => cb(list<Run>(s))),
    call: (name, data) => post(`/api/${name}`, data),
  };
}
