# ═══════════════════════════════════════════
#  nebula-manager — Dockerfile
# ═══════════════════════════════════════════

# ── Build stage ──
FROM python:3.14-slim AS builder

WORKDIR /build

# pyproject.toml — единственный источник истины по зависимостям
COPY pyproject.toml .
COPY api/ api/
COPY config/ config/
RUN pip install --no-cache-dir --prefix=/install .

COPY main.py .
COPY templates/ templates/
COPY public/ public/

# fast_ping: компиляция из C-источника (gcc только в builder-стадии)
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev && \
    rm -rf /var/lib/apt/lists/*
COPY fast_ping.c .
RUN gcc -O2 -pthread -o fast_ping fast_ping.c -lm

# ── Runtime stage ──
FROM python:3.14-slim

ARG NEBULA_VERSION=1.12.0
ARG TARGETARCH

# Установить зависимости (libcap2-bin — setcap для fast_ping)
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates ssh-client libcap2-bin && \
    rm -rf /var/lib/apt/lists/*

# Скачать nebula-cert
RUN ARCH="${TARGETARCH:-amd64}" && \
    if [ "$ARCH" = "arm64" ]; then \
        NEBULA_ARCH="linux-arm64"; \
    else \
        NEBULA_ARCH="linux-amd64"; \
    fi && \
    curl -fsSL "https://github.com/slackhq/nebula/releases/download/v${NEBULA_VERSION}/nebula-${NEBULA_ARCH}.tar.gz" \
      | tar xz -C /tmp && \
    mv /tmp/nebula-cert /usr/local/bin/nebula-cert && \
    chmod +x /usr/local/bin/nebula-cert

# Пользователь
RUN groupadd -r nebula && useradd -r -g nebula -d /app -s /sbin/nologin nebula

WORKDIR /app

# Python-пакеты
COPY --from=builder /install /usr/local

# Исходный код
COPY --from=builder /build/api/ api/
COPY --from=builder /build/main.py .
COPY --from=builder /build/config/ config/
COPY --from=builder /build/templates/ templates/
COPY --from=builder /build/public/ public/
COPY enable-auth.sh .
COPY --from=builder /build/fast_ping fast_ping
COPY entrypoint.sh .

# Директории для монтирования
RUN mkdir -p /app/output /app/for-all /app/templates /app/networks /app/data && \
    chown -R nebula:nebula /app && \
    chmod 0700 /app/output /app/networks /app/data && \
    chmod +x /app/entrypoint.sh

# fast_ping: file caps для non-root ICMP (после chown — он может сбрасывать xattr)
RUN setcap cap_net_raw+ep /app/fast_ping

USER nebula

ARG NEBULA_MANAGER_PORT=3000
EXPOSE ${NEBULA_MANAGER_PORT}

ENV NEBULA_MANAGER_HOST=0.0.0.0
ENV NEBULA_MANAGER_PORT=${NEBULA_MANAGER_PORT}

# Metadata labels
LABEL org.opencontainers.image.title="nebula-manager" \
      org.opencontainers.image.description="Visual manager for Nebula VPN: deployment, gateway setup, CA rotation" \
      org.opencontainers.image.url="https://github.com/mamont090671-git/nebula-manager" \
      org.opencontainers.image.documentation="https://github.com/mamont090671-git/nebula-manager/blob/master/README.md" \
      org.opencontainers.image.vendor="mamont090671-git" \
      org.opencontainers.image.licenses="MIT" \
      quickstart="sudo mkdir -p /opt/nebula-manager-data /opt/nebula-manager-output && sudo chown -R 999:999 /opt/nebula-manager-* && docker run -d --name nebula-manager --restart unless-stopped -p 3000:3000 --cap-add NET_RAW -v /opt/nebula-manager-data:/app/data -v /opt/nebula-manager-output:/app/output -e NEBULA_MANAGER_DATA_DIR=/app/data ghcr.io/mamont090671-git/nebula-manager:latest"

# Entrypoint: автоматически создаёт дефолтные файлы при первом запуске
ENTRYPOINT ["/app/entrypoint.sh"]
