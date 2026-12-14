#!/usr/bin/env bash
# Check that a Sygna Hub deployment is up.
#
# Usage: healthcheck.sh [--backend URL] [--frontend URL] [--callback URL] [--wait SECONDS]
#   --backend   Hub API base incl. /v1      (default http://localhost:8080/v1)
#   --frontend  Hub console URL             (default http://localhost:8000)
#   --callback  public callback_host to test reachability from this machine (optional)
#   --wait      seconds to keep retrying    (default 90)
# Exit code 0 only if every requested check passed.
set -uo pipefail

BACKEND="http://localhost:8080/v1"
FRONTEND="http://localhost:8000"
CALLBACK=""
WAIT=90
while [ $# -gt 0 ]; do
  case "$1" in
    --backend) BACKEND="${2:?}"; shift 2 ;;
    --frontend) FRONTEND="${2:?}"; shift 2 ;;
    --callback) CALLBACK="${2:?}"; shift 2 ;;
    --wait) WAIT="${2:?}"; shift 2 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done
command -v curl >/dev/null 2>&1 || { echo "ERROR: curl is required" >&2; exit 2; }
[[ "$WAIT" =~ ^[0-9]+$ ]] || { echo "ERROR: --wait must be a whole number of seconds" >&2; exit 2; }
for u in "$BACKEND" "$FRONTEND" ${CALLBACK:+"$CALLBACK"}; do
  [[ "$u" =~ ^https?://[A-Za-z0-9] ]] || { echo "ERROR: not an http(s) URL: $u" >&2; exit 2; }
done

fail=0
code_of() { # prints the HTTP status, or 000 when the connection fails (curl already prints 000)
  local c; c="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -- "$1" 2>/dev/null)" || true
  echo "${c:-000}"
}

wait_for() { # $1=label $2=url
  local end=$((SECONDS + WAIT)) code
  while :; do
    code="$(code_of "$2")"
    if [ "$code" = "200" ]; then echo "PASS  $1  ($2) -> 200"; return 0; fi
    [ $SECONDS -ge $end ] && { echo "FAIL  $1  ($2) -> $code after ${WAIT}s"; return 1; }
    sleep 3
  done
}

wait_for "backend API" "${BACKEND%/}/" || fail=1
if [ $fail -eq 0 ]; then
  echo "      release info: $(curl -s --max-time 10 -- "${BACKEND%/}/" | head -c 300)"
fi
wait_for "frontend console" "$FRONTEND" || fail=1

if [ -n "$CALLBACK" ]; then
  case "$CALLBACK" in
    https://*) ;;
    *) echo "FAIL  callback_host must be https (got: $CALLBACK)"; fail=1 ;;
  esac
  code="$(code_of "${CALLBACK%/}/v1/")"
  if [ "$code" = "200" ]; then
    echo "PASS  callback reachable from this machine (${CALLBACK%/}/v1/ -> 200)"
  else
    echo "FAIL  callback ${CALLBACK%/}/v1/ -> $code (Sygna Bridge must reach this URL over https)"; fail=1
  fi
fi

if [ $fail -eq 0 ]; then
  echo "All checks passed. Next: log in to the console with admin_account, then see references/production-checklist.md."
else
  echo "Some checks failed. See references/troubleshooting.md; container logs: docker compose logs backend"
fi
exit $fail
