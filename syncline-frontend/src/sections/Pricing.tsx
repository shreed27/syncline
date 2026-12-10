import { motion } from "motion/react";
import { SplitHeading } from "../components/motion";
import { CONFIG } from "../config";

const Check = () => (
  <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.5l3 3 6-7" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" /></svg>
);

const Cross = () => (
  <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M5 5l6 6M11 5l-6 6" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" /></svg>
);

// What each plan is for, in one line, shown under the price.
const FOR: Record<string, string> = {
  starter: "Try it on one API and see the fixes roll in.",
  team: "Every product your team ships, checked the moment code merges.",
  business: "Your whole company's docs, with tickets, rules and reports.",
};

export default function Pricing() {
  return (
    <section className="section" id="pricing">
      <div className="wrap">
        <div className="intro">
          <p className="kicker">Pricing</p>
          <SplitHeading text="Accurate docs, from $19 for 3 months" mark={["Accurate"]} />
        </div>

        <motion.div className="tiers" initial="hidden" whileInView="show" viewport={{ once: true, margin: "0px 0px -10% 0px" }} variants={{ hidden: {}, show: { transition: { staggerChildren: 0.1 } } }}>
          {CONFIG.tiers.map((t) => (
            <motion.article
              key={t.id}
              className={`tier ${t.featured ? "tier-featured" : ""}`}
              variants={{ hidden: { opacity: 0, y: 32 }, show: { opacity: 1, y: 0, transition: { type: "spring", bounce: 0, duration: 0.8 } } }}
            >
              {t.featured && <span className="tier-ribbon">Most teams pick this</span>}
              <div className="tier-head">
                <h3>{t.name}</h3>
                <p className="tier-for">{FOR[t.id]}</p>
              </div>
              <p className="price">
                <span className="price-cur">$</span><span className="price-n">{t.launch}</span><span className="price-per">/3 months</span>
                <s className="price-was" aria-label={`Regular price $${t.monthly} for 3 months`}>${t.monthly}</s>
              </p>
              <p className="tier-unit">Launch price · save ${t.monthly - t.launch}</p>
              <p className="tier-big">{t.features[0]}</p>
              <motion.a href={`${CONFIG.appUrl}/?plan=${t.id}`} className={`btn ${t.featured ? "btn-accent" : "btn-primary"} tier-cta`} whileTap={{ scale: 0.97 }}>
                {t.cta}
              </motion.a>
              <ul className="tier-features">
                {t.features.slice(1).map((x) => <li key={x}><Check />{x}</li>)}
                {t.missing.map((x) => <li key={x} className="off"><Cross />{x}</li>)}
              </ul>
            </motion.article>
          ))}
        </motion.div>
        <div className="ent">
          <div>
            <h3>{CONFIG.enterprise.title}</h3>
            <p>{CONFIG.enterprise.blurb}</p>
          </div>
          <a className="btn btn-ghost" href={CONFIG.salesUrl}>{CONFIG.enterprise.cta}</a>
        </div>
        <p className="tiers-note">Prices in USD, billed every 3 months. Launch prices apply to your first 3 months on every plan, then the regular price. Cancel anytime.</p>
      </div>
    </section>
  );
}
