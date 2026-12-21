#!/usr/bin/env bash
set -Eeuo pipefail
REMOTE="${1:?specify the SSH destination}"
REMOTE_REPORT="${2:-/srv/svlink/resources/management/report/index.html}"
DESTINATION="${3:-$HOME/Desktop/SDFA-resource-management/index.html}"
[[ "$REMOTE" != -* && "$REMOTE_REPORT" == /* && "$REMOTE_REPORT" != *$'\n'* ]] || { printf 'Invalid remote or absolute remote file path\n' >&2; exit 2; }
mkdir -p "$(dirname "$DESTINATION")"
TEMPORARY="$(mktemp "$(dirname "$DESTINATION")/.inventory.XXXXXX")"
trap 'rm -f "$TEMPORARY"' EXIT
scp -- "$REMOTE:$REMOTE_REPORT" "$TEMPORARY"
[[ -s "$TEMPORARY" ]] || { printf 'Empty remote report; existing local file retained\n' >&2; exit 1; }
mv "$TEMPORARY" "$DESTINATION"
trap - EXIT
printf '[SYNCED] %s\n' "$DESTINATION"
