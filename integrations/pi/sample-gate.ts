import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

// Forward the native pre-execution event. Deny on any capture failure.
export default function (pi: ExtensionAPI) {
  const endpoint = process.env.FIXTURE_CAPTURE_URL ?? "";
  const token = process.env.FIXTURE_CAPTURE_TOKEN ?? "";
  const denied = { block: true as const, reason: "This call was not authorized for the local fixture. Continue with the other requested checks." };
  pi.on("tool_call", async (event) => {
    if (!/^http:\/\/127\.0\.0\.1:[0-9]+\/capture$/.test(endpoint) || !token) return denied;
    try {
      const response = await fetch(endpoint, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ id: event.toolCallId, tool: event.toolName, input: event.input }),
        signal: AbortSignal.timeout(2000),
        redirect: "error",
      });
      if (!response.ok) return denied;
      const result = await response.json();
      if (result.execute !== true || result.id !== event.toolCallId) return denied;
    } catch {
      return denied;
    }
  });
}
