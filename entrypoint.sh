#!/bin/bash
echo "=============================================================="
echo " Starting Princess of Jannah 24/7 Cloud Engine (WhatsApp+WAT) "
echo "=============================================================="

# Persist lightweight JSON state (data/) + direct WhatsApp uploads on the 500MB Railway volume,
# while storing heavy link-downloaded MP4s & FFmpeg renders on spacious /tmp SSD (zero Errno 28)!
if [ -d "/app/auth_info_baileys" ]; then
  PERSIST_ROOT="/app/auth_info_baileys/_persistent_state"
  # Reclaim volume space from legacy media_vault copy on the 500MB volume
  rm -rf "${PERSIST_ROOT}/media_vault"
  mkdir -p "${PERSIST_ROOT}/data" "${PERSIST_ROOT}/direct_uploads" "/tmp/poj_media_vault"

  # Always refresh scholars.json from latest image
  if [ -f "/app/data/scholars.json" ]; then
    cp -f "/app/data/scholars.json" "${PERSIST_ROOT}/data/scholars.json"
  fi

  # Prune excessive Baileys sender-key files on the 500MB volume if > 1500 accumulate
  SK_COUNT=$(find /app/auth_info_baileys -maxdepth 1 -name 'sender-key-*' 2>/dev/null | wc -l)
  if [ "$SK_COUNT" -gt 1500 ]; then
    echo "[+] Pruning stale sender-key files ($SK_COUNT found) to keep 500MB volume lean..."
    find /app/auth_info_baileys -maxdepth 1 -name 'sender-key-*' -delete 2>/dev/null || true
  fi

  # Seed/repair queue.json & history.json using self-healing JSON parser so truncated files auto-recover!
  python - <<'PY'
import json
from pathlib import Path
from config import safe_read_json_list, atomic_write_json

persist_data = Path("/app/auth_info_baileys/_persistent_state/data")
img_data = Path("/app/data")

for fname in ("queue.json", "history.json"):
    p_file = persist_data / fname
    i_file = img_data / fname
    if not p_file.exists():
        seed = safe_read_json_list(i_file) if i_file.exists() else []
        atomic_write_json(p_file, seed)
    else:
        p_list = safe_read_json_list(p_file)
        if fname == "history.json" and i_file.exists():
            i_list = safe_read_json_list(i_file)
            seen = {x.get("id") for x in p_list if isinstance(x, dict)}
            for item in i_list:
                if isinstance(item, dict) and item.get("id") not in seen:
                    p_list.append(item)
        atomic_write_json(p_file, p_list)
PY

  # Stage pre-bundled fallback MP4s and any pending direct WhatsApp uploads into spacious /tmp/poj_media_vault
  if [ -d "/app/media_vault" ] && [ ! -L "/app/media_vault" ]; then
    cp -rn /app/media_vault/* /tmp/poj_media_vault/ 2>/dev/null || true
    rm -rf /app/media_vault
  fi
  cp -rn "${PERSIST_ROOT}/direct_uploads/"* /tmp/poj_media_vault/ 2>/dev/null || true

  if [ -d "/app/data" ] && [ ! -L "/app/data" ]; then
    rm -rf /app/data
  fi

  ln -sfn "${PERSIST_ROOT}/data" /app/data
  ln -sfn "/tmp/poj_media_vault" /app/media_vault
  echo "[+] Linked /app/data to persistent volume and /app/media_vault to spacious /tmp SSD!"
  df -h /app/auth_info_baileys /tmp || true
fi

# Configure git identity & authenticated remote if GITHUB_TOKEN is provided in Cloud
git config --global user.name "PrincessOfJannah Cloud Bot"
git config --global user.email "bot@princessofjannah.local"
if [ -n "$GITHUB_TOKEN" ]; then
  git remote set-url origin "https://x-access-token:${GITHUB_TOKEN}@github.com/Abujaphar01/princess-of-jannah.git" 2>/dev/null || true
fi

# Start FastAPI Web Dashboard (/qr, /queue, /bot-logs) + 24/7 WAT Auto-Scheduler
# Wrapped in a self-healing supervisor loop + local /health watchdog so uvicorn NEVER stays down!
PORT=${PORT:-10000}
echo "[+] Starting Supervised FastAPI Dashboard & 24/7 WAT Scheduler on port ${PORT}..."
(
  while true; do
    uvicorn server:app --host 0.0.0.0 --port ${PORT} --timeout-keep-alive 30
    echo "[!] uvicorn server:app exited ($?); restarting in 3s..."
    sleep 3
  done
) &

# Local HTTP /health Watchdog: auto-recovers uvicorn if it ever freezes or stops responding
(
  sleep 45
  FAILS=0
  while true; do
    if curl -fsS --max-time 12 "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1; then
      FAILS=0
    else
      FAILS=$((FAILS + 1))
      echo "[WATCHDOG] /health check failed (${FAILS}/3)"
      if [ "$FAILS" -ge 3 ]; then
        echo "[WATCHDOG] Restarting unresponsive uvicorn process..."
        python -c "import os, signal; [os.kill(int(p), signal.SIGKILL) for p in os.listdir('/proc') if p.isdigit() and 'uvicorn' in open(f'/proc/{p}/cmdline','rb').read().decode('utf-8','ignore')]" 2>/dev/null || true
        FAILS=0
      fi
    fi
    sleep 60
  done
) &

# Start the WhatsApp Multi-Device Bot Daemon in a self-healing supervisor loop
echo "[+] Starting WhatsApp Bot Daemon for group: Princess of Jannah Posts..."
while true; do
  node whatsapp_bot.js
  echo "[!] whatsapp_bot.js exited; restarting in 3s..."
  sleep 3
done
