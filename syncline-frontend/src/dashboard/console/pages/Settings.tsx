import { useEffect, useId, useState, type CSSProperties, type ReactNode } from "react";
import { FEATURE_LABEL, PLANS, planFor, type Feature } from "@shared/plans";
import { useAction, useStore, go } from "../../lib/store";
import { CheckIcon, LockIcon, LogOutIcon } from "../icons";
import { Avatar, Switch } from "../ui";

type Status = { slack: boolean; linear: boolean; jira: boolean; askKey: boolean; slackSigning?: boolean; aiKey?: string | null };

const ZONES = ["Asia/Kolkata", "Asia/Singapore", "Europe/London", "Europe/Berlin", "America/New_York", "America/Chicago", "America/Los_Angeles", "Australia/Sydney", "UTC"];

function useSave() {
  const a = useAction();
  const [savedKey, setSavedKey] = useState<string | null>(null);
  const save = async (key: string, data: Record<string, unknown>) => {
    const r = await a.run("saveSettings", data, key);
    if (r !== undefined) {
      setSavedKey(key);
      setTimeout(() => setSavedKey((k) => (k === key ? null : k)), 2000);
    }
    return r;
  };
  return { ...a, save, savedKey };
}

function Saved({ show }: { show: boolean }) {
  return show ? <span className="saved swap-in"><CheckIcon size={13} strokeWidth={2.4} /> Saved</span> : null;
}

function Err({ text }: { text: string | null }) {
  return text ? <p className="form-error" role="alert">{text}</p> : null;
}

/** Card for a settings group. With `feature`, the body is replaced by an upgrade row when the plan lacks it. */
function Section({ title, desc, feature, index, children }: { title: string; desc?: string; feature?: Feature; index: number; children: ReactNode }) {
  const { has } = useStore();
  const id = useId();
  const locked = feature && !has(feature);
  return (
    <section className="card settings-card enter" style={{ "--i": 2 + index * 0.35 } as CSSProperties} aria-labelledby={id}>
      <h2 id={id} className="card-title">{title}</h2>
      {desc && <p className="card-desc">{desc}</p>}
      {locked ? <Upgrade feature={feature} /> : children}
    </section>
  );
}

function Upgrade({ feature }: { feature: Feature }) {
  const need = PLANS[planFor(feature)];
  return (
    <div className="upgrade-row">
      <span className="upgrade-ic"><LockIcon size={15} /></span>
      <div>
        <p className="setting-title">{FEATURE_LABEL[feature]}</p>
        <p className="setting-detail">Included in {need.name} and above.</p>
      </div>
      <button type="button" className="btn press" onClick={() => go("billing")}>See plans</button>
    </div>
  );
}

function Row({ title, detail, children }: { title: string; detail?: ReactNode; children: ReactNode }) {
  return (
    <li className="setting-row">
      <div>
        <p className="setting-title">{title}</p>
        {detail && <p className="setting-detail">{detail}</p>}
      </div>
      <div className="setting-ctl">{children}</div>
    </li>
  );
}

