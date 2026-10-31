# Imagen única: API + web + plugins integrados, y también worker y migraciones (cambia el comando:
# `dash-tiempo db upgrade` migra SQLite o PostgreSQL; las migraciones van dentro de dash_core).
# Multi-stage: en la final no hay compiladores ni código fuente; solo el entorno ya instalado.
# Multi-arquitectura (amd64/arm64): docker buildx build --platform linux/amd64,linux/arm64 …

FROM python:3.12-slim-bookworm AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /src
# Solo lo que entra en el paquete (pyproject: dash_core, dash_api, dash_worker, plugins y web como datos)
COPY pyproject.toml ./
COPY packages ./packages
COPY services ./services
COPY plugins ./plugins
COPY apps/web/static ./apps/web/static
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install ".[postgres,redis]" \
 && find /opt/venv -name "__pycache__" -prune -o -name "*.pyc" -print -quit >/dev/null

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    DT_DATA_DIR=/app/data \
    DT_SECRETS_DIR=/run/secrets \
    DT_USER_PLUGINS_DIR=/app/plugins-user \
    DT_BIND=0.0.0.0 \
    DT_LOG_FORMAT=json
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
# Usuario sin privilegios; /app/data es lo único escribible (el contenedor puede ir con read_only: true)
RUN useradd --system --uid 10001 --home-dir /app dash \
 && mkdir -p /app/data /app/plugins-user \
 && chown -R dash /app/data /app/plugins-user
USER dash
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/v1/health', timeout=3)"
# Fuera de loopback la autenticación es obligatoria: dash-tiempo user set-password / apikey create
CMD ["dash-tiempo", "serve"]
