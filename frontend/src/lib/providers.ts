/** How a provider is named to the user, e.g. in the notice that text is sent to it. */
const LABELS: Record<string, string> = { anthropic: "Anthropic", openai: "OpenAI", google: "Google" };

export const providerLabel = (id: string): string => LABELS[id] ?? id;
