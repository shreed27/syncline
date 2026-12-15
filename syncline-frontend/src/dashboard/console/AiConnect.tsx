import { useId, useState, type FormEvent } from "react";
import { AI_PROVIDERS, providerOf, SCORE_CASES, scoreOf } from "@shared/ai";
import { useAction } from "../lib/store";

function Score({ model }: { model: string }) {
  const s = scoreOf(model);
  return (
    <p className="setting-detail" role="status">
      {s
        ? `On our test of ${SCORE_CASES} code changes, this model found ${s.caught} of ${s.breakages} docs mistakes and raised ${s.wrongFlags || "no"} wrong ${s.wrongFlags === 1 ? "flag" : "flags"} (${s.at}).`
        : "We haven't tested this model's accuracy yet. It will still work."}
    </p>
  );
}

/** Connect any AI provider, key and model. The key goes to the server once and never comes back. */
export function AiConnect({ onDone, onCancel }: { onDone: (hint: string) => void; onCancel?: () => void }) {
  const { run, busy, error } = useAction();
  const id = useId();
  const [provider, setProvider] = useState("anthropic");
  const [key, setKey] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [format, setFormat] = useState("openai");
  const [model, setModel] = useState("");
  const [models, setModels] = useState<string[] | null>(null);
  const p = AI_PROVIDERS.find((x) => x.id === provider)!;
  const custom = provider === "custom";
  const ready = Boolean(key.trim()) && (!custom || Boolean(baseUrl.trim()));
  const conn = { provider, key: key.trim(), ...(custom ? { baseUrl: baseUrl.trim(), format } : {}) };
  const reset = () => { setModels(null); setModel(""); };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready) return;
    if (!models) {
      const r = await run<{ models: string[] }>("aiModels", { ai: conn }, "models");
      if (r) setModels(r.models);
      return;
    }
    if (!model.trim()) return;
    if ((await run("saveSettings", { ai: { ...conn, model: model.trim() } }, "connect")) === undefined) return;
    onDone(`…${key.trim().slice(-4)}`);
    setKey("");
  };

  return (
    <form className="ai-connect" onSubmit={submit}>
      <div className="ai-field">
        <label htmlFor={`${id}-p`}>Provider</label>
        <select id={`${id}-p`} className="select" value={provider} disabled={Boolean(busy)} onChange={(e) => { setProvider(e.target.value); reset(); }}>
          {AI_PROVIDERS.map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}
        </select>
      </div>
      {custom && (
        <>
          <div className="ai-field">
            <label htmlFor={`${id}-u`}>API URL</label>
            <input id={`${id}-u`} className="input" type="url" value={baseUrl} disabled={Boolean(busy)} onChange={(e) => { setBaseUrl(e.target.value); reset(); }} placeholder="https://api.example.com/v1" />
          </div>
          <div className="ai-field">
            <label htmlFor={`${id}-f`}>API format</label>
            <select id={`${id}-f`} className="select" value={format} disabled={Boolean(busy)} onChange={(e) => { setFormat(e.target.value); reset(); }}>
              <option value="openai">OpenAI-compatible (most services)</option>
              <option value="anthropic">Anthropic-compatible</option>
            </select>
          </div>
        </>
      )}
      <div className="ai-field">
        <label htmlFor={`${id}-k`}>API key</label>
        <input id={`${id}-k`} className="input" type="password" autoComplete="off" spellCheck={false} value={key} disabled={Boolean(busy)}
          onChange={(e) => { const k = e.target.value; setKey(k); const found = custom ? undefined : providerOf(k); if (found) setProvider(found); reset(); }} placeholder="Paste your key" />
        {p.keyUrl && <p className="setting-detail">Get one from <a className="text-link" href={p.keyUrl} target="_blank" rel="noreferrer">{p.label}</a>.</p>}
      </div>
      {models && (
        <div className="ai-field">
          <label htmlFor={`${id}-m`}>Model</label>
          <input id={`${id}-m`} className="input" list={`${id}-l`} autoComplete="off" spellCheck={false} value={model} disabled={Boolean(busy)} autoFocus onChange={(e) => setModel(e.target.value)} placeholder={models.length ? "Pick or type a model" : "Type the model name"} />
          <datalist id={`${id}-l`}>{models.map((m) => <option key={m} value={m} />)}</datalist>
          <p className="setting-detail">{models.length ? `Your key can use ${models.length} ${models.length === 1 ? "model" : "models"}. ` : "This service doesn't list its models. "}More capable models find more and make fewer mistakes.</p>
          {model.trim() && <Score model={model} />}
        </div>
      )}
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="ai-actions">
        <button type="submit" className="btn btn-run press" disabled={Boolean(busy) || !ready || Boolean(models && !model.trim())}>
          {busy === "models" ? "Loading models…" : busy === "connect" ? "Testing the model…" : models ? "Connect" : "Continue"}
        </button>
        {onCancel && <button type="button" className="btn press" disabled={Boolean(busy)} onClick={onCancel}>Cancel</button>}
      </div>
    </form>
  );
}
