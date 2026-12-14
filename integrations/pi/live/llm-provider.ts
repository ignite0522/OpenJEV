// Registers an Anthropic Messages-compatible endpoint as Pi provider "openjev-llm".
// Endpoint, model and key all come from the environment; the key is read at request time
// and never written by this file:
//   OPENJEV_LLM_BASE_URL  e.g. https://console.cloudrouter.online
//   OPENJEV_LLM_MODEL     e.g. glm-5.3-flash
//   OPENJEV_LLM_API_KEY
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function (pi: ExtensionAPI) {
	const baseUrl = process.env.OPENJEV_LLM_BASE_URL ?? "";
	const model = process.env.OPENJEV_LLM_MODEL ?? "";
	if (!baseUrl || !model) {
		throw new Error("OpenJEV: 缺 OPENJEV_LLM_BASE_URL 或 OPENJEV_LLM_MODEL");
	}
	pi.registerProvider("openjev-llm", {
		baseUrl,
		apiKey: "$OPENJEV_LLM_API_KEY",
		api: "anthropic-messages",
		models: [
			{
				id: model,
				name: `${model} (OpenJEV live)`,
				reasoning: true,
				input: ["text"],
				cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
				contextWindow: 128000,
				maxTokens: 16384,
			},
		],
	});
}
