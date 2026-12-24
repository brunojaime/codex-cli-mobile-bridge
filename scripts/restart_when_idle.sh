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
#        --wait-detached: also wait for agents that run outside the Bridge (docs/ejecutor.md).
#                         Only needed to go back to a version that cannot reconnect to them.
#
# Exit: 0 a new process is healthy (and on --expect-commit); 124 never idle, nothing restarted;
#       3 new process on another commit; 4 new process not healthy; 5 the restart did not happen; 2 bad usage.
set -euo pipefail

URL="" SERVICE="" LAUNCHD="" EXPECT="" MAX_WAIT=86400 POLL=10 SCOPE=user DETACHED=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --url) URL="$2"; shift 2 ;;
    --service) SERVICE="$2"; shift 2 ;;
    --expect-commit) EXPECT="$2"; shift 2 ;;
    --max-wait) MAX_WAIT="$2"; shift 2 ;;
    --poll) POLL="$2"; shift 2 ;;
    --system) SCOPE=system; shift ;;
    --wait-detached) DETACHED=1; shift ;;
    --launchd) LAUNCHD="$2"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done
[[ -n "$URL" && ( -n "$SERVICE" || -n "$LAUNCHD" ) ]] || { echo "--url and --service (or --launchd) are required" >&2; exit 2; }

log() { printf '%s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$*"; }
field() {
  python3 -c 'import json,sys; v=json.load(sys.stdin).get(sys.argv[1]); print(str(v).lower() if isinstance(v,bool) else v)' "$1"
}
# Trabajos que frenan el reinicio. Los que corren aparte siguen solos: se cuentan sólo si se pidió.
busy() {
  python3 -c 'import json,sys; s=json.load(sys.stdin); print(int(s["active_job_count"]) + (int(s.get("detached_job_count") or 0) if sys.argv[1] else 0))' "$DETACHED" 2>/dev/null
}
drain() {
  curl -fsS -m 30 -X POST -H 'Content-Type: application/json' \
    -d "{\"requested\":$1}" "$URL/maintenance/drain"
}

# Mientras se espera, el regulador de cupo no lanza trabajo nuevo: si no, nunca habría un rato libre.
FLAG="$HOME/.cache/nienfos-presupuesto/reinicio-pendiente"
DRAINING=""
finish() {
  local code=$?
  rm -f "$FLAG" 2>/dev/null || true
  # Si algo falla a mitad de camino, el Bridge no queda en pausa.
  if [[ -n "$DRAINING" ]]; then
    for _ in 1 2 3 4 5 6; do drain false >/dev/null 2>&1 && { log "drain released"; break; }; sleep "$STEP"; done
  fi
  exit "$code"
}
trap finish EXIT
STEP="${RESTART_STEP_SECONDS:-5}"
pid() {
  if [[ -n "$LAUNCHD" ]]; then launchctl list "$LAUNCHD" 2>/dev/null | sed -n 's/.*"PID" = \([0-9]*\);.*/\1/p'
  elif [[ "$SCOPE" == system ]]; then systemctl show -p MainPID --value "$SERVICE"; else systemctl --user show -p MainPID --value "$SERVICE"; fi || true
}

deadline=$((SECONDS + MAX_WAIT))
while :; do
  (( SECONDS < deadline )) || { log "timeout waiting for idle; nothing restarted"; exit 124; }
  active="$(curl -fsS -m 30 "$URL/maintenance/drain" | busy || echo unknown)"
  if [[ "$active" != "0" ]]; then
    { mkdir -p "${FLAG%/*}" && echo "$active" > "$FLAG"; } || true   # Cuántos quedan: si sólo queda lo automático, el regulador lo pausa.
    sleep "$POLL"; continue
  fi
  log "idle; enabling drain"
  DRAINING=1
  # Un error acá (disco lleno, 500) no es un reinicio: se suelta la pausa y se vuelve a esperar.
  if ! status="$(drain true)"; then
    log "the Bridge refused the drain; waiting again"
    drain false >/dev/null 2>&1 && DRAINING=""
    sleep "$POLL"; continue
  fi
  ready=false
  for _ in 1 2 3 4 5 6; do
    [[ "$(field ready_to_restart <<<"$status")" == "true" && "$(busy <<<"$status")" == "0" ]] && { ready=true; break; }
    sleep "$STEP"
    status="$(curl -fsS -m 30 "$URL/maintenance/drain" || echo '{}')"
  done
  if [[ "$ready" != "true" ]]; then
    log "a job started meanwhile; releasing drain and waiting again"
    drain false >/dev/null && DRAINING=""
    sleep "$POLL"; continue
  fi
  before="$(pid)"
  log "restarting ${SERVICE:-$LAUNCHD} (pid ${before:-none})"
  restarted=true
  if [[ -n "$LAUNCHD" ]]; then launchctl kickstart -k "gui/$(id -u)/$LAUNCHD" || restarted=false
  elif [[ "$SCOPE" == system ]]; then sudo -n systemctl restart "$SERVICE" || restarted=false
  else systemctl --user restart "$SERVICE" || restarted=false; fi
  [[ "$restarted" == true ]] || { log "the restart command failed"; exit 5; }
  break
done

for _ in $(seq 1 60); do
  health="$(curl -fsS -m 30 "$URL/health" 2>/dev/null || true)"
  now="$(pid)"
  # Una respuesta sólo vale si la da un proceso nuevo.
  if [[ -n "$health" && -n "$now" && "$now" != "$before" ]]; then
    commit="$(field backend_commit <<<"$health")"
    log "health ok, pid $before -> $now, backend_commit=$commit"
    if [[ -n "$EXPECT" && "$commit" != "$EXPECT"* ]]; then
      log "unexpected commit (wanted $EXPECT)"; exit 3
    fi
    exit 0
  fi
  sleep "$STEP"
done
now="$(pid)"
[[ -n "$now" && "$now" == "$before" ]] && { log "the process never changed"; exit 5; }
log "backend did not become healthy after restart"; exit 4
