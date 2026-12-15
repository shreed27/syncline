import scorecard from "./scorecard.json";

/** AI providers offered in Settings and Setup. The server holds their URLs (app/providers.py); keep the ids in step. */
export interface AiProvider { id: string; label: string; keyUrl?: string; prefix?: string }

export const AI_PROVIDERS: AiProvider[] = [
  { id: "anthropic", label: "Anthropic (Claude)", keyUrl: "https://platform.claude.com/settings/keys", prefix: "sk-ant-" },
  { id: "openai", label: "OpenAI", keyUrl: "https://platform.openai.com/api-keys", prefix: "sk-proj-" },
  { id: "google", label: "Google Gemini", keyUrl: "https://aistudio.google.com/apikey", prefix: "AIza" },
  { id: "groq", label: "Groq", keyUrl: "https://console.groq.com/keys", prefix: "gsk_" },
  { id: "openrouter", label: "OpenRouter", keyUrl: "https://openrouter.ai/keys", prefix: "sk-or-" },
  { id: "mistral", label: "Mistral", keyUrl: "https://console.mistral.ai/api-keys" },
  { id: "deepseek", label: "DeepSeek", keyUrl: "https://platform.deepseek.com/api_keys" },
  { id: "xai", label: "xAI (Grok)", keyUrl: "https://console.x.ai", prefix: "xai-" },
  { id: "together", label: "Together AI", keyUrl: "https://api.together.ai/settings/api-keys" },
  { id: "fireworks", label: "Fireworks", keyUrl: "https://app.fireworks.ai/settings/users/api-keys", prefix: "fw_" },
  { id: "custom", label: "Other (any API URL)" },
];

/** How a model did on Syncline's own accuracy test, or null when it hasn't been run. Written by evals/scorecard.py. */
export interface ModelScore { at: string; caught: number; breakages: number; wrongFlags: number; fixesRight: number }
export const SCORE_CASES = scorecard.cases;
export const scoreOf = (model: string): ModelScore | null =>
  (scorecard.models as Record<string, ModelScore>)[model.trim().split("/").pop() ?? ""] ?? null;

/** The provider a key belongs to, when its first characters say so. */
export const providerOf = (key: string) => AI_PROVIDERS.find((p) => p.prefix && key.trim().startsWith(p.prefix))?.id;
