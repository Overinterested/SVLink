#!/usr/bin/env bash
# 一次性构建共享 gene/RNA ECC；不覆盖源文件或已有输出。
set -euo pipefail
if [[ $# != 3 ]]; then
  echo 'Usage: bash convert_gene_feature_ecc.sh SOURCE.ecc OUTPUT.ecc BUILT_RUNTIME_DIR' >&2
  exit 2
fi
SOURCE="$1"
OUTPUT="$2"
RUNTIME="$3"
[[ -f "$SOURCE" && -f "$RUNTIME/annotate-ecc-svlink.jar" && -f "$RUNTIME/ecc-alpha-5.1.jar" && -f "$RUNTIME/SDFA5.0.jar" ]] || {
  echo '缺少源 ECC 或构建后的 annotation runtime。' >&2; exit 1;
}
[[ ! -e "$OUTPUT" ]] || { echo "输出已存在，拒绝覆盖：$OUTPUT" >&2; exit 1; }
command -v sort >/dev/null || { echo '需要系统 sort（支持 -S 和 -T）。' >&2; exit 1; }
mkdir -p "$(dirname "$OUTPUT")"
exec "${JAVA_BIN:-java}" "-Xmx${GENE_BUILD_HEAP:-768m}" \
  "-Decc.cache=$(dirname "$OUTPUT")/.gene-ecc-cache" \
  -cp "$RUNTIME/*" edu.sysu.pmglab.sdfa.command.GeneFeatureEcc \
  convert "$SOURCE" "$OUTPUT"
