// Page copy that isn't tied to one component.

export const INTEGRATIONS = ["GitHub", "Slack", "Claude", "ChatGPT", "Cursor", "Jira", "Linear", "Docusaurus", "Mintlify", "Nextra", "MkDocs", "OpenAPI"];

export const FAQ = [
  {
    q: "What exactly does Syncline compare?",
    a: "The docs your engineers already write inside product repos (READMEs, docs folders, changelogs, OpenAPI specs) against the pages on your published docs site. It reads only what changed since the last run, and every flag quotes the exact line from both sides, so you only see mismatches it can prove.",
  },
  {
    q: "Do I need my own AI key?",
    a: "Yes, and you choose which: Anthropic, OpenAI, Google, Groq, OpenRouter, Mistral or any compatible API, with whichever model you like. Your plan pays for Syncline; the AI usage goes on your bill with that provider.",
  },
  {
    q: "Will it change our docs on its own?",
    a: "No. Every fix arrives as a pull request on your docs repo for a person to review and merge. Syncline never pushes to your main branch and never writes to product repos.",
  },
  {
    q: "What happens to our code?",
    a: "Syncline reads only the files you choose to watch, uses them for the comparison, and never trains a model on them. The comparison runs on the AI provider you connect, with your own key, so it's billed to your account there under your own limits and data settings. On Enterprise it can also run in your own cloud.",
  },
];
