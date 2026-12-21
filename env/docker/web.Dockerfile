FROM maven:3.9-eclipse-temurin-17 AS maven-toolchain

FROM python:3.11-slim-bookworm AS java-python
COPY --from=maven-toolchain /opt/java/openjdk /opt/java/openjdk
ENV JAVA_HOME=/opt/java/openjdk PATH="/opt/java/openjdk/bin:${PATH}"
ENV PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONNOUSERSITE=1
WORKDIR /app

FROM java-python AS backend-build
COPY --from=maven-toolchain /usr/share/maven /opt/maven
ENV PATH="/opt/maven/bin:${PATH}"
COPY backend/pom.xml /app/backend/pom.xml
COPY backend/libs /app/backend/libs
COPY backend/src /app/backend/src
COPY tools/annotation /app/tools/annotation
COPY tools/result_export/open-targets-genes.json /app/tools/result_export/open-targets-genes.json
WORKDIR /app/backend
RUN mkdir -p /app/runtime \
    && mvn -version > /app/runtime/maven-version.txt 2>&1 \
    && mvn -B -DskipTests package \
    && bash /app/tools/annotation/build_svlink_annotation_runtime.sh /app/runtime/annotation \
    && bash /app/tools/annotation/build_dbnsfp_context_runtime.sh /app/runtime/dbnsfp

FROM java-python AS backend
COPY --from=backend-build /app/backend/target/sdfa-web-server-1.0.0.jar /app/backend/app.jar
COPY --from=backend-build /app/backend/libs /app/backend/libs
COPY --from=backend-build /app/runtime /app/runtime
COPY pyproject.toml /app/pyproject.toml
COPY tools/annotation /app/tools/annotation
COPY tools/resource_manager /app/tools/resource_manager
COPY tools/local/svlink_local /app/tools/local/svlink_local
COPY tools/result_export /app/tools/result_export
COPY env/local_docker.py env/local_site_private_resources.py env/LocalSiteGeneEccBuilder.java /app/env/
RUN python -m pip install --no-cache-dir -r /app/tools/result_export/requirements.txt \
    && python -m pip install --no-cache-dir --no-deps /app \
    && python -m pip freeze > /app/runtime/python-requirements.txt \
    && python --version > /app/runtime/python-version.txt 2>&1 \
    && java -version > /app/runtime/java-version.txt 2>&1 \
    && python -c "import sqlite3; db=sqlite3.connect(':memory:'); db.execute('CREATE VIRTUAL TABLE t USING rtree_i32(id,a,b)')" \
    && mkdir -p /data && chown 10001:10001 /data
ENV HOME=/data \
    TMPDIR=/data/tmp SQLITE_TMPDIR=/data/tmp \
    MPLCONFIGDIR=/data/cache/matplotlib XDG_CACHE_HOME=/data/cache \
    SPRING_PROFILES_ACTIVE=server
USER 10001:10001
EXPOSE 8080
CMD ["python", "/app/env/local_docker.py", "serve"]

FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend-build
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
COPY env/*.md /app/env/
RUN npm run build \
    && find dist -type d -exec chmod 755 {} + \
    && find dist -type f -exec chmod 644 {} +

FROM nginx:alpine AS frontend
COPY --from=frontend-build /app/frontend/dist /usr/share/nginx/html/svlink
COPY env/docker/nginx.local.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
