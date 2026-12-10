import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { MotionConfig } from "motion/react";
import { StoreProvider } from "./lib/store";
import App from "./App";
import { captureIntent } from "./lib/intent";
import "./styles.css";

captureIntent();

// Preview builds of the live site show sample data and can't link a GitHub install.
// Until the API is hosted, hand GitHub's return to the local app, which can.
const ret = new URLSearchParams(location.search);
if (import.meta.env.VITE_PREVIEW === "1" && location.hostname !== "localhost" && ret.has("installation_id") && ret.has("code")) {
  location.replace(`http://localhost:5173/app/${location.search}${location.hash}`);
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <MotionConfig reducedMotion="user">
      <StoreProvider>
        <App />
      </StoreProvider>
    </MotionConfig>
  </StrictMode>,
);
