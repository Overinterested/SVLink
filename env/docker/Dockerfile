# Debian Bookworm supports Raspberry Pi 4/5 (ARM64) and x86_64 servers.
ARG BASE_IMAGE=python:3.11-slim-bookworm
FROM maven:3.9-eclipse-temurin-17 AS java-runtime

FROM ${BASE_IMAGE}
COPY --from=java-runtime /opt/java/openjdk /opt/java/openjdk

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/data/svlink-home \
    JAVA_HOME=/opt/java/openjdk \
    PATH="/opt/java/openjdk/bin:${PATH}"

WORKDIR /app
COPY pyproject.toml ./
COPY tools/local/svlink_local ./tools/local/svlink_local
COPY tools/result_export ./tools/result_export
RUN pip install --no-deps . \
    && mkdir -p /data/svlink-home

ENTRYPOINT ["svlink-local"]
CMD ["doctor"]
