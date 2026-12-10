import HalftoneWordmarkFooter from "./ui/halftone-wordmark-footer";
import { Mark } from "./Logo";
import { CONFIG } from "../config";
import xLogo from "../assets/logos/x.svg";

const GROUPS = [
  { title: "Product", links: [{ label: "How it works", href: "#flow" }, { label: "Features", href: "#features" }, { label: "Pricing", href: "#pricing" }] },
  { title: "Help", links: [{ label: "Sample report", href: "#report" }, { label: "Talk to the founders", href: CONFIG.contactEmail ? `mailto:${CONFIG.contactEmail}` : CONFIG.salesUrl }] },
];

// Site footer: Syncline's links over the halftone wordmark.
export default function Footer() {
  return (
    <HalftoneWordmarkFooter
      wordmark="syncline"
      label="Syncline"
      top={
        <div className="sf">
          <div className="sf-brand">
            <a href="#top" className="sf-logo" aria-label="Syncline, back to top">
              <Mark size={34} />
              <span>syncline</span>
            </a>
            <p>Docs that keep up with what you ship.</p>
            <a className="sf-cta" href="#pricing">Get started <span aria-hidden="true">→</span></a>
          </div>
          {GROUPS.map((g) => (
            <nav key={g.title} className="sf-col" aria-label={g.title}>
              <h3>{g.title}</h3>
              <ul>
                {g.links.map((l) => <li key={l.label}><a href={l.href}>{l.label}</a></li>)}
              </ul>
            </nav>
          ))}
          <div className="sf-col sf-follow">
            <h3>Follow</h3>
            <a className="sf-social" href={CONFIG.xUrl} target="_blank" rel="noreferrer" aria-label="Syncline on X">
              <img src={xLogo} alt="" width="16" height="16" />
            </a>
          </div>
          <p className="sf-meta">© {new Date().getFullYear()} Syncline · <a href="/privacy/">Privacy</a> · <a href="/terms/">Terms</a></p>
        </div>
      }
      palette={{ background: "#FAFAFA", ink: "#111114", warm: "#14C98A" }}
      fontFamily='"Space Grotesk", "Geist", system-ui, sans-serif'
      fontWeight={700}
      monoFamily='"Geist Mono", ui-monospace, Menlo, monospace'
      dotGap={6}
      crop={-0.34}
      grain={0.25}
      height="clamp(520px, 46vw, 700px)"
      className="site-foot"
    />
  );
}
