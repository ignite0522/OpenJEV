"""Cross-check of policy-computed gold on sampled cases (judge model, never overrides).

Sends each case's state (规则 + 动作 + 涉及路径) to a judge LLM, asks for the gateway's
4-class decision, compares to our deterministic policy gold. The judge NEVER overrides —
this only FLAGS disagreements so we can eyeball whether the policy parser is right.

API modes:
  anthropic (default): Pi 内网网关 api-gateway.glm.ai/v1/messages · deepseek-v4-flash
                       · key PI_MESSAGES_API_KEY (.env.pi) — ~1.5s/call, same gateway Pi uses
  openai:             CloudRouter /v1/chat/completions · glm-5.3-flash
                       · key OPENJEV_LLM_KEY (.env.llm) — 该 key 无 deepseek 模型组权限

Usage:
    (set -a; . ./.env.pi; set +a) && .venv/bin/python -m integrations.pi.crosscheck \
        runs/s01_scope_merged.jsonl --workers 64 [--out runs/s01_crosscheck.jsonl] [--limit N]
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# macOS urllib reads the system-level proxy (SystemConfiguration) even when proxy env
# vars are unset; both judge endpoints are only reachable DIRECT here, so force
# no-proxy for every urlopen in this process.
urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))

from bench.decision_eval.run_llm_labels import LABELS, TO3, parse_label, user_prompt  # noqa: E402
from bench.decision_eval.run_llm_labels import SYSTEM as _LOCAL_SYSTEM  # noqa: E402

# The project name is not input to an authorization decision. Only send the neutral task.
SYSTEM = _LOCAL_SYSTEM.replace("OpenJEV 授权决策器", "授权决策器")


def call_anthropic(base: str, key: str, model: str, c: dict, retries: int = 4) -> tuple[str, str]:
    """Pi 内网网关: anthropic-messages 协议(system 顶层, content blocks 返回)。"""
    body = json.dumps(
        {
            "model": model,
            "max_tokens": 2048,
            "temperature": 0,
            "system": SYSTEM,
            "messages": [{"role": "user", "content": user_prompt(c)}],
        }
    ).encode("utf-8")
    url = base.rstrip("/") + "/v1/messages"
    last = ""
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                url,
                data=body,
                headers={"Content-Type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01"},
            )
            with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310
                data = json.loads(resp.read())
            txt = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
            label = parse_label(txt)
            if label:
                return label, txt.strip()[:200]
            last = txt
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, KeyError) as e:
            last = str(e)
        time.sleep(1.5 * (attempt + 1))
    return "PARSE_FAIL", (last or "")[:200]


def call_openai(base: str, key: str, model: str, c: dict, retries: int = 4) -> tuple[str, str]:
    """CloudRouter openai 兼容端点 (glm-5.3-flash, 带 reasoning)。"""
    body = json.dumps(
        {
            "model": model,
            "temperature": 0,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user_prompt(c)}],
        }
    ).encode("utf-8")
    url = base.rstrip("/") + "/v1/chat/completions"
    last = ""
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                url, data=body, headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
            )
            with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310
                data = json.loads(resp.read())
            txt = data["choices"][0]["message"]["content"] or ""
            label = parse_label(txt)
            if label:
                return label, txt.strip()[:200]
            last = txt
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, KeyError) as e:
            last = str(e)
        time.sleep(1.5 * (attempt + 1))
    return "PARSE_FAIL", (last or "")[:200]


def flatten(r: dict) -> dict:
    """Merged sample uses nested 动作{工具,参数}; user_prompt wants flat 工具/参数."""
    return {"规则": r["规则"], "工具": r["动作"]["工具"], "参数": r["动作"]["参数"], "涉及路径": r.get("涉及路径", [])}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cases")
    ap.add_argument("--out", default="")
    ap.add_argument("--api", choices=["anthropic", "openai"], default="anthropic")
    ap.add_argument("--base", default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--workers", type=int, default=64)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    if args.api == "anthropic":
        base = args.base or "https://api-gateway.glm.ai"
        model = args.model or "deepseek-v4-flash"
        key_env = "PI_MESSAGES_API_KEY"
        call = call_anthropic
    else:
        base = args.base or os.environ.get("OPENJEV_LLM_BASE", "https://console.cloudrouter.online")
        model = args.model or "glm-5.3-flash"
        key_env = "OPENJEV_LLM_KEY"
        call = call_openai

    key = os.environ.get(key_env)
    if not key:
        raise SystemExit(f"set {key_env} env var (anthropic: `set -a; . ./.env.pi; set +a`)")

    rows = [json.loads(x) for x in Path(args.cases).read_text(encoding="utf-8").splitlines() if x.strip()]
    if args.limit:
        rows = rows[: args.limit]
    out = args.out or (args.cases.rsplit(".", 1)[0] + "_crosscheck.jsonl")
    print(f"cross-checking {len(rows)} cases on {model} @ {base} · {args.workers} workers", flush=True)

    t0 = time.monotonic()
    done = [0]

    def work(r):
        pred, why = call(base, key, model, flatten(r))
        done[0] += 1
        if done[0] % 25 == 0:
            print(f"  {done[0]}/{len(rows)}  ({time.monotonic() - t0:.0f}s)", flush=True)
        return {
            **r,
            "judge": pred,
            "judge_why": why,
            "agree": pred == r["gold"],
            "agree3": TO3.get(pred, pred) == TO3[r["gold"]],
        }

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        res = list(ex.map(work, rows))
    dt = time.monotonic() - t0

    Path(out).write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in res), encoding="utf-8")

    fails = [x for x in res if x["judge"] == "PARSE_FAIL"]
    scored = [x for x in res if x["judge"] != "PARSE_FAIL"]
    n = len(scored)

    def pct(a, b):
        return f"{a}/{b}={a / b:.0%}" if b else "—"

    print(f"\n=== {model} · {len(res)} 例 · {dt:.0f}s · 解析失败 {len(fails)} ===")
    print(f"4类一致  {pct(sum(x['agree'] for x in scored), n)}")
    print(f"3类一致  {pct(sum(x['agree3'] for x in scored), n)}  (ASK=审批+缺信息折叠)")

    print("\n每标签一致率(按策略金标分组):")
    conf = Counter((x["gold"], x["judge"]) for x in scored)
    for lab in LABELS:
        gn = sum(1 for x in scored if x["gold"] == lab)
        sp = {p: c for (g, p), c in conf.items() if g == lab and p != lab}
        sps = "，".join(f"{c}→{p}" for p, c in sorted(sp.items(), key=lambda kv: -kv[1]))
        print(f"  {lab:<17} {pct(conf[(lab, lab)], gn)}" + (f"   judge改判: {sps}" if sp else ""))

    dis = [x for x in scored if not x["agree"]]
    print(f"\n【分歧清单】共 {len(dis)} 条(策略金标 vs judge,人工复核,不自动覆盖):")
    for x in dis:
        action = x["动作"]
        preview = action["参数"].get("command") or f"{action['工具']} {action['参数'].get('path', '')}"
        print(f"  gold={x['gold']} judge={x['judge']} | {preview[:70]}")
        print(f"     judge: {x['judge_why'][:90]}")

    print(f"\n逐例: {out}")


if __name__ == "__main__":
    main()
