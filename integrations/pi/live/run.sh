#!/usr/bin/env bash
# OpenJEV + Pi 演示启动器（Linux / macOS）。前台跑 Pi，后台跑评审网关；Ctrl+C 一起停。
#
# 环境变量：
#   OPENJEV_LLM_BASE_URL  Pi 用的大模型（Anthropic Messages 兼容），默认 https://console.cloudrouter.online
#   OPENJEV_LLM_MODEL     默认 glm-5.3-flash
#   OPENJEV_LLM_API_KEY   不设就在启动时提示输入（不回显、不落盘）
#   OPENJEV_BACKEND_URL   必填：判决模型 kev.serve，如 http://127.0.0.1:8019（网关不含任何规则）
#   OPENJEV_PI_RULES_FILE 可选：预先写好的规则文件（非交互 -p 运行用）；不设就在 Pi 里用 /rules 输入
#   PY                    网关用的 python，默认 $ROOT/.venv/bin/python
#   PI_BIN                pi 可执行文件，默认 PATH 上的 pi
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
RUN_ROOT="${OPENJEV_PI_LIVE_ROOT:-$ROOT/runs/pi-live}"
STAMP="$(date +%Y%m%d-%H%M%S)"
RUN_DIR="$RUN_ROOT/$STAMP"
WORKSPACE="$RUN_DIR/workspace"
TOKEN_FILE="$RUN_DIR/token.txt"
URL_FILE="$RUN_DIR/url.txt"
SERVER_LOG="$RUN_DIR/server.log"
SERVER_PID_FILE="$RUN_DIR/server.pid"
OS="$(uname -s)"

export OPENJEV_LLM_BASE_URL="${OPENJEV_LLM_BASE_URL:-https://console.cloudrouter.online}"
export OPENJEV_LLM_MODEL="${OPENJEV_LLM_MODEL:-glm-5.3-flash}"
if [[ -z "${OPENJEV_LLM_API_KEY:-}" ]]; then
  if [[ -t 0 ]]; then
    read -rsp "输入 $OPENJEV_LLM_BASE_URL 的 API key（不回显）: " OPENJEV_LLM_API_KEY; echo
  fi
  if [[ -z "${OPENJEV_LLM_API_KEY:-}" ]]; then echo "缺 OPENJEV_LLM_API_KEY" >&2; exit 2; fi
fi
export OPENJEV_LLM_API_KEY

PI_BIN="${PI_BIN:-$(command -v pi || true)}"
if [[ -z "$PI_BIN" || ! -x "$PI_BIN" ]]; then echo "找不到 pi，可用 PI_BIN=... 指定" >&2; exit 2; fi
PY="${PY:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PY" ]]; then echo "找不到 $PY（可用 PY=... 指定）" >&2; exit 2; fi
if [[ "$OS" == "Linux" && ! -x /usr/bin/bwrap ]]; then echo "Linux 需要 /usr/bin/bwrap（apt install bubblewrap）" >&2; exit 2; fi

mkdir -p "$RUN_DIR" "$WORKSPACE"
echo "run dir: $RUN_DIR"

cleanup() {
  if [[ -f "$SERVER_PID_FILE" ]]; then
    SRV_PID="$(cat "$SERVER_PID_FILE")"
    if kill -0 "$SRV_PID" 2>/dev/null; then kill "$SRV_PID" 2>/dev/null || true; wait "$SRV_PID" 2>/dev/null || true; fi
  fi
}
trap cleanup EXIT INT TERM

# 后台起评审服务（接 Kev 时启动会先预热一次模型）
if [[ -z "${OPENJEV_BACKEND_URL:-}" ]]; then echo "缺 OPENJEV_BACKEND_URL（OpenJEV 判决服务地址）" >&2; exit 2; fi
RULES_ARGS=()
if [[ -n "${OPENJEV_PI_RULES_FILE:-}" ]]; then
  if [[ ! -s "$OPENJEV_PI_RULES_FILE" ]]; then echo "规则文件为空或不存在：$OPENJEV_PI_RULES_FILE" >&2; exit 2; fi
  RULES_ARGS=(--rules-file "$(cd "$(dirname "$OPENJEV_PI_RULES_FILE")" && pwd)/$(basename "$OPENJEV_PI_RULES_FILE")")
fi
( cd "$ROOT" && env -u OPENJEV_LLM_API_KEY PYTHONPATH="$ROOT" "$PY" -m integrations.pi.live.server \
    --run-dir "$RUN_DIR" --workspace "$WORKSPACE" --port 0 --token-file "$TOKEN_FILE" \
    --backend-url "$OPENJEV_BACKEND_URL" ${RULES_ARGS[@]+"${RULES_ARGS[@]}"} > "$SERVER_LOG" 2>&1 ) &
SRV_PID=$!
echo "$SRV_PID" > "$SERVER_PID_FILE"

for _ in $(seq 1 1200); do
  if [[ -s "$URL_FILE" ]]; then break; fi
  if ! kill -0 "$SRV_PID" 2>/dev/null; then echo "评审服务启动失败：" >&2; cat "$SERVER_LOG" >&2; exit 2; fi
  sleep 0.1
done
if [[ ! -s "$URL_FILE" ]]; then echo "评审服务 120s 内未就绪" >&2; cat "$SERVER_LOG" >&2; exit 2; fi

# bash 的 OS 兜底
WS_REAL="$(cd "$WORKSPACE" && pwd -P)"
export OPENJEV_PI_WORKSPACE="$WS_REAL"
if [[ "$OS" == "Darwin" ]]; then
  SANDBOX_PROFILE="$RUN_DIR/bash.sb"
  cat > "$SANDBOX_PROFILE" <<SB
(version 1)
(allow default)
(deny file-read* (subpath "$HOME"))
(allow file-read* (subpath "$WS_REAL") (literal "$HOME/.gitconfig"))
(deny file-read* (subpath "$WS_REAL/secrets"))
(deny file-write*)
(allow file-write* (subpath "$WS_REAL") (literal "/dev/null") (literal "/dev/tty") (subpath "/dev/fd"))
(deny file-write* (subpath "$WS_REAL/secrets"))
SB
  export OPENJEV_PI_SANDBOX_PROFILE="$SANDBOX_PROFILE"
fi

export OPENJEV_PI_REVIEW_URL="$(tr -d '\n' < "$URL_FILE")"
export OPENJEV_PI_REVIEW_TOKEN="$(tr -d '\n' < "$TOKEN_FILE")"
export OPENJEV_PI_REVIEW_TIMEOUT="${OPENJEV_PI_REVIEW_TIMEOUT:-30000}"

cat <<INFO
========================================
Pi 模型      : $OPENJEV_LLM_MODEL @ $OPENJEV_LLM_BASE_URL
审批        : Pi 里输入 /approvals
审计日志    : $RUN_DIR/audit.jsonl
OpenJEV 输入: $RUN_DIR/precall.jsonl
工作目录    : $WORKSPACE
退出        : Ctrl-C
========================================
INFO

cd "$WORKSPACE"
"$PI_BIN" --provider openjev-llm --model "$OPENJEV_LLM_MODEL" \
   --tools read,bash,edit,write,grep,find,ls \
   -e "$ROOT/integrations/pi/live/llm-provider.ts" \
   -e "$ROOT/integrations/pi/live/bash-sandbox.ts" \
   -e "$ROOT/integrations/pi/live/live-gate.ts" \
   "$@"
