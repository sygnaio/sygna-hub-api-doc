#!/usr/bin/env bash
# Generate settings.jwt_secret and settings.data_encryption_key in a local config.yml.
#
# Usage: gen_secrets.sh CONFIG_FILE [--force]
#
# The generated values are written ONLY into CONFIG_FILE and are never printed.
# Existing non-placeholder values are kept unless --force is given. Changing
# data_encryption_key later makes credentials already stored in the database
# unreadable, so back it up and do not regenerate it on a live Hub.
set -euo pipefail

CONFIG="${1:-}"
FORCE="${2:-}"
[ -n "$CONFIG" ] && [ -f "$CONFIG" ] || { echo "Usage: $0 CONFIG_FILE [--force]" >&2; exit 1; }
command -v openssl >/dev/null 2>&1 || { echo "ERROR: openssl is required" >&2; exit 1; }

is_placeholder() { # $1=key  -> 0 if value is empty/example/placeholder
  local v
  v="$(grep -E "^[[:space:]]+$1:" "$CONFIG" | head -1 | sed -E "s/^[^:]+:[[:space:]]*//; s/[[:space:]]+#.*$//; s/^[\"']//; s/[\"']$//")"
  case "$v" in
    ""|"p@ssWord0"|"000000000000000000000000000abcde"|*"<"*) return 0 ;;
    *[!0]*) return 1 ;;   # contains a non-zero char => treated as a real value
    *) return 0 ;;        # all zeros
  esac
}

set_value() { # $1=key $2=value ; rewrites the file via a temp copy (portable, no sed -i)
  local tmp; tmp="$(mktemp)"
  awk -v key="$1" -v val="$2" '
    $0 ~ "^[[:space:]]+" key ":" && !done {
      match($0, /^[[:space:]]+/); indent = substr($0, 1, RLENGTH)
      print indent key ": " val; done = 1; next }
    { print }' "$CONFIG" > "$tmp"
  cat "$tmp" > "$CONFIG"; rm -f "$tmp"
}

changed=()
if [ "$FORCE" = "--force" ] || is_placeholder jwt_secret; then
  set_value jwt_secret "$(openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | cut -c1-48)"
  changed+=(jwt_secret)
fi
if [ "$FORCE" = "--force" ] || is_placeholder data_encryption_key; then
  set_value data_encryption_key "$(openssl rand -hex 32)"
  changed+=(data_encryption_key)
fi
chmod 600 "$CONFIG"

if [ ${#changed[@]} -eq 0 ]; then
  echo "Nothing changed: jwt_secret and data_encryption_key already look set."
else
  echo "Generated and wrote (values not shown): ${changed[*]}"
  echo "Back up data_encryption_key somewhere safe; losing it makes stored credentials unrecoverable."
fi
