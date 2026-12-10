import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

// One site: the landing page at / and the dashboard at /app/.
// Each page loads only its own code, so the landing page never downloads Firebase or the dashboard.
const here = (p: string) => fileURLToPath(new URL(p, import.meta.url));

export default defineConfig({
  plugins: [
    react(),
    {
      // Match Firebase Hosting in dev: /app → /app/, and /privacy/ and /terms/ serve their static pages.
      name: "hosting-paths",
      configureServer(server) {
        server.middlewares.use((req, res, next) => {
          if (req.url === "/app" || req.url?.startsWith("/app?")) {
            res.statusCode = 301;
            res.setHeader("Location", req.url.replace("/app", "/app/"));
            return res.end();
          }
          const page = req.url?.match(/^\/(privacy|terms)\/?(\?.*)?$/);
          if (page) req.url = `/${page[1]}/index.html`;
          next();
        });
      },
    },
  ],
  resolve: { alias: { "@shared": here("./shared") } },
  server: { port: 5173, strictPort: true },
  build: { chunkSizeWarningLimit: 600, rollupOptions: { input: { main: here("./index.html"), app: here("./app/index.html") } } },
});
