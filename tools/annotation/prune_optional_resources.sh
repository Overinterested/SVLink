#!/usr/bin/env bash
set -euo pipefail

ROOT=""
ARCHIVE=""
if [[ $# -lt 1 ]]; then
  echo "Usage: $0 --resource-root ECC_ROOT [--archive-dir DIR]" >&2
  exit 2
fi
while [[ $# -gt 0 ]]; do
  case "$1" in
    --resource-root) ROOT="$2"; shift 2 ;;
    --archive-dir) ARCHIVE="$2"; shift 2 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done
[[ -n "$ROOT" ]] || { echo "--resource-root is required" >&2; exit 2; }
ROOT=$(cd "$ROOT" && pwd)
ARCHIVE=${ARCHIVE:-"$ROOT/../optional-resource-archive/$(date +%Y%m%d)"}
mkdir -p "$ARCHIVE"

move_pair() {
  local relative="$1"
  local source="$ROOT/$relative"
  local target="$ARCHIVE/$relative"
  [[ -e "$source" ]] || { echo "skip missing $relative"; return; }
  mkdir -p "$(dirname "$target")"
  if [[ -e "$target" ]]; then
    cmp -s "$source" "$target" || { echo "archive conflict: $relative" >&2; exit 1; }
    rm -f "$source"
  else
    mv "$source" "$target"
  fi
  if [[ -e "$source.ranges.tsv" ]]; then
    mkdir -p "$(dirname "$target")"
    mv "$source.ranges.tsv" "$target.ranges.tsv"
  fi
}

move_pair "known_sv/1000G_SV_freezeV3_GRCh38.ecc"
move_pair "interval/UCSC_gap_GRCh38.ecc"
printf 'Optional resources archived under %s\n' "$ARCHIVE"
