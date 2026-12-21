#!/usr/bin/env bash
set -Eeuo pipefail
export COPYFILE_DISABLE=1
ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
MAIN_RUN="${PRIORITY_MAIN_RUN:-$ROOT/releases/2026-10-09/ecc-builds/20261012T150038Z-24278}"
GENE_DIR="${CLINGEN_GENE_DIR:-$ROOT/releases/2026-10-10/GRCh38/ecc-builds/20261012T155314Z-26719/ClinGen_gene}"
ENHANCER_RUN="${ENHANCER_RUN:-$ROOT/releases/2026-10-09/ecc-builds/20261012T161847Z-27418}"
ARCHIVE="${PRIORITY_ARCHIVE:-$ROOT/exports/sdfa-priority-ecc-20261012.tar.gz}"
ECC_JAR="${ECC_JAR:-$ROOT/runtime/ecc-alpha-5.1.jar}"
JAVA_BIN="${JAVA_BIN:-java}"
JAVAC_BIN="${JAVAC_BIN:-javac}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
for tool in "$JAVA_BIN" "$JAVAC_BIN" "$PYTHON_BIN" tar sha256sum mktemp tee; do command -v "$tool" >/dev/null || { echo "Missing tool: $tool" >&2;exit 1;}; done
[[ ! -e "$ARCHIVE" && ! -e "$ARCHIVE.partial" ]] || { echo 'Archive/partial already exists; choose PRIORITY_ARCHIVE with a new name' >&2;exit 1;}
mkdir -p "$(dirname "$ARCHIVE")"
WORK="$(mktemp -d "$(dirname "$ARCHIVE")/priority-package.XXXXXX")"
BUNDLE="$WORK/sdfa-priority-ecc-20261012"
echo "[archive] $ARCHIVE"
echo "[work] $WORK"
trap 'echo "Packaging failed; working files retained at $WORK. Use the archive only after the final SUCCEEDED message and checksum sidecar exist." >&2' ERR
"$PYTHON_BIN" "$SCRIPT_DIR/package_priority_ecc.py" --main-run "$MAIN_RUN" --gene-dir "$GENE_DIR" \
  --enhancer-run "$ENHANCER_RUN" --bundle "$BUNDLE" > "$WORK/validation-inputs.tsv"
mkdir "$WORK/classes"
"$JAVAC_BIN" -source 8 -target 8 -cp "$ECC_JAR" -d "$WORK/classes" "$SCRIPT_DIR/VerifyResourceEcc.java"
while IFS=$'\t' read -r file assembly; do
  "$JAVA_BIN" -Xmx2g -cp "$WORK/classes:$ECC_JAR" VerifyResourceEcc "$file" "$assembly" \
    | tee -a "$BUNDLE/metadata/ecc-validation.log"
done < "$WORK/validation-inputs.tsv"
"$PYTHON_BIN" - "$BUNDLE" <<'PY'
import hashlib,json,re,sys
from pathlib import Path
root=Path(sys.argv[1]);path=root/'manifest.json'
manifest=json.loads(path.read_text())
logs=(root/'metadata/ecc-validation.log').read_text().splitlines()
if len(logs)!=8:raise ValueError('Eight successful ECC validation messages are required')
for resource,line in zip(manifest['resources'],logs):
    match=re.search(r'\[ECC_VERIFIED\] records=(\d+) configuredAssembly=(\S+)',line)
    if not match or match.group(2)!=resource['assembly']:raise ValueError('Validation log differs from resource list')
    resource['records']=int(match.group(1))
manifest['files']['metadata/ecc-validation.log']=hashlib.sha256((root/'metadata/ecc-validation.log').read_bytes()).hexdigest()
path.write_text(json.dumps(manifest,indent=2)+'\n')
with (root/'checksums.sha256').open('w') as stream:
    for name,digest in sorted(manifest['files'].items()):stream.write(digest+'  '+name+'\n')
PY
tar -czf "$ARCHIVE.partial" -C "$WORK" "$(basename "$BUNDLE")"
# Read the archive through tar, without a separate gzip -t pass.
tar -tzf "$ARCHIVE.partial" > "$WORK/archive-files.txt"
mv "$ARCHIVE.partial" "$ARCHIVE"
sha256sum "$ARCHIVE" > "$ARCHIVE.sha256"
trap - ERR
echo "[SUCCEEDED] 8 ECC resources packaged: $ARCHIVE"
echo "[archive checksum] $ARCHIVE.sha256"
echo "[work retained] $WORK"
