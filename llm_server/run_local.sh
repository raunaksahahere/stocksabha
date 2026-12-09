#!/usr/bin/env bash
# Local LLM for the desk: ollama + bearer-key proxy + Cloudflare quick tunnel.
# Prints the BASE URL to paste into the backend (LLM_BASE_URL or POST /admin/llm).
#
#   ./run_local.sh                  # uses qwen3:4b
#   MODEL=qwen3:1.7b ./run_local.sh # lighter
set -euo pipefail
cd "$(dirname "$0")"

MODEL="${MODEL:-qwen3:4b}"
PORT="${PORT:-8080}"
export LLM_API_KEY="${LLM_API_KEY:-$(openssl rand -hex 16)}"
export OLLAMA_NUM_PARALLEL="${OLLAMA_NUM_PARALLEL:-1}" OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_KEEP_ALIVE="${OLLAMA_KEEP_ALIVE:-30m}"
PY="${PY:-../.venv/bin/python}"; [ -x "$PY" ] || PY=python3
PIDS=()
cleanup() { for p in "${PIDS[@]:-}"; do kill "$p" 2>/dev/null || true; done; }
trap cleanup EXIT INT TERM

command -v ollama >/dev/null || { echo "install ollama: curl -fsSL https://ollama.com/install.sh | sh"; exit 1; }
if ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  ollama serve >/tmp/ollama.log 2>&1 & PIDS+=($!)
  for _ in $(seq 1 30); do curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break; sleep 1; done
fi
ollama pull "$MODEL"
echo "warming up $MODEL ..."
curl -fsS http://127.0.0.1:11434/api/chat -d "{\"model\":\"$MODEL\",\"think\":false,\"stream\":false,\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}" >/dev/null || true

"$PY" -m uvicorn proxy:app --host 127.0.0.1 --port "$PORT" >/tmp/llm_proxy.log 2>&1 & PIDS+=($!)
sleep 2

CF="$(command -v cloudflared || echo "$HOME/bin/cloudflared")"
if [ ! -x "$CF" ]; then
  mkdir -p "$HOME/bin"
  curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o "$HOME/bin/cloudflared"
  chmod +x "$HOME/bin/cloudflared"; CF="$HOME/bin/cloudflared"
fi
"$CF" tunnel --no-autoupdate --url "http://127.0.0.1:$PORT" 2>/tmp/cloudflared.log & PIDS+=($!)
URL=""
for _ in $(seq 1 60); do
  URL="$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /tmp/cloudflared.log | head -1 || true)"
  [ -n "$URL" ] && break; sleep 1
done
[ -n "$URL" ] || { echo "tunnel failed; see /tmp/cloudflared.log"; exit 1; }

cat <<EOF

================================================================
 LLM_BASE_URL=$URL/v1
 LLM_API_KEY=$LLM_API_KEY
 LLM_MODEL=$MODEL
 test: curl -s $URL/v1/models -H "Authorization: Bearer $LLM_API_KEY"
 hot-swap: curl -X POST \$BACKEND/admin/llm -H "X-Admin-Key: \$ADMIN_KEY" \\
             -H 'content-type: application/json' -d '{"base_url":"$URL/v1"}'
================================================================
(Ctrl-C to stop; the quick-tunnel URL changes every run)
EOF
wait