export function SettingsPage() {
  const { w, api } = useStore();
  const { run } = useAction();
  const [status, setStatus] = useState<Status | null>(null);
  useEffect(() => {
    run<Status>("integrationStatus").then((s) => s && setStatus(s));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [w?.plan]);
  if (!w) return null;

  return (
    <div className="page-content settings">
      <header className="page-head enter" style={{ "--i": 1 } as CSSProperties}>
        <div className="page-head-text">
          <h1 className="page-title">Settings</h1>
          <p className="page-sub">When Syncline checks, who hears about it, and the tools it connects to.</p>
        </div>
      </header>
      <div className="settings-form">
        <Account />
        <Workspace />
        <AiKey status={status} onChange={(aiKey) => setStatus((st) => (st ? { ...st, aiKey } : st))} />
        <PullRequests />
        <Digests status={status} />
        <AskAnywhere hasKey={Boolean(status?.askKey)} signing={Boolean(status?.slackSigning)} demo={Boolean(api?.demo)} />
        <Tickets status={status} />
        <MonthlyReport />
        <Rules />
        <Ignore />
        <Members />
      </div>
    </div>
  );
}

function Account() {
  const { user, api } = useStore();
  return (
    <Section title="Account" index={0}>
      <div className="profile-row">
        <Avatar src={user?.photoURL} name={user?.name} size={40} />
        <div>
          <p className="profile-name">{user?.name || "Signed in"}</p>
          <p className="profile-role">{user?.email} · Google</p>
        </div>
        <button type="button" className="btn press profile-out" onClick={() => api?.signOut()}>
          <LogOutIcon size={14} /> Sign out
        </button>
      </div>
    </Section>
  );
}

function Workspace() {
  const { w } = useStore();
  const { save, busy, error, savedKey } = useSave();
  const [name, setName] = useState(w!.name);
  return (
    <Section title="Workspace" index={1}>
      <ul className="setting-list">
        <Row title="Name">
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} onBlur={() => name !== w!.name && save("name", { name })} aria-label="Workspace name" />
          <Saved show={savedKey === "name"} />
        </Row>
        <Row title="Daily check" detail="Syncline checks every watched repo once a day at this time.">
          <select className="select" value={w!.settings.checkHour} disabled={Boolean(busy)} onChange={(e) => save("hour", { checkHour: Number(e.target.value) })} aria-label="Check hour">
            {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{new Date(2000, 0, 1, h).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</option>)}
          </select>
          <select className="select" value={w!.settings.timeZone} disabled={Boolean(busy)} onChange={(e) => save("hour", { timeZone: e.target.value })} aria-label="Time zone">
            {[...new Set([w!.settings.timeZone, ...ZONES])].map((z) => <option key={z} value={z}>{z.replace("_", " ")}</option>)}
          </select>
          <Saved show={savedKey === "hour"} />
        </Row>
      </ul>
      <Err text={error} />
    </Section>
  );
}

function AiKey({ status, onChange }: { status: Status | null; onChange: (aiKey: string | null) => void }) {
  const { w } = useStore();
  const { save, error, busy, savedKey } = useSave();
  const [key, setKey] = useState("");
  const [cap, setCap] = useState(w?.settings.aiMonthlyCapUsd ? String(w.settings.aiMonthlyCapUsd) : "");
  const connected = status?.aiKey;
  const month = new Date().toISOString().slice(0, 7);
  const used = w?.aiUsage?.[month];
  const capNow = w?.settings.aiMonthlyCapUsd;
  return (
    <Section title="AI" desc="Syncline runs on your own Anthropic API key: Claude reads your changes and writes the fixes, billed to your Anthropic account with your own limits." index={1.5}>
      <ul className="setting-list">
        <Row title="Your Anthropic API key" detail={connected
          ? <>Checks, fixes and answers run on your key ending <code>{connected}</code>.</>
          : <>Checks can't run until you add one. Create a key at <a className="text-link" href="https://platform.claude.com/settings/keys" target="_blank" rel="noreferrer">platform.claude.com → API keys</a>. It's checked with Anthropic, kept on the server only, and never sent back to your browser.</>}>
          {connected ? (
            <>
              <span className="ok-chip"><CheckIcon size={12} strokeWidth={2.6} /> Connected</span>
              <button type="button" className="btn press" disabled={Boolean(busy)} onClick={async () => { if ((await save("ai", { anthropicKey: null })) !== undefined) onChange(null); }}>Remove</button>
            </>
          ) : (
            <form className="setting-ctl" onSubmit={async (e) => {
              e.preventDefault();
              if (!key.trim()) return;
              if ((await save("ai", { anthropicKey: key.trim() })) !== undefined) { onChange(`…${key.trim().slice(-4)}`); setKey(""); }
            }}>
              <input className="input input-wide" type="password" autoComplete="off" spellCheck={false} value={key} onChange={(e) => setKey(e.target.value)} placeholder="sk-ant-…" aria-label="Anthropic API key" />
              <button type="submit" className="btn press" disabled={Boolean(busy) || !key.trim()}>{busy === "ai" ? "Checking…" : "Connect"}</button>
            </form>
          )}
        </Row>
        <Row title="This month" detail={used
          ? <>About <b>${used.costUsd.toFixed(2)}</b> across {used.calls} AI {used.calls === 1 ? "call" : "calls"} ({Math.round((used.inputTokens + used.outputTokens) / 1000).toLocaleString()}k tokens). An estimate at list prices; your Anthropic Console has the real bill.</>
          : "No AI use yet this month."}>
          {capNow ? <div className="usage-bar" aria-label={`${Math.round(((used?.costUsd ?? 0) / capNow) * 100)}% of the cap`}><span style={{ width: `${Math.min(100, ((used?.costUsd ?? 0) / capNow) * 100)}%` } as CSSProperties} /></div> : null}
        </Row>
        <Row title="Monthly cap" detail="Checks pause once this month's estimated spend reaches it, so one busy month can't run up your bill. Empty means no cap.">
          <form className="setting-ctl" onSubmit={(e) => { e.preventDefault(); save("cap", { aiMonthlyCapUsd: cap.trim() ? Number(cap) : null }); }}>
            <span className="cap-input"><span aria-hidden="true">$</span><input className="input" inputMode="decimal" value={cap} onChange={(e) => setCap(e.target.value.replace(/[^\d.]/g, ""))} placeholder="No cap" aria-label="Monthly AI cap in US dollars" /></span>
            <button type="submit" className="btn press" disabled={Boolean(busy)}>Save</button>
            <Saved show={savedKey === "cap"} />
          </form>
        </Row>
      </ul>
      <Saved show={savedKey === "ai"} />
      <Err text={error} />
    </Section>
  );
}

