import { Mark } from "../Logo";

// Tools around Syncline, joined by lines with a mint pulse travelling into the centre.
// Coordinates share one 400×260 space so the SVG lines meet the HTML nodes at any size.
const NODES = [
  { label: "Slack", x: 60, y: 46 },
  { label: "Claude", x: 340, y: 46 },
  { label: "ChatGPT", x: 46, y: 214 },
  { label: "Cursor", x: 354, y: 214 },
];
const C = { x: 200, y: 120 };

export default function Beams() {
  return (
    <div className="beams" role="img" aria-label="Slack, Claude, ChatGPT, and Cursor connected to Syncline">
      <svg viewBox="0 0 400 260" preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient id="beam-grad" x1="0" x2="1">
            <stop offset="0" stopColor="#FF5A1F" stopOpacity="0" />
            <stop offset="0.5" stopColor="#FF5A1F" />
            <stop offset="1" stopColor="#FF5A1F" stopOpacity="0" />
          </linearGradient>
        </defs>
        {NODES.map((n, i) => {
          const mx = (n.x + C.x) / 2;
          const d = `M${n.x} ${n.y} Q ${mx} ${n.y} ${C.x} ${C.y}`;
          return (
            <g key={n.label}>
              <path d={d} className="beam-base" />
              <path d={d} className="beam-pulse" style={{ animationDelay: `${i * 0.55}s` }} pathLength={100} />
            </g>
          );
        })}
      </svg>
      {NODES.map((n) => (
        <span key={n.label} className="beam-node" style={{ left: `${(n.x / 400) * 100}%`, top: `${(n.y / 260) * 100}%` }}>{n.label}</span>
      ))}
      <span className="beam-core" style={{ left: "50%", top: `${(C.y / 260) * 100}%` }}><Mark size={46} tileColor="#111114" /></span>
    </div>
  );
}
