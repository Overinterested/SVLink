#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
OUT="${1:-$REPO/build/dbnsfp-context}"
LIBS="${SDFA_RUNTIME_LIBS:-$REPO/backend/libs}"
mkdir -p "$OUT/classes"
CP="$LIBS/ecc-alpha-5.1.jar:$LIBS/SDFA5.0.jar:$LIBS/annotate-ecc.jar"
"${JAVAC_BIN:-javac}" -source 8 -target 8 -cp "$CP" -d "$OUT/classes" "$HERE/runtime-src/AnnotateEccProgram.java" "$HERE/runtime-src/SpecializedEccProgram.java" "$HERE/runtime-src/GeneFeatureEcc.java" "$HERE/runtime-src/EccCoordinateIndex.java" "$HERE/runtime-src/TypedAttributeJson.java" "$HERE/runtime-src/DbnsfpContextProgram.java"
"${JAR_BIN:-jar}" cf "$OUT/dbnsfp-context.jar" -C "$OUT/classes" .
"${JAVA_BIN:-java}" -Xmx128m -cp "$OUT/dbnsfp-context.jar:$CP" edu.sysu.pmglab.sdfa.command.DbnsfpContextProgram --help
printf 'DBNSFP_CONTEXT_JAR=%s/dbnsfp-context.jar\n' "$OUT"
