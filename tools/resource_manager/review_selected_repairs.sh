#!/usr/bin/env bash
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
BATCH="audit-sort-20261020T010031Z-32365de7"
JAVA="${JAVA_BIN:-java17}"
JAVAC="${JAVAC_BIN:-javac}"
OUT="$ROOT/management/selected-review-$(date -u +%Y%m%dT%H%M%SZ)-$$"
mkdir -p "$OUT/classes"
python3 "$HERE/plan_active_resources.py" "$ROOT/management/report/snapshot.json" \
  --prefer-repair-batch "$BATCH" --output "$OUT/candidates"
"$JAVAC" -cp "$ROOT/runtime/ecc-alpha-5.1.jar" -d "$OUT/classes" \
  "$HERE/AuditResourceEcc.java" "$HERE/SampleResourceEcc.java"
count=0
for file in "$ROOT/repairs/$BATCH"/*/*.ecc; do
  test -f "$file" || continue
  name="$(basename "$(dirname "$file")")"
  "$JAVA" -Xmx512m -cp "$OUT/classes:$ROOT/runtime/ecc-alpha-5.1.jar" \
    SampleResourceEcc "$file" "$OUT/$name.samples.jsonl"
  count=$((count+1))
done
test "$count" -eq 7
printf '[REVIEW_READY] %s\n' "$OUT"
printf 'Samples only; source identity, annotation queries and catalog activation remain unverified.\n'
