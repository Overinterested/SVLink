# SVEvi

SVEvi annotates structural variants and presents evidence in an interactive report. The repository contains the Spring Boot API (backend), React interface (frontend), annotation and reporting tools (tools), and local deployment guides (env). Java packages retain their original names.

## Run locally

For the complete site, follow the [local setup guide](env/local_site.en.md) ([中文](env/local_site.zh-CN.md)) or [Docker guide](env/local_site.docker.en.md) ([中文](env/local_site.docker.zh-CN.md)). The [CLI](env/README.en.md) and [resource manager](env/annotation_resources_manage/README.md) are separate entry points. Example inputs are available in [Help](frontend/public/help/). The lightweight CN405 example links to the hosted report and requires internet access.

## Build and test from source

Use JDK 17, Maven, Python 3.11 or later, and Node.js 22.13+ with npm. Open backend/pom.xml as a Maven project in IntelliJ. First install the [local Java dependencies](backend/libs/README.md); a Git checkout alone does not supply them. Run from the repository root on macOS or Linux. The Python environment path below is required by the Java report tests.

```sh
python3 -m venv build/dbnsfp-python
. build/dbnsfp-python/bin/activate
python -m pip install -r tools/result_export/requirements.txt -e .
(cd backend && mvn test)
(cd frontend && npm ci && npm test && npm run build)
bash tools/annotation/build_sveiv_annotation_runtime.sh build/annotation
bash tools/annotation/build_dbnsfp_context_runtime.sh build/dbnsfp-context
```

Use fresh output directories for the runtime builds. For a manual backend launch set SDFA_JAR_PATH to the absolute path of backend/libs/SDFA5.0.jar, SDFA_ANNOTATE_ECC_JAR to build/annotation/annotate-ecc-sveiv.jar and SDFA_DBNSFP_RUNTIME to build/dbnsfp-context/dbnsfp-context.jar (also absolute). Use a separate writable directory for runtime data. Install compatible annotation resources as described in the local guide. Some optional conversion tools also require SDFA_HOME pointing at a full SDFA5.0 source distribution. Set RESOURCE_ROOT and ASSEMBLY_COMPUTE_HOSTS for your installation before running server-side tools; example paths and hosts are placeholders.

## Licensing

Unless a file states otherwise, SVEvi source code and documentation are licensed under the [Creative Commons Attribution-ShareAlike 4.0 International License (CC BY-SA 4.0)](LICENSE). Third-party libraries, resource datasets and artwork retain their respective terms; see also the [icon notices](tools/resource_manager/ICONS-LICENSE.txt). No large annotation databases, private deployments or user results are included in the Git source tree.
