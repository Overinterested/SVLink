#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 3 || $1 != /* || $2 != /* || $3 != /* ]]; then
  printf 'Usage: %s /new/output-directory /GRCh37/dbNSFP.ecc /GRCh38/dbNSFP.ecc\n' "$0" >&2
  exit 2
fi

output=$1
grch37=$2
grch38=$3
generation37=${SVLINK_DBNSFP_GRCH37_GENERATION:-}
generation38=${SVLINK_DBNSFP_GRCH38_GENERATION:-}
if [[ ! $generation37 =~ ^[0-9a-f]{64}$ || ! $generation38 =~ ^[0-9a-f]{64}$ ]]; then
  printf 'Set SVLINK_DBNSFP_GRCH37_GENERATION and SVLINK_DBNSFP_GRCH38_GENERATION to the accepted 64-digit lowercase hex hashes.\n' >&2
  exit 2
fi
root=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
runtime="$root/runtime/dbnsfp/dbnsfp-context.jar"
libs="$root/backend/libs"
for file in "$grch37" "$grch38" "$runtime" "$libs/ecc-alpha-5.1.jar" \
  "$libs/SDFA5.0.jar" "$libs/annotate-ecc.jar"; do
  if [[ ! -f $file || ! -r $file ]]; then
    printf 'Required file is missing or unreadable: %s\n' "$file" >&2
    exit 1
  fi
done

java_bin=${JAVA_BIN:-java}
classpath="$runtime:$libs/ecc-alpha-5.1.jar:$libs/SDFA5.0.jar:$libs/annotate-ecc.jar"
main=edu.sysu.pmglab.sdfa.command.DbnsfpContextProgram
mkdir -- "$output"
pending="$output/.pending"
mkdir -- "$pending"

for assembly in GRCh37 GRCh38; do
  case "$assembly" in
    GRCh37) source=$grch37; expected=$generation37 ;;
    GRCh38) source=$grch38; expected=$generation38 ;;
  esac
  context="$pending/$assembly.context.ecc"
  printf 'Building %s context from %s\n' "$assembly" "$source"
  "$java_bin" -Xmx2g -XX:ActiveProcessorCount=3 -cp "$classpath" "$main" \
    install --ecc "$source" --assembly "$assembly" --release 5.4a --context "$context"
  "$java_bin" -Xmx2g -XX:ActiveProcessorCount=3 -cp "$classpath" "$main" \
    validate --context "$context" --generation "$expected"
done

published="$output/contexts"
mv -nT -- "$pending" "$published"
if [[ -e $pending || ! -f $published/GRCh37.context.ecc || ! -f $published/GRCh38.context.ecc ]]; then
  printf 'Could not publish the validated contexts at %s\n' "$published" >&2
  exit 1
fi
printf 'PASSED: %s/contexts\n' "$output"
