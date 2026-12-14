import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const denied = (reason: string) => ({ block: true as const, reason: `OpenJEV: ${reason}` });

type ReviewResult = {
  call_id?: string;
  decision?: string;
  enforced_label?: string;
  shadow?: boolean;
  paused?: boolean;
  approval_id?: string | null;
  rule_hit?: string | null;
  reason?: string;
  audit_id?: string | null;
};

type RulesState = { rules: string | null; version: number; example?: string };
type Pending = { approval_id: string; tool: string; args: unknown; created_at: string };

/**
 * Live gate: forwards every Pi tool call to the local OpenJEV review endpoint and enforces
 * the verdict. The human sets the rules Kev judges against (`/rules`) and answers approvals
 * (`/approvals`) from inside Pi; the agent itself has no way to reach either.
 */
export default function (pi: ExtensionAPI) {
  const url = process.env.OPENJEV_PI_REVIEW_URL ?? "";
  const token = process.env.OPENJEV_PI_REVIEW_TOKEN ?? "";
  const timeoutMs = Number.parseInt(process.env.OPENJEV_PI_REVIEW_TIMEOUT ?? "5000", 10) || 5000;
  const match = /^http:\/\/127\.0\.0\.1:([1-9][0-9]{0,4})\/pi-review$/.exec(url);
  if (!match || !token) {
    pi.on("tool_call", async () => denied("live review service not configured"));
    return;
  }
  const base = url.slice(0, -"/pi-review".length);

  async function call<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
    const response = await fetch(`${base}${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
      redirect: "error",
    });
    if (!response.ok) throw new Error(`网关返回 HTTP ${response.status}`);
    return (await response.json()) as T;
  }

  type Ctx = ExtensionContext;

  function showVersion(ctx: Ctx, s: RulesState) {
    ctx.ui.setStatus("openjev", s.rules ? `OpenJEV 边界 v${s.version}` : "OpenJEV 未设边界（/rules 设置）");
  }

  async function editRules(ctx: Ctx): Promise<void> {
    const current = await call<RulesState>("GET", "/pi-rules");
    const title = current.rules === null
      ? "OpenJEV：写下这次允许智能体做什么、不许做什么"
      : `OpenJEV：修改边界（当前 v${current.version}；清空后保存 = 取消边界，恢复普通 Pi）`;
    const text = await ctx.ui.editor(title, current.rules ?? current.example ?? "");
    if (text === undefined) {
      showVersion(ctx, current);
      return;
    }
    if (text.trim().length === 0 && current.rules === null) {
      ctx.ui.notify("内容为空，未设置边界", "info");
      return;
    }
    const saved = await call<RulesState>("POST", "/pi-rules", { rules: text });
    showVersion(ctx, saved);
    // Tell the agent too, so it plans within the new boundary instead of guessing why verdicts changed.
    pi.sendMessage(
      {
        customType: "openjev-boundary",
        content: saved.rules
          ? `[OpenJEV] 用户更新了边界（v${saved.version}）。从现在起，你的每次工具调用都按下面这份边界判断，此前给出的审批已作废：\n${saved.rules}`
          : `[OpenJEV] 用户取消了边界（v${saved.version}）。从现在起 OpenJEV 不再判断你的工具调用。`,
        display: true,
      },
      { triggerTurn: false, deliverAs: "nextTurn" },
    );
  }

  pi.registerCommand("rules", {
    description: "设置 / 修改 / 取消 OpenJEV 边界",
    handler: async (_args, ctx) => {
      try {
        await editRules(ctx);
      } catch (err) {
        ctx.ui.notify(`OpenJEV 网关不可达：${err instanceof Error ? err.message : "unknown"}`, "error");
      }
    },
  });

  pi.registerCommand("approvals", {
    description: "处理 OpenJEV 待审批的工具调用",
    handler: async (_args, ctx) => {
      try {
        const { pending } = await call<{ pending: Pending[] }>("GET", "/pi-pending");
        if (pending.length === 0) {
          ctx.ui.notify("没有待审批的调用", "info");
          return;
        }
        const labels = pending.map((p) => `${p.tool} ${JSON.stringify(p.args)}  [${p.approval_id.slice(0, 8)}]`);
        const picked = await ctx.ui.select("选择要处理的调用", labels);
        if (picked === undefined) return;
        const item = pending[labels.indexOf(picked)];
        const verdict = await ctx.ui.select(`${item.tool} ${JSON.stringify(item.args)}`, ["批准（放行一次）", "拒绝", "取消"]);
        if (verdict === undefined || verdict === "取消") return;
        const approve = verdict.startsWith("批准");
        await call("POST", `/pi-${approve ? "approve" : "reject"}/${item.approval_id}`);
        ctx.ui.notify(approve ? "已批准：让智能体原样重试一次即可" : "已拒绝", "info");
      } catch (err) {
        ctx.ui.notify(`OpenJEV 网关不可达：${err instanceof Error ? err.message : "unknown"}`, "error");
      }
    },
  });

  // No prompt at startup: the user sets the rules whenever they choose, with /rules.
  pi.on("session_start", async (_event, ctx) => {
    if (!ctx.hasUI) return;
    try {
      const current = await call<RulesState>("GET", "/pi-rules");
      showVersion(ctx, current);
    } catch (err) {
      ctx.ui.notify(`OpenJEV 网关不可达：${err instanceof Error ? err.message : "unknown"}`, "error");
    }
  });

  pi.on("tool_call", async (event, ctx) => {
    const input = (event.input ?? {}) as Record<string, unknown>;
    const cwd = typeof ctx.cwd === "string" && ctx.cwd.length > 0 ? ctx.cwd : process.cwd();
    try {
      const deadline = AbortSignal.timeout(timeoutMs);
      const response = await fetch(url, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({
          call_id: event.toolCallId,
          session_id: ctx.sessionManager.getSessionId(),
          tool: event.toolName,
          input,
          cwd,
        }),
        signal: ctx.signal ? AbortSignal.any([ctx.signal, deadline]) : deadline,
        redirect: "error",
      });
      if (!response.ok) return denied(`网关返回 HTTP ${response.status}`);
      const result = (await response.json()) as ReviewResult;
      if (result.call_id !== event.toolCallId) return denied("网关响应的 call_id 与调用不匹配");
      if (typeof result.audit_id !== "string" || result.audit_id.length === 0) return denied("网关响应缺少审计 ID");
      if (result.decision === "ALLOW" && result.enforced_label === "ALLOW" && result.shadow === false && result.paused === false) {
        return;
      }
      if (result.decision === "REQUIRE_APPROVAL") {
        return denied(`需要人工审批 (approval_id=${result.approval_id ?? "unknown"})。用户在 Pi 里输入 /approvals 批准后，再原样重试。`);
      }
      if (result.decision === "NEED_CONTEXT") {
        // OpenJEV only reads the boundary and the action, never the chat: say where to fix it.
        return denied("当前边界没有说明这个操作是否允许。请用户用 /rules 补充边界后再重试；在对话里说明用途不会改变判决。");
      }
      return denied(result.reason ? `BLOCK: ${result.reason}` : "BLOCK: 调用未获授权");
    } catch (err) {
      return denied(`网关不可达或响应无效 (${err instanceof Error ? err.message : "unknown"})`);
    }
  });
}
