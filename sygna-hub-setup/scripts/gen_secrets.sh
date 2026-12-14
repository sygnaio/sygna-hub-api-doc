#!/usr/bin/env bash
# Generate settings.jwt_secret and settings.data_encryption_key in a local config.yml.
#
# Usage: gen_secrets.sh CONFIG_FILE [--force]
#
# - Only keys inside the (first) top-level `settings:` section are touched. CRLF files are supported.
# - Existing real values are kept unless --force is given. Placeholder values (empty,
#   the upstream example, anything containing <...>, all zeros) are replaced.
# - If a key is missing from `settings:` the script fails and leaves the file unchanged.
# - The generated values are written ONLY into CONFIG_FILE and are never printed, and are
#   not passed on any command line (they travel in the environment of the awk process).
# - The file is replaced atomically via a mode-600 temp file in the same directory.
#   Symlinks are refused.
#
# Changing data_encryption_key later makes credentials already stored in the database
# unreadable, so back it up and do not regenerate it on a live Hub.
set -euo pipefail
umask 077

CONFIG="${1:-}"
FORCE="${2:-}"
[ -n "$CONFIG" ] && [ -f "$CONFIG" ] || { echo "Usage: $0 CONFIG_FILE [--force]" >&2; exit 1; }
[ ! -L "$CONFIG" ] || { echo "ERROR: $CONFIG is a symlink; refusing to modify it" >&2; exit 1; }
[ -z "$FORCE" ] || [ "$FORCE" = "--force" ] || { echo "ERROR: unknown option $FORCE" >&2; exit 1; }
command -v openssl >/dev/null 2>&1 || { echo "ERROR: openssl is required" >&2; exit 1; }

tmp="$(mktemp "$(dirname "$CONFIG")/.gen_secrets.XXXXXX")"
trap 'rm -f "$tmp"' EXIT

JWT_NEW="$(openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | cut -c1-48)"
KEY_NEW="$(openssl rand -hex 32)"
FORCE_FLAG=0
[ "$FORCE" = "--force" ] && FORCE_FLAG=1
export JWT_NEW KEY_NEW FORCE_FLAG

# stdout -> new file, stderr -> one status word per line (CHANGED|KEPT|MISSING <key>), never values
status="$(awk '
  BEGIN { q = "\047" }
  function placeholder(line,   v) {
    v = line
    sub(/\r$/, "", v)
    sub(/^[^:]*:[ \t]*/, "", v)
    sub(/^#.*$/, "", v)
    sub(/[ \t]+#.*$/, "", v)
    gsub("^[\"" q "]|[\"" q "]$", "", v)
    return (v == "" || v == "p@ssWord0" || v == "000000000000000000000000000abcde" || v ~ /</ || v ~ /^0+$/)
  }
  function handle(key, val,   ind, cr) {
    seen[key] = 1
    if (ENVIRON["FORCE_FLAG"] == "1" || placeholder($0)) {
      match($0, /^[ \t]+/); ind = substr($0, 1, RLENGTH)
      cr = ($0 ~ /\r$/) ? "\r" : ""
      print ind key ": " val cr
      print "CHANGED " key > "/dev/stderr"
    } else {
      print
      print "KEPT " key > "/dev/stderr"
    }
  }
  /^[A-Za-z_][A-Za-z0-9_-]*:/ { in_settings = ($0 ~ /^settings:/) }
  in_settings && !seen["jwt_secret"] && /^[ \t]+jwt_secret:/ { handle("jwt_secret", ENVIRON["JWT_NEW"]); next }
  in_settings && !seen["data_encryption_key"] && /^[ \t]+data_encryption_key:/ { handle("data_encryption_key", ENVIRON["KEY_NEW"]); next }
  { print }
  END {
    if (!seen["jwt_secret"]) print "MISSING jwt_secret" > "/dev/stderr"
    if (!seen["data_encryption_key"]) print "MISSING data_encryption_key" > "/dev/stderr"
  }
' "$CONFIG" 2>&1 >"$tmp")"
unset JWT_NEW KEY_NEW

if printf '%s\n' "$status" | grep -q '^MISSING '; then
  echo "ERROR: not found under 'settings:': $(printf '%s\n' "$status" | sed -n 's/^MISSING //p' | tr '\n' ' ')" >&2
  echo "The file was NOT changed. Add the keys under settings: (see config.example.yml) and run again." >&2
  exit 1
fi

chmod 600 "$tmp"
mv "$tmp" "$CONFIG"
trap - EXIT

changed="$(printf '%s\n' "$status" | sed -n 's/^CHANGED //p' | tr '\n' ' ')"
kept="$(printf '%s\n' "$status" | sed -n 's/^KEPT //p' | tr '\n' ' ')"
if [ -z "$changed" ]; then
  echo "Nothing changed: ${kept}already look set (use --force to regenerate)."
else
  echo "Generated and wrote (values not shown): ${changed}"
  [ -z "$kept" ] || echo "Kept existing: ${kept}"
  echo "Back up data_encryption_key somewhere safe; losing it makes stored credentials unrecoverable."
fi
