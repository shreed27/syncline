// Edit these before you launch. Everything the page links to, and every price, lives here.
export const CONFIG = {
  // Leave empty until you have an address on a domain you own; contact links then open the contact dialog.
  contactEmail: "",
  // Header links. Point these at your real pages once they exist.
  // The dashboard, on the same site. Plan buttons send people here as ?plan=<id>: Google sign-in, then payment, then the dashboard.
  appUrl: "/app",
  signupUrl: "#pricing", // header "Get started" scrolls to the plans
  docsUrl: "#faq", // e.g. https://docs.syncline.dev
  salesUrl: "#talk", // opens the contact dialog
  xUrl: "https://x.com/",
  githubUrl: "https://github.com/",

  // Pricing. monthly: null means "Custom".
  // Launch offer. Update `claimed` with real sign-ups only; it is hidden while it is 0.
  launch: { total: 100, claimed: 0, endsLabel: "Jan 31", fullFrom: "from Feb 1" },
  tiers: [
    {
      id: "starter",
      name: "Starter",
      monthly: 49,
      launch: 19,
      blurb: "For one API with a couple of SDKs.",
      cta: "Start with Starter",
      featured: false,
      features: ["3 product repos · 1 docs site", "Daily drift check", "One-click fix PRs"],
      missing: ["Email and Slack digest", "Checks on every merge", "Routed to owners", "Ask from Slack, Claude, Cursor"],
    },
    {
      id: "team",
      name: "Team",
      monthly: 149,
      launch: 59,
      blurb: "For a team shipping several products.",
      cta: "Start with Team",
      featured: true,
      features: ["6 product repos · 2 docs sites", "Checks on every merged PR", "Slack digest, routed to owners", "Ask from Slack, Claude, ChatGPT, Cursor", "Docs health score", "One flat price, no per-seat fees"],
      missing: [] as string[],
    },
    {
      id: "business",
      name: "Business",
      monthly: 499,
      launch: 199,
      blurb: "For many products and several docs sites.",
      cta: "Start with Business",
      featured: false,
      features: ["15 product repos · 5 docs sites", "Everything in Team", "Jira and Linear tickets", "Checks against your API spec", "Your own style rules", "Monthly health reports", "Priority support"],
      missing: [] as string[],
    },
  ],
  // Shown as a strip under the plans.
  enterprise: {
    title: "Enterprise · custom",
    blurb: "More than 15 repos, SSO and audit logs, runs in your own cloud, and a pilot on one product line.",
    cta: "Talk to us",
  },
};
