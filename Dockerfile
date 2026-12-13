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
COPY tests/ tests/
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

# Директории для монтирования
RUN mkdir -p /app/output /app/for-all /app/templates /app/networks && \
    chown -R nebula:nebula /app && \
    chmod 0700 /app/output /app/networks

# fast_ping: file caps для non-root ICMP (после chown — он может сбрасывать xattr)
RUN setcap cap_net_raw+ep /app/fast_ping

USER nebula

ARG NEBULA_MANAGER_PORT=3000
EXPOSE ${NEBULA_MANAGER_PORT}

ENV NEBULA_MANAGER_HOST=0.0.0.0
ENV NEBULA_MANAGER_PORT=${NEBULA_MANAGER_PORT}

# B5: shell-форма CMD — ENV NEBULA_MANAGER_HOST/PORT читаются при старте
# контейнера (раньше порт был захардкожен, ENV были мёртвыми). Значения по
# умолчанию подставляются из ENV выше; docker run -e переопределяет.
CMD ["sh", "-c", "uvicorn main:app --host \"${NEBULA_MANAGER_HOST:-0.0.0.0}\" --port \"${NEBULA_MANAGER_PORT:-3000}\""]