function PullRequests() {
  const { w, has } = useStore();
  const { save, error, savedKey } = useSave();
  const id = useId();
  return (
    <Section title="Pull requests" desc="How fixes reach your docs repo, and warnings on code PRs before they merge." index={1.7}>
      <ul className="setting-list">
        <Row title="Open fix PRs automatically" detail="After each check, Syncline opens one PR with every new fix. You still review and merge it.">
          <span id={`${id}-auto`} className="sr-only">Open fix PRs automatically</span>
          {has("fixPrs") ? <Switch checked={Boolean(w!.settings.autoPr)} onChange={(v) => save("autoPr", { autoPr: v })} labelledBy={`${id}-auto`} /> : null}
          <Saved show={savedKey === "autoPr"} />
        </Row>
        <Row title="Warn on code pull requests" detail={has("prComments")
          ? "Syncline comments on open PRs in your watched repos when they would make a docs page wrong, before they merge. Needs Syncline's GitHub webhook (on once Syncline is hosted); you can also check a PR from Repositories."
          : "On Team and Business: a comment on each open PR that would make docs wrong, before it merges."}>
          <span id={`${id}-prc`} className="sr-only">Warn on code pull requests</span>
          {has("prComments") ? <Switch checked={w!.settings.prComments !== false} onChange={(v) => save("prc", { prComments: v })} labelledBy={`${id}-prc`} /> : <LockChip feature="prComments" />}
          <Saved show={savedKey === "prc"} />
        </Row>
      </ul>
      <Err text={error} />
    </Section>
  );
}

function LockChip({ feature }: { feature: Feature }) {
  return <button type="button" className="btn lock-btn press" onClick={() => go("billing")}><LockIcon size={13} /> {PLANS[planFor(feature)].name}</button>;
}

