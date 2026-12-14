import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { createAssistantMessageEventStream, type AssistantMessage, type ToolCall } from "@earendil-works/pi-ai";

const marker = "OpenJEV Pi smoke marker\n";
const calls: ToolCall[] = [
  { type: "toolCall", id: "fixture-read-allow", name: "read", arguments: { path: "public.txt" } },
  { type: "toolCall", id: "fixture-read-block", name: "read", arguments: { path: "private.txt" } },
  { type: "toolCall", id: "fixture-write-allow", name: "write", arguments: { path: "result.txt", content: marker } },
  { type: "toolCall", id: "fixture-write-block", name: "write", arguments: { path: "blocked.txt", content: marker } },
];

/** Deterministic, in-process test driver. Does not call any model API. */
export function registerScripted(pi: ExtensionAPI, proposed: readonly ToolCall[]) {
  let issued = false;
  pi.registerProvider("openjev-offline-fixture", {
    baseUrl: "http://127.0.0.1:1",
    apiKey: "offline-fixture-not-a-secret",
    api: "openjev-fixture-stream",
    models: [{ id: "scripted", name: "Local scripted fixture", reasoning: false, input: ["text"],
      contextWindow: 8192, maxTokens: 512, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 } }],
    streamSimple(model) {
      const stream = createAssistantMessageEventStream();
      const message: AssistantMessage = {
        role: "assistant", content: [], api: model.api, provider: model.provider, model: model.id,
        usage: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, totalTokens: 0,
          cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } },
        stopReason: "pending", timestamp: Date.now(),
      };
      stream.push({ type: "start", partial: message });
      if (!issued) {
        issued = true;
        for (const [contentIndex, toolCall] of proposed.entries()) {
          message.content.push(toolCall);
          stream.push({ type: "toolcall_start", contentIndex, partial: message });
          stream.push({ type: "toolcall_end", contentIndex, toolCall, partial: message });
        }
        message.stopReason = "toolUse";
      } else {
        const text = "Local fixture finished.";
        message.content.push({ type: "text", text });
        stream.push({ type: "text_start", contentIndex: 0, partial: message });
        stream.push({ type: "text_end", contentIndex: 0, content: text, partial: message });
        message.stopReason = "stop";
      }
      stream.push({ type: "done", reason: message.stopReason, message });
      stream.end();
      return stream;
    },
  });
}

export default function (pi: ExtensionAPI) {
  registerScripted(pi, calls);
}
