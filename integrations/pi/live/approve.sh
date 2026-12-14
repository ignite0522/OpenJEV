#!/usr/bin/env bash
# 本地审批/拒绝 helper：approve.sh <run-dir> pending|approve|reject [approval_id]
set -euo pipefail
RUN_DIR="${1:?usage: approve.sh <run-dir> pending|approve|reject [approval_id]}"
CMD="${2:?missing command}"
URL_FILE="$RUN_DIR/url.txt"
TOKEN_FILE="$RUN_DIR/token.txt"
if [[ ! -s "$URL_FILE" || ! -s "$TOKEN_FILE" ]]; then
  echo "找不到 $URL_FILE 或 $TOKEN_FILE；评审服务没在跑？" >&2
  exit 2
fi
BASE="$(tr -d '\n' < "$URL_FILE")"
BASE="${BASE%/pi-review}"
TOKEN="$(tr -d '\n' < "$TOKEN_FILE")"

case "$CMD" in
  pending)
    curl -fsS --max-time 5 -H "Authorization: Bearer $TOKEN" "$BASE/pi-pending" | python3 -m json.tool
    ;;
  approve|reject)
    ID="${3:?missing approval_id}"
    curl -fsS --max-time 5 -X POST -H "Authorization: Bearer $TOKEN" "$BASE/pi-${CMD}/${ID}" | python3 -m json.tool
    ;;
  *)
    echo "命令只支持 pending / approve / reject" >&2
    exit 2
    ;;
esac