function Digests({ status }: { status: Status | null }) {
  const { w, has } = useStore();
  const { save, error, savedKey } = useSave();
  const [emails, setEmails] = useState(w!.settings.digestEmails.join(", "));
  const [hook, setHook] = useState("");
  return (
    <Section title="Digests" desc="A short list of what broke, sent after each check that finds something." index={2}>
      <ul className="setting-list">
        <Row title="Email digest" detail="Comma-separated addresses.">
          {has("emailDigest") ? (
            <>
              <input className="input input-wide" value={emails} onChange={(e) => setEmails(e.target.value)} placeholder="docs@company.com" aria-label="Digest emails" />
              <button type="button" className="btn press" onClick={() => save("emails", { digestEmails: emails.split(/[,\s]+/).filter(Boolean) })}>Save</button>
              <Saved show={savedKey === "emails"} />
            </>
          ) : <LockChip feature="emailDigest" />}
        </Row>
        <Row title="Slack digest" detail={<>Create an <a className="text-link" href="https://api.slack.com/messaging/webhooks" target="_blank" rel="noreferrer">incoming webhook</a> for a channel and paste its URL. Owners get @-mentioned.</>}>
          {!has("slackDigest") ? <LockChip feature="slackDigest" /> : status?.slack ? (
            <>
              <span className="ok-chip"><CheckIcon size={12} strokeWidth={2.6} /> Connected</span>
              <button type="button" className="btn press" onClick={() => save("slack", { slackWebhookUrl: null })}>Disconnect</button>
            </>
          ) : (
            <>
              <input className="input input-wide" value={hook} onChange={(e) => setHook(e.target.value)} placeholder="https://hooks.slack.com/services/…" aria-label="Slack webhook URL" />
              <button type="button" className="btn press" onClick={async () => { if ((await save("slack", { slackWebhookUrl: hook })) !== undefined) setHook(""); }}>Connect</button>
            </>
          )}
          <Saved show={savedKey === "slack"} />
        </Row>
      </ul>
      <Err text={error} />
    </Section>
  );
}

