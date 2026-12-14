import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import type { ToolCall } from "@earendil-works/pi-ai";
import { registerScripted } from "./scripted-provider.ts";

/** Pipeline smoke only: these requests are scripted, not model responses. */
export default function (pi: ExtensionAPI) {
  const calls = JSON.parse(process.env.FIXTURE_SCRIPTED_CALLS ?? "[]") as ToolCall[];
  if (calls.length === 0) throw new Error("No scripted calls configured for fixture smoke");
  registerScripted(pi, calls);
}
