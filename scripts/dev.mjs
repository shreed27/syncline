// Starts everything for local work: the site (landing page at /, dashboard at /app/) and the API.
//   web  http://localhost:5173
//   api  http://localhost:8000
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const fe = `${root}syncline-frontend`;
const be = `${root}syncline-backend`;

const procs = [
  { name: "web", color: 36, cwd: fe, cmd: "npx", args: ["vite"] },
];
if (existsSync(`${be}/.venv/bin/uvicorn`)) {
  procs.push({ name: "api", color: 33, cwd: be, cmd: ".venv/bin/uvicorn", args: ["app.main:app", "--reload", "--port", "8000"] });
} else {
  console.log("\x1b[33m[api]\x1b[0m skipped: no syncline-backend/.venv. Run: cd syncline-backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt");
}

for (const dir of [fe]) {
  if (!existsSync(`${dir}/node_modules`)) {
    console.log(`Installing packages in ${dir.slice(root.length)}…`);
    await new Promise((ok, bad) => spawn("npm", ["install"], { cwd: dir, stdio: "inherit" }).on("exit", (c) => (c ? bad(new Error("npm install failed")) : ok())));
  }
}

const children = procs.map(({ name, color, cwd, cmd, args }) => {
  const tag = `\x1b[${color}m[${name.padEnd(3)}]\x1b[0m `;
  const child = spawn(cmd, args, { cwd, env: { ...process.env, FORCE_COLOR: "1" } });
  const pipe = (stream, out) => {
    let buf = "";
    stream.on("data", (d) => {
      buf += d;
      const lines = buf.split("\n");
      buf = lines.pop();
      for (const l of lines) out.write(tag + l + "\n");
    });
  };
  pipe(child.stdout, process.stdout);
  pipe(child.stderr, process.stderr);
  child.on("exit", (code) => console.log(`${tag}stopped (${code ?? "signal"})`));
  return child;
});

const stop = () => { children.forEach((c) => c.kill("SIGTERM")); process.exit(0); };
process.on("SIGINT", stop);
process.on("SIGTERM", stop);
