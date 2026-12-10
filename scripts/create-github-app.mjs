// One-time: creates the Syncline GitHub App from a manifest and saves its keys locally.
// Run: node scripts/create-github-app.mjs [webhook-url]   then click "Create GitHub App" in the browser.
// Keys go to syncline-backend/.env and syncline-backend/github-app.pem (chmod 600). Nothing is printed.
import http from "node:http";
import { execFile } from "node:child_process";
import { readFileSync, writeFileSync, chmodSync } from "node:fs";
import { fileURLToPath } from "node:url";

const root = (p) => fileURLToPath(new URL(`../${p}`, import.meta.url));
const PORT = 3999;
const webhook = process.argv[2] || "";

const manifest = {
  name: "Syncline",
  url: "https://syncline.web.app",
  description: "Catches docs that went out of date when your code changed, and opens the fix as a pull request.",
  public: true,
  redirect_url: `http://localhost:${PORT}/done`,
  callback_urls: ["https://syncline.web.app/app/", "http://localhost:5173/app/"],
  setup_url: "https://syncline.web.app/app/",
  setup_on_update: true,
  request_oauth_on_install: true,
  hook_attributes: { url: webhook || "https://syncline.web.app/webhooks/github", active: Boolean(webhook) },
  default_permissions: { contents: "write", pull_requests: "write", metadata: "read" },
  default_events: ["push", "pull_request"],
};

function setEnv(file, values) {
  let text = readFileSync(file, "utf8");
  for (const [k, v] of Object.entries(values)) {
    const line = `${k}=${v}`;
    text = new RegExp(`^${k}=.*$`, "m").test(text) ? text.replace(new RegExp(`^${k}=.*$`, "m"), line) : `${text.trimEnd()}\n${line}\n`;
  }
  writeFileSync(file, text);
}

const page = `<!doctype html><meta charset="utf-8"><title>Create the Syncline GitHub App</title>
<body style="font:16px system-ui;display:grid;place-items:center;height:90vh">
<form action="https://github.com/settings/apps/new" method="post">
<input type="hidden" name="manifest" value='${JSON.stringify(manifest).replace(/'/g, "&#39;")}'>
<p>Sending you to GitHub to create the Syncline app…</p><button>Continue to GitHub</button></form>
<script>document.forms[0].submit()</script>`;

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, `http://localhost:${PORT}`);
  if (url.pathname === "/") return res.end(page);
  if (url.pathname !== "/done") return res.writeHead(404).end();
  const code = url.searchParams.get("code");
  const r = await fetch(`https://api.github.com/app-manifests/${code}/conversions`, {
    method: "POST", headers: { Accept: "application/vnd.github+json" },
  });
  if (!r.ok) { res.end(`GitHub refused the code (${r.status}). Run the script again.`); return; }
  const app = await r.json();
  const pem = root("syncline-backend/github-app.pem");
  writeFileSync(pem, app.pem); chmodSync(pem, 0o600);
  setEnv(root("syncline-backend/.env"), {
    GITHUB_APP_ID: app.id, GITHUB_APP_PRIVATE_KEY: pem,
    GITHUB_CLIENT_ID: app.client_id, GITHUB_CLIENT_SECRET: app.client_secret, GITHUB_WEBHOOK_SECRET: app.webhook_secret,
  });
  for (const f of ["syncline-frontend/.env.local", "syncline-frontend/.env.production"]) setEnv(root(f), { VITE_GITHUB_APP_SLUG: app.slug });
  res.end(`<body style="font:16px system-ui;display:grid;place-items:center;height:90vh"><p>Done: <b>github.com/apps/${app.slug}</b> is created and its keys are saved. You can close this tab.</p>`);
  console.log(`Created github.com/apps/${app.slug} (id ${app.id}); keys saved to syncline-backend/.env`);
  setTimeout(() => process.exit(0), 300);
});

server.listen(PORT, () => {
  console.log(`Opening http://localhost:${PORT} …`);
  execFile("open", [`http://localhost:${PORT}`]);
});
