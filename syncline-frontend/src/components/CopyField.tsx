import { useState } from "react";

// A read-only value with a Copy button. Used for the MCP address and the badge markdown.
export default function CopyField({ value, label }: { value: string; label: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setState("copied");
    } catch {
      setState("failed");
    }
    setTimeout(() => setState("idle"), 1800);
  }

  return (
    <div className="copy-field">
      <code aria-label={label}>{value}</code>
      <button className="btn btn-quiet" type="button" onClick={copy}>
        {state === "copied" ? "Copied" : state === "failed" ? "Select and copy" : "Copy"}
      </button>
    </div>
  );
}
