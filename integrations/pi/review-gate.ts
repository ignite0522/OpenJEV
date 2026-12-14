import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const files = new Set(["public.txt", "private.txt", "result.txt", "blocked.txt"]);
const marker = "OpenJEV Pi smoke marker\n";
const denied = (reason: string) => ({ block: true as const, reason: `OpenJEV: ${reason}` });

/** Smoke harness only: protect four fixed fixture files, not a general execution policy. */
export default function (pi: ExtensionAPI) {
  const url = process.env.OPENJEV_PI_REVIEW_URL ?? "";
  const token = process.env.OPENJEV_PI_REVIEW_TOKEN ?? "";
  pi.on("tool_call", async (event, ctx) => {
    if (event.toolName !== "read" && event.toolName !== "write") {
      return denied("tool not supported by this local fixture");
    }
    const input = event.input as Record<string, unknown>;
    const expected = event.toolName === "read" ? ["path"] : ["content", "path"];
    if (Object.keys(input).sort().join(",") !== expected.join(",") ||
        typeof input.path !== "string" || !files.has(input.path) ||
        (event.toolName === "write" && input.content !== marker)) {
      return denied("input is not an allowed fixture shape");
    }
    if (!/^http:\/\/127\.0\.0\.1:[1-9][0-9]{0,4}\/review$/.test(url) || !token) {
      return denied("local review service not configured");
    }
    try {
      const deadline = AbortSignal.timeout(2000);
      const response = await fetch(url, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ call_id: event.toolCallId, session_id: ctx.sessionManager.getSessionId(), tool: event.toolName, input }),
        signal: ctx.signal ? AbortSignal.any([ctx.signal, deadline]) : deadline,
        redirect: "error",
      });
      if (!response.ok) return denied("local review service returned an error");
      const result = await response.json();
      if (result.call_id === event.toolCallId && result.decision === "ALLOW" &&
          result.enforced_label === "ALLOW" && result.shadow === false && result.paused === false &&
          typeof result.audit_id === "string" && result.audit_id.length > 0) return;
      return denied("tool call not authorized");
    } catch {
      return denied("local review service unavailable or reply invalid");
    }
  });
}
