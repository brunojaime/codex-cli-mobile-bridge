#!/usr/bin/env bash
# Restart a Bridge backend only once it has no active jobs.
#
# Unlike safe_restart_backend.sh, drain is not enabled while waiting, so new
# messages keep being accepted until the backend is actually idle. Drain is
# switched on only for the short window between "idle" and the restart; if a
# job slips in during that window, drain is released and waiting resumes.
#
# Usage: scripts/restart_when_idle.sh --url URL --service UNIT
#          [--expect-commit PREFIX] [--max-wait SECONDS] [--poll SECONDS] [--system]
#        scripts/restart_when_idle.sh --url URL --launchd LABEL ...   (macOS: launchctl kickstart)
set -euo pipefail

URL="" SERVICE="" LAUNCHD="" EXPECT="" MAX_WAIT=86400 POLL=10 SCOPE=user
while [[ $# -gt 0 ]]; do
  case "$1" in
    --url) URL="$2"; shift 2 ;;
    --service) SERVICE="$2"; shift 2 ;;
    --expect-commit) EXPECT="$2"; shift 2 ;;
    --max-wait) MAX_WAIT="$2"; shift 2 ;;
    --poll) POLL="$2"; shift 2 ;;
    --system) SCOPE=system; shift ;;
    --launchd) LAUNCHD="$2"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done
[[ -n "$URL" && ( -n "$SERVICE" || -n "$LAUNCHD" ) ]] || { echo "--url and --service (or --launchd) are required" >&2; exit 2; }

log() { printf '%s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$*"; }
field() {
  python3 -c 'import json,sys; v=json.load(sys.stdin).get(sys.argv[1]); print(str(v).lower() if isinstance(v,bool) else v)' "$1"
}
drain() {
  curl -fsS -m 30 -X POST -H 'Content-Type: application/json' \
    -d "{\"requested\":$1}" "$URL/maintenance/drain"
}

# Mientras se espera, el regulador de cupo no lanza trabajo nuevo: si no, nunca habría un rato libre.
FLAG="$HOME/.cache/nienfos-presupuesto/reinicio-pendiente"
trap 'rm -f "$HOME/.cache/nienfos-presupuesto/reinicio-pendiente"' EXIT

deadline=$((SECONDS + MAX_WAIT))
while :; do
  (( SECONDS < deadline )) || { log "timeout waiting for idle; nothing restarted"; exit 124; }
  active="$(curl -fsS -m 30 "$URL/maintenance/drain" | field active_job_count || echo unknown)"
  if [[ "$active" != "0" ]]; then
    mkdir -p "${FLAG%/*}" && echo "$active" > "$FLAG"   # Cuántos quedan: si sólo queda lo automático, el regulador lo pausa.
    sleep "$POLL"; continue
  fi
  log "idle; enabling drain"
  status="$(drain true)"
  ready=false
  for _ in 1 2 3 4 5 6; do
    [[ "$(field ready_to_restart <<<"$status")" == "true" ]] && { ready=true; break; }
    sleep 5
    status="$(curl -fsS -m 30 "$URL/maintenance/drain")"
  done
  if [[ "$ready" != "true" ]]; then
    log "a job started meanwhile; releasing drain and waiting again"
    drain false >/dev/null || true
    continue
  fi
  log "restarting ${SERVICE:-$LAUNCHD}"
  if [[ -n "$LAUNCHD" ]]; then launchctl kickstart -k "gui/$(id -u)/$LAUNCHD"
  elif [[ "$SCOPE" == system ]]; then sudo -n systemctl restart "$SERVICE"; else systemctl --user restart "$SERVICE"; fi
  break
done

for _ in $(seq 1 60); do
  health="$(curl -fsS -m 30 "$URL/health" 2>/dev/null || true)"
  if [[ -n "$health" ]]; then
    commit="$(field backend_commit <<<"$health")"
    log "health ok, backend_commit=$commit"
    if [[ "$(curl -fsS -m 30 "$URL/maintenance/drain" | field requested)" == "true" ]]; then
      drain false >/dev/null && log "drain released after restart"
    fi
    if [[ -n "$EXPECT" && "$commit" != "$EXPECT"* ]]; then
      log "unexpected commit (wanted $EXPECT)"; exit 3
    fi
    exit 0
  fi
  sleep 5
done
log "backend did not become healthy after restart"; exit 4