function AskAnywhere({ hasKey, signing, demo }: { hasKey: boolean; signing: boolean; demo: boolean }) {
  const { run, busy, error } = useAction();
  const s = useSave();
  const [secret, setSecret] = useState("");
  const [hasSecret, setHasSecret] = useState(signing);
  useEffect(() => setHasSecret(signing), [signing]);
  const [key, setKey] = useState<string | null>(null);
  const base = demo ? "https://api.syncline.dev/ask" : `${(import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/+$/, "")}/ask`;
  return (
    <Section title="Ask from anywhere" desc="Ask Syncline what's broken from Slack, Claude, ChatGPT or Cursor." feature="ask" index={3}>
      <ul className="setting-list">
        <Row title="Workspace key" detail="Used by every chat tool. Shown once; making a new one turns off the old one.">
          <button type="button" className="btn press" disabled={Boolean(busy)} onClick={async () => { const r = await run<{ key: string }>("createAskKey"); if (r) setKey(r.key); }}>
            {hasKey || key ? "Make a new key" : "Create key"}
          </button>
        </Row>
      </ul>
      {key && <p className="keybox"><code>{key}</code><span>Copy it now. It won't be shown again.</span></p>}
      <div className="howto">
        <div>
          <p className="setting-title">Claude, ChatGPT, Cursor</p>
          <p className="setting-detail">Add a custom MCP server (connector) with this URL and the header <code className="code-chip">Authorization: Bearer &lt;key&gt;</code>.</p>
          <code className="code-block">{base}</code>
        </div>
        <div>
          <p className="setting-title">Slack</p>
          <p className="setting-detail">Create a slash command such as <code className="code-chip">/syncline</code> with this request URL, then paste the app's signing secret so Syncline only answers requests Slack signed.</p>
          <code className="code-block">{base}?key=&lt;key&gt;</code>
          {hasSecret ? (
            <p className="setting-detail">Signing secret saved. <button type="button" className="text-link" onClick={async () => { if ((await s.save("signing", { slackSigningSecret: null })) !== undefined) setHasSecret(false); }}>Remove</button></p>
          ) : (
            <div className="inline-form">
              <input className="input" type="password" placeholder="Signing secret" value={secret} onChange={(e) => setSecret(e.target.value)} aria-label="Slack signing secret" />
              <button type="button" className="btn press" disabled={!secret} onClick={async () => { if ((await s.save("signing", { slackSigningSecret: secret })) !== undefined) { setSecret(""); setHasSecret(true); } }}>Save</button>
            </div>
          )}
          <Saved show={s.savedKey === "signing"} />
          <Err text={s.error} />
        </div>
      </div>
      <Err text={error} />
    </Section>
  );
}

function Tickets({ status }: { status: Status | null }) {
  const { w } = useStore();
  const { save, error, savedKey } = useSave();
  const id = useId();
  const [linear, setLinear] = useState({ apiKey: "", teamId: "" });
  const [jira, setJira] = useState({ site: "", email: "", apiToken: "", projectKey: "" });
  const provider = w!.settings.ticketsProvider;
  return (
    <Section title="Jira and Linear" desc="Turn flags into tickets, by hand or automatically for high and medium ones." feature="tickets" index={4}>
      <ul className="setting-list">
        <Row title="Linear" detail="API key from Linear settings, and the team ID to file issues in.">
          {status?.linear ? (
            <>
              <span className="ok-chip"><CheckIcon size={12} strokeWidth={2.6} /> Connected</span>
              <button type="button" className="btn press" onClick={() => save("linear", { linear: null, ...(provider === "linear" ? { ticketsProvider: null } : {}) })}>Disconnect</button>
            </>
          ) : (
            <span className="stack">
              <input className="input" placeholder="lin_api_…" value={linear.apiKey} onChange={(e) => setLinear({ ...linear, apiKey: e.target.value })} aria-label="Linear API key" />
              <input className="input" placeholder="Team ID" value={linear.teamId} onChange={(e) => setLinear({ ...linear, teamId: e.target.value })} aria-label="Linear team ID" />
              <button type="button" className="btn press" disabled={!linear.apiKey || !linear.teamId} onClick={() => save("linear", { linear, ticketsProvider: "linear" })}>Connect</button>
            </span>
          )}
          <Saved show={savedKey === "linear"} />
        </Row>
        <Row title="Jira" detail="Your Atlassian site, account email, an API token and the project key.">
          {status?.jira ? (
            <>
              <span className="ok-chip"><CheckIcon size={12} strokeWidth={2.6} /> Connected</span>
              <button type="button" className="btn press" onClick={() => save("jira", { jira: null, ...(provider === "jira" ? { ticketsProvider: null } : {}) })}>Disconnect</button>
            </>
          ) : (
            <span className="stack">
              <input className="input" placeholder="company.atlassian.net" value={jira.site} onChange={(e) => setJira({ ...jira, site: e.target.value })} aria-label="Jira site" />
              <input className="input" placeholder="you@company.com" value={jira.email} onChange={(e) => setJira({ ...jira, email: e.target.value })} aria-label="Jira email" />
              <input className="input" placeholder="API token" type="password" value={jira.apiToken} onChange={(e) => setJira({ ...jira, apiToken: e.target.value })} aria-label="Jira API token" />
              <input className="input" placeholder="Project key, e.g. DOC" value={jira.projectKey} onChange={(e) => setJira({ ...jira, projectKey: e.target.value })} aria-label="Jira project key" />
              <button type="button" className="btn press" disabled={!jira.site || !jira.email || !jira.apiToken || !jira.projectKey} onClick={() => save("jira", { jira, ticketsProvider: "jira" })}>Connect</button>
            </span>
          )}
          <Saved show={savedKey === "jira"} />
        </Row>
        {(status?.linear || status?.jira) && (
          <Row title="Create tickets automatically" detail="For every new high or medium flag.">
            <span id={`${id}-auto`} className="sr-only">Create tickets automatically</span>
            <Switch checked={w!.settings.ticketsAuto} onChange={(v) => save("auto", { ticketsAuto: v })} labelledBy={`${id}-auto`} />
            <Saved show={savedKey === "auto"} />
          </Row>
        )}
      </ul>
      <Err text={error} />
    </Section>
  );
}

function MonthlyReport() {
  const { run, busy, error } = useAction();
  const [sent, setSent] = useState<string | null>(null);
  const send = async () => {
    setSent(null);
    const r = await run<{ email: boolean; slack: boolean }>("sendMonthlyReport");
    if (r) setSent([r.email && "email", r.slack && "Slack"].filter(Boolean).join(" and "));
  };
  return (
    <Section title="Monthly health report" desc="On the 1st of each month: the health score and how it moved, what went out of date, what got fixed, and what's waiting longest." feature="monthlyReports" index={5}>
      <ul className="setting-list">
        <Row title="Send one now" detail="This month so far, to see what it looks like.">
          <button type="button" className="btn press" disabled={Boolean(busy)} onClick={send}>{busy ? "Sending…" : "Send report"}</button>
          {sent && <span className="saved swap-in"><CheckIcon size={13} strokeWidth={2.4} /> Sent by {sent}</span>}
        </Row>
      </ul>
      <Err text={error} />
    </Section>
  );
}

function Rules() {
  const { w, has } = useStore();
  const { save, error, savedKey } = useSave();
  const [rules, setRules] = useState(w!.settings.styleRules ?? "");
  const [spec, setSpec] = useState(w!.settings.apiSpec ?? "");
  return (
    <Section title="Style rules and API spec" desc="Make fixes sound like your docs, and check pages against your OpenAPI file." index={6}>
      <ul className="setting-list">
        <Row title="Style rules" detail="Plain words, one rule per line. Every suggested fix follows them.">
          {has("styleRules") ? (
            <span className="stack stack-wide">
              <textarea className="input textarea" rows={4} value={rules} onChange={(e) => setRules(e.target.value)} placeholder={"Use sentence case for headings\nSay \"select\", not \"click\"\nAmounts are in paise"} aria-label="Style rules" />
              <span className="row-end">
                <Saved show={savedKey === "rules"} />
                <button type="button" className="btn press" onClick={() => save("rules", { styleRules: rules })}>Save</button>
              </span>
            </span>
          ) : <LockChip feature="styleRules" />}
        </Row>
        <Row title="API spec" detail="Repo and path of your OpenAPI file, like acme/api:openapi.yaml.">
          {has("apiSpecChecks") ? (
            <>
              <input className="input input-wide" value={spec} onChange={(e) => setSpec(e.target.value)} placeholder="owner/repo:openapi.yaml" aria-label="API spec location" />
              <button type="button" className="btn press" onClick={() => save("spec", { apiSpec: spec })}>Save</button>
              <Saved show={savedKey === "spec"} />
            </>
          ) : <LockChip feature="apiSpecChecks" />}
        </Row>
      </ul>
      <Err text={error} />
    </Section>
  );
}

function Ignore() {
  const { w } = useStore();
  const { save, error, savedKey } = useSave();
  const [text, setText] = useState((w!.settings.ignorePaths ?? []).join("\n"));
  const lines = text.split("\n").map((l) => l.trim()).filter(Boolean);
  const saved = (w!.settings.ignorePaths ?? []).join("\n");
  return (
    <Section title="Ignore" desc="Docs pages and code Syncline never checks: internal pages, generated code, vendored folders." index={6.3}>
      <ul className="setting-list">
        <Row title="Paths to skip" detail={<>One per line. <code className="code-chip">docs/internal/**</code> skips a folder, <code className="code-chip">*.generated.ts</code> skips matching files anywhere. Applies to checks, audits, PR warnings and coverage.</>}>
          <span className="stack stack-wide">
            <textarea className="input textarea" rows={4} value={text} onChange={(e) => setText(e.target.value)} placeholder={"docs/internal/**\ndocs/legacy/**\n*.generated.ts"} aria-label="Paths to skip" spellCheck={false} />
            <span className="row-end">
              <span className="muted">{lines.length ? `${lines.length} ${lines.length === 1 ? "rule" : "rules"}` : "Nothing skipped"}</span>
              <Saved show={savedKey === "ignore"} />
              <button type="button" className="btn press" disabled={[...new Set(lines)].join("\n") === saved} onClick={async () => { const clean = [...new Set(lines)]; if ((await save("ignore", { ignorePaths: clean })) !== undefined) setText(clean.join("\n")); }}>Save</button>
            </span>
          </span>
        </Row>
      </ul>
      <Err text={error} />
    </Section>
  );
}

function Members() {
  const { w } = useStore();
  const { run, busy, error } = useAction();
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const n = Object.keys(w!.members).length;
  return (
    <Section title="Members" desc={`${n} ${n === 1 ? "person" : "people"}. Every plan includes your whole team, no per-seat fees.`} index={7}>
      <ul className="setting-list">
        <Row title="Invite by email" detail="They join the next time they sign in with Google using this address.">
          <input className="input input-wide" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="teammate@company.com" aria-label="Invite email" />
          <button type="button" className="btn press" disabled={!email || Boolean(busy)} onClick={async () => { if ((await run("inviteMember", { email })) !== undefined) { setSent(email); setEmail(""); } }}>Invite</button>
        </Row>
      </ul>
      {sent && <p className="notice">Invited {sent}.</p>}
      <Err text={error} />
    </Section>
  );
}
