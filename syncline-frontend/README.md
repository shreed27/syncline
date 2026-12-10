# Syncline frontend

One site (React + Vite): the landing page at `/` and the dashboard at `/app/`.

```
index.html        landing page  → src/main.tsx
app/index.html    dashboard     → src/dashboard/main.tsx
src/              landing page sections and components
src/dashboard/    Google sign-in, onboarding, overview, repos, flags, settings, billing
shared/           plans.json and types used by the site and the Python API
```

- `npm run dev` starts the site on http://localhost:5173 and the API on http://localhost:8000.
- `npm run build` builds to `dist/`.
- `npm run deploy` builds and publishes https://syncline.web.app.

The dashboard runs in demo mode until `.env.local` has the Firebase settings (see `.env.example`).
The Python API is in `../syncline-backend`.
