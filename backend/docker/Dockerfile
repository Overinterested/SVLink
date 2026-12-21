FROM python:3.11-slim-bookworm AS java-base
RUN apt-get update \
    && apt-get install -y --no-install-recommends openjdk-17-jre-headless \
    && rm -rf /var/lib/apt/lists/*

FROM java-base AS build
RUN apt-get update \
    && apt-get install -y --no-install-recommends maven openjdk-17-jdk-headless \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app/backend
COPY backend/pom.xml ./
COPY backend/libs ./libs
COPY backend/src ./src
COPY tools /app/tools
COPY pyproject.toml /app/pyproject.toml
RUN mvn -q -DskipTests package \
    && bash /app/tools/annotation/build_svlink_annotation_runtime.sh /app/runtime/annotation \
    && bash /app/tools/annotation/build_dbnsfp_context_runtime.sh /app/runtime/dbnsfp

FROM java-base AS runtime
WORKDIR /app
COPY --from=build /app/backend/target/sdfa-web-server-1.0.0.jar /app/backend/app.jar
COPY --from=build /app/backend/libs /app/backend/libs
COPY --from=build /app/runtime /app/runtime
COPY --from=build /app/tools /app/tools
COPY --from=build /app/pyproject.toml /app/pyproject.toml
RUN pip install --no-cache-dir -r tools/result_export/requirements.txt \
    && pip install --no-cache-dir --no-deps . \
    && mkdir -p /data/uploads /data/results /data/logs /data/tmp /app/resources \
    && chown -R 10001:10001 /data

ENV SPRING_PROFILES_ACTIVE=prod \
    SDFA_UPLOAD_DIR=/data/uploads SDFA_RESULT_DIR=/data/results \
    SVLINK_LOG_FILE=/data/logs/svlink-web.log \
    SDFA_JAR_PATH=/app/backend/libs/SDFA5.0.jar \
    SDFA_ANNOTATE_ECC_JAR=/app/runtime/annotation/annotate-ecc-svlink.jar \
    SDFA_DBNSFP_RUNTIME=/app/runtime/dbnsfp/dbnsfp-context.jar \
    SDFA_DBNSFP_LIBS=/app/backend/libs \
    TMPDIR=/data/tmp SQLITE_TMPDIR=/data/tmp \
    JAVA_TOOL_OPTIONS="-Xms128m -Xmx2g -Djava.io.tmpdir=/data/tmp"

USER 10001:10001
WORKDIR /app/backend

EXPOSE 8080

ENTRYPOINT ["java", "-jar", "app.jar"]
