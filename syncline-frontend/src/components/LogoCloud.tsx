import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import { ToolDockTile } from "./ui/techstack";
import { Mark } from "./Logo";
import github from "../assets/logos/github.svg";
import slack from "../assets/logos/slack.svg";
import claude from "../assets/logos/claude.svg";
import openai from "../assets/logos/openai.svg";
import cursor from "../assets/logos/cursor.svg";
import jira from "../assets/logos/jira.svg";
import linear from "../assets/logos/linear.svg";
import docusaurus from "../assets/logos/docusaurus.svg";
import mintlify from "../assets/logos/mintlify.svg";
import nextra from "../assets/logos/nextra.svg";
import mkdocs from "../assets/logos/mkdocs.svg";
import openapi from "../assets/logos/openapi.svg";

// Integration hub: where Syncline reads from on the left, where it reports to on the right,
// wired through a glowing core. Pulses travel in from the sources and out to the team's tools.
// Official marks from Simple Icons, Devicon and Lobe Icons.
type T = { name: string; src: string; bg: string; x: number; y: number };
const W = 960;
const H = 300;
const C = { x: 480, y: 150 };
const IN: T[] = [
  { name: "GitHub", src: github, bg: "#0D1117", x: 70, y: 60 },
  { name: "OpenAPI", src: openapi, bg: "#FFFFFF", x: 170, y: 60 },
  { name: "Docusaurus", src: docusaurus, bg: "#FFFFFF", x: 70, y: 150 },
  { name: "Mintlify", src: mintlify, bg: "#0B0D0E", x: 170, y: 150 },
  { name: "Nextra", src: nextra, bg: "#FFFFFF", x: 70, y: 240 },
  { name: "MkDocs", src: mkdocs, bg: "#526CFE", x: 170, y: 240 },
];
const OUT: T[] = [
  { name: "Slack", src: slack, bg: "#FFFFFF", x: 790, y: 60 },
  { name: "Jira", src: jira, bg: "#FFFFFF", x: 890, y: 60 },
  { name: "Linear", src: linear, bg: "#5E6AD2", x: 790, y: 150 },
  { name: "Claude", src: claude, bg: "#D97757", x: 890, y: 150 },
  { name: "ChatGPT", src: openai, bg: "#000000", x: 790, y: 240 },
  { name: "Cursor", src: cursor, bg: "#14120B", x: 890, y: 240 },
];
const inPath = (t: T) => `M${t.x + 30} ${t.y} C ${t.x + 160} ${t.y}, ${C.x - 160} ${C.y}, ${C.x - 58} ${C.y}`;
const outPath = (t: T) => `M${C.x + 58} ${C.y} C ${C.x + 160} ${C.y}, ${t.x - 160} ${t.y}, ${t.x - 30} ${t.y}`;
const pct = (v: number, of: number) => `${(v / of) * 100}%`;

function Tile({ t, i, onHover }: { t: T; i: number; onHover: (name: string | null) => void }) {
  return (
    <motion.span
      className="hub-tile"
      style={{ left: pct(t.x, W), top: pct(t.y, H), animationDelay: `${(i % 6) * -0.7}s` }}
      initial={{ opacity: 0, scale: 0.6 }}
      whileInView={{ opacity: 1, scale: 1 }}
      viewport={{ once: true }}
      transition={{ type: "spring", bounce: 0.45, duration: 0.7, delay: 0.1 + i * 0.05 }}
      whileHover={{ scale: 1.12, y: -3 }}
      onHoverStart={() => onHover(t.name)}
      onHoverEnd={() => onHover(null)}
      onFocus={() => onHover(t.name)}
      onBlur={() => onHover(null)}
      tabIndex={0}
      aria-label={t.name}
    >
      <ToolDockTile style={{ background: t.bg }}><img src={t.src} alt="" /></ToolDockTile>
    </motion.span>
  );
}

// What each side's caption says while a tool is hovered.
const VERB_IN: Record<string, string> = { GitHub: "Reads your GitHub repos", OpenAPI: "Reads your OpenAPI specs", Docusaurus: "Reads Docusaurus docs", Mintlify: "Reads Mintlify docs", Nextra: "Reads Nextra docs", MkDocs: "Reads MkDocs sites" };
const VERB_OUT: Record<string, string> = { Slack: "Posts to Slack", Jira: "Files Jira tickets", Linear: "Files Linear issues", Claude: "Answers in Claude", ChatGPT: "Answers in ChatGPT", Cursor: "Answers in Cursor" };

function Caption({ side, text, hot }: { side: "l" | "r"; text: string; hot: boolean }) {
  return (
    <span className={`hub-cap hub-cap-${side} ${hot ? "hot" : ""}`}>
      <AnimatePresence mode="wait" initial={false}>
        <motion.span key={text} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.16 }}>{text}</motion.span>
      </AnimatePresence>
    </span>
  );
}

export default function LogoCloud() {
  const all = [...IN, ...OUT];
  const [hover, setHover] = useState<string | null>(null);
  const inHot = hover !== null && hover in VERB_IN;
  const outHot = hover !== null && hover in VERB_OUT;
  return (
    <div className="wrap lc">
      <p className="lc-h">Connects with the tools your team already uses</p>
      <div className="hub" role="img" aria-label={`Syncline reads from ${IN.map((t) => t.name).join(", ")} and reports to ${OUT.map((t) => t.name).join(", ")}`}>
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
          <defs>
            <linearGradient id="hub-in" x1="0" x2="1"><stop offset="0" stopColor="#FF5A1F" stopOpacity="0" /><stop offset=".6" stopColor="#FF5A1F" /><stop offset="1" stopColor="#FF5A1F" stopOpacity="0" /></linearGradient>
            <linearGradient id="hub-out" x1="0" x2="1"><stop offset="0" stopColor="#14C98A" stopOpacity="0" /><stop offset=".4" stopColor="#14C98A" /><stop offset="1" stopColor="#14C98A" stopOpacity="0" /></linearGradient>
          </defs>
          {IN.map((t, i) => (
            <g key={t.name}>
              <path d={inPath(t)} className="hub-wire" />
              <path d={inPath(t)} className="hub-pulse hub-pulse-in" pathLength={100} style={{ animationDelay: `${i * 0.45}s` }} />
            </g>
          ))}
          {OUT.map((t, i) => (
            <g key={t.name}>
              <path d={outPath(t)} className="hub-wire" />
              <path d={outPath(t)} className="hub-pulse hub-pulse-out" pathLength={100} style={{ animationDelay: `${1.3 + i * 0.45}s` }} />
            </g>
          ))}
        </svg>
        {all.map((t, i) => <Tile key={t.name} t={t} i={i} onHover={setHover} />)}
        <div className="hub-core" style={{ left: pct(C.x, W), top: pct(C.y, H) }}>
          <span className="hub-ring" /><span className="hub-ring hub-ring-2" />
          <span className="hub-mark"><Mark size={64} /></span>
        </div>
        <Caption side="l" text={inHot ? VERB_IN[hover!] : "Reads your repos and docs"} hot={inHot} />
        <Caption side="r" text={outHot ? VERB_OUT[hover!] : "Reports where your team works"} hot={outHot} />
      </div>
    </div>
  );
}
