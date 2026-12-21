#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
OUTPUT="${1:-$REPO/data/performance/svlink-20261021/runtime}"
DEPENDENCIES="${SDFA_RUNTIME_LIBS:-$REPO/backend/libs}"
"${PYTHON_BIN:-python3}" - "$HERE" "$OUTPUT" "$DEPENDENCIES" <<'PY'
import hashlib,json,os,shutil,subprocess,sys,tempfile
from pathlib import Path
here,output,deps=map(Path,sys.argv[1:]);output=output.resolve();deps=deps.resolve()
if output.exists():raise SystemExit('Use a new runtime output directory; old pinned runtimes are retained')
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
output.parent.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory(dir=output.parent) as work:
 stage=Path(work)/'runtime';stage.mkdir();classes=stage/'classes';classes.mkdir()
 sources=[here/'runtime-src'/name for name in ('AnnotateEccProgram.java','SpecializedEccProgram.java','GeneFeatureEcc.java','EccCoordinateIndex.java','TypedAttributeJson.java','SDFAProgram.java')]
 sources += [here/'ConservationEccBatch.java',here/'ConservationEccBuilder.java']
 cp=os.pathsep.join(str(deps/name) for name in ('SDFA5.0.jar','ecc-alpha-5.1.jar'))
 subprocess.run([os.environ.get('JAVAC_BIN','javac'),'-source','8','-target','8','-cp',cp,'-d',str(classes),*map(str,sources)],check=True)
 artifact=stage/'annotate-ecc-svlink.jar'
 subprocess.run([os.environ.get('JAR_BIN','jar'),'cf',str(artifact),'-C',str(classes),'.'],check=True)
 for name in ('SDFA5.0.jar','ecc-alpha-5.1.jar'):shutil.copy2(deps/name,stage/name)
 command=[os.environ.get('JAVA_BIN','java'),'-Xmx128m','-cp',str(artifact)+os.pathsep+str(stage/'*'),
  'edu.sysu.pmglab.sdfa.command.SDFAProgram','annotate-ecc','--help']
 check=subprocess.run(command,check=True,capture_output=True,text=True)
 if '--query-plan auto|scan|contig' not in check.stdout:raise SystemExit('CLI selected the older annotation implementation')
 (stage/'build-manifest.json').write_text(json.dumps(dict(schema='svlink-annotation-runtime/v1',
  sourceSha256={p.name:sha(p) for p in sources},artifactSha256=sha(artifact),
  dependencies={name:sha(stage/name) for name in ('SDFA5.0.jar','ecc-alpha-5.1.jar')},
  classpathSmoke='SDFAProgram annotate-ecc --help; new query plan confirmed',
  localInputParserPinnedRuntimeChanged=False),indent=2)+'\n')
 shutil.rmtree(classes);stage.rename(output)
print('[RUNTIME] '+str(output/'annotate-ecc-svlink.jar'))
print('SDFA_ANNOTATE_ECC_JAR='+str(output/'annotate-ecc-svlink.jar'))
PY
