#!/usr/bin/env bash
set -euo pipefail
TASK_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "$TASK_DIR/../.." && pwd)"
RESOURCE_PYTHON="${PYTHON:-python3}"
RESOURCE_REPO="${SVLINK_LOCAL_REPOSITORY:-$TASK_DIR/_state/repository}"
export ECC_JAR="${ECC_JAR:-$PROJECT_DIR/backend/libs/ecc-alpha-5.1.jar}"
"$RESOURCE_PYTHON" -c 'import sys,sqlite3; assert sys.version_info >= (3,11), "Python >=3.11 required"; db=sqlite3.connect(":memory:"); db.execute("CREATE VIRTUAL TABLE test USING rtree_i32(id,a,b)")'
if [[ "${1:-}" == "native" ]]; then
  shift
  exec "$RESOURCE_PYTHON" "$PROJECT_DIR/tools/local/svlink_local/cli.py" --repo "$RESOURCE_REPO" "$@"
fi
if [[ "${1:-}" == "import" ]]; then
  [[ -f "$ECC_JAR" ]] || { echo "ECC_JAR not found: $ECC_JAR" >&2; exit 2; }
  if [[ -n "${JAVA_HOME:-}" ]]; then
    [[ -x "$JAVA_HOME/bin/java" && -x "$JAVA_HOME/bin/javac" ]] || { echo 'JAVA_HOME must point to a JDK' >&2; exit 2; }
  else
    command -v java >/dev/null
    command -v javac >/dev/null
  fi
fi
if [[ $# -eq 0 ]]; then set -- serve; fi
exec "$RESOURCE_PYTHON" "$TASK_DIR/resource_manager.py" --repo "$RESOURCE_REPO" "$@"
