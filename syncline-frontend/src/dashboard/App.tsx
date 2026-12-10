import { useEffect, useRef, useState } from "react";
import { useStore, useRoute, go } from "./lib/store";
import { Console } from "./console/Console";
import type { Route } from "./console/context";
import { Brand, Err } from "./components/ui";
import { Login } from "./pages/Login";
import { Setup } from "./console/Setup";
import { Waitlist } from "./pages/Waitlist";

function Splash() {
  return <div className="splash"><Brand size={36} /><span className="spinner" aria-label="Loading" /></div>;
}

/** GitHub sends people back here after installing the app: ?installation_id=…&code=…&state=… */
function useGithubReturn() {
  const { api, workspaceId } = useStore();
  const [error, setError] = useState<string | null>(null);
  const done = useRef(false);
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const installationId = q.get("installation_id");
    const code = q.get("code");
    if (!api || !workspaceId || !installationId || done.current) return;
    done.current = true;
    window.history.replaceState(null, "", window.location.pathname + window.location.hash);
    if (!code) return setError("GitHub didn't confirm your account. Try connecting again.");
    api.call("linkGithub", { workspaceId, installationId: Number(installationId), code }).then(() => go("start")).catch((e) => setError(e.message));
  }, [api, workspaceId]);
  return error;
}

export default function App() {
  const { user, w, serverDown } = useStore();
  const route = useRoute();
  const ghError = useGithubReturn();
  // Setup screens are one-time: a reload or a reopened tab on #/start or #/edit-repos goes to the dashboard.
  const firstRoute = useRef<string | null>(route);
  useEffect(() => {
    if (!w || firstRoute.current === null) return;
    const done = (w.planStatus === "active" || w.plan === "enterprise") && w.githubInstallationId && w.docsSites.length > 0;
    if (done && (firstRoute.current === "start" || firstRoute.current === "edit-repos")) window.history.replaceState(null, "", window.location.pathname + window.location.search + "#/overview"), window.dispatchEvent(new HashChangeEvent("hashchange"));
    firstRoute.current = null;
  }, [w]);

  if (user === undefined) return <Splash />;
  if (!user) return <Login />;
  if (serverDown) return <Waitlist />;
  if (!w) return <Splash />;

  const paid = w.planStatus === "active" || w.plan === "enterprise";
  const ready = paid && w.githubInstallationId && w.docsSites.length > 0;
  if (!ready || route === "start" || route === "edit-repos") return <>{ghError && <div className="toast"><Err text={ghError} /></div>}<Setup route={route} /></>;

  const routes: Route[] = ["overview", "flags", "prs", "repos", "settings", "billing"];
  return <Console route={routes.includes(route as Route) ? (route as Route) : "overview"} />;
}
