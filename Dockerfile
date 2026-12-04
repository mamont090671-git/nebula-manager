# ═══════════════════════════════════════════
#  nebula-manager — Dockerfile
# ═══════════════════════════════════════════

# ── Build stage ──
FROM python:3.14-slim AS builder

WORKDIR /build

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

COPY pyproject.toml .
COPY main.py .
COPY api/ api/
COPY config/ config/
COPY templates/ templates/
COPY public/ public/
COPY tests/ tests/

# ── Runtime stage ──
FROM python:3.14-slim

ARG NEBULA_VERSION=1.12.0
ARG TARGETARCH

# Установить зависимости
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates ssh-client && \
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
COPY --from=builder /build/tests/ tests/
COPY --from=builder /build/requirements.txt .
COPY --from=builder /build/pyproject.toml .
COPY enable-auth.sh .

# Директории для монтирования
RUN mkdir -p /app/output /app/for-all /app/templates && \
    chown -R nebula:nebula /app && \
    chmod 0700 /app/output

USER nebula

ARG NEBULA_MANAGER_PORT=3000
EXPOSE ${NEBULA_MANAGER_PORT}

ENV NEBULA_MANAGER_HOST=0.0.0.0
ENV NEBULA_MANAGER_PORT=${NEBULA_MANAGER_PORT}

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "3000"]
