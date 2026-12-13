#!/usr/bin/env bash
set -euo pipefail

# Build normalized ECC resources on a server where SDFA 5.0 has been packaged.
# Each input line is: name<TAB>input<TAB>output<TAB>contigCol<TAB>startCol<TAB>endCol<TAB>idCol<TAB>flags

ROOT="${1:?resource root is required}"
SDFA_JAR="${SDFA_JAR:?set SDFA_JAR to the SDFA 5.0 jar}"
ECC_JAR="${ECC_JAR:?set ECC_JAR to ecc-alpha-5.1.jar}"
THREADS="${THREADS:-4}"
MANIFEST="$ROOT/metadata/resources.tsv"

while IFS=$'\t' read -r name input output contig start end id flags; do
  [[ -z "$name" || "$name" == \#* ]] && continue
  args=(resource-build --input "$input" --output "$output" --name "$name" \
    --assembly GRCh38 --threads "$THREADS" --block-size 65536 \
    --contig-col "$contig" --start-col "$start" --end-col "$end")
  [[ "$id" != "-1" ]] && args+=(--id-col "$id")
  [[ "$flags" == *header* ]] && args+=(--header)
  [[ "$flags" == *zero-based* ]] && args+=(--zero-based)
  echo "[build] $name"
  java -Xmx8g -cp "$SDFA_JAR:$ECC_JAR" \
    edu.sysu.pmglab.sdfa.command.SDFAProgram "${args[@]}"
done < "$MANIFEST"

sha256sum "$ROOT"/ecc/*.ecc "$ROOT"/ecc/*.ranges.tsv > "$ROOT/metadata/ecc.sha256"
