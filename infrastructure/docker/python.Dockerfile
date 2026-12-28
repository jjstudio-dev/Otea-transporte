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
# numpy<2.4: desde la 2.4 exige x86-64-v2 y no arranca en CPU antiguas ni en la CPU por defecto de Proxmox (kvm64)
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install ".[postgres,redis,embalses,modelos,tools]" "numpy<2.4" \
 && find /opt/venv -name "__pycache__" -prune -o -name "*.pyc" -print -quit >/dev/null

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    HOME=/tmp \
    PUID=1000 \
    PGID=1000 \
    TZ=Etc/UTC \
    DT_ENV=prod \
    DT_DATA_DIR=/data \
    DT_SECRETS_DIR=/config/secrets \
    DT_USER_PLUGINS_DIR=/config/plugins \
    DT_DISABLED_PLUGINS='["modelos"]' \
    DT_BIND=0.0.0.0 \
    DT_LOG_FORMAT=json
LABEL org.opencontainers.image.title="Otea" \
      org.opencontainers.image.description="Tu observatorio del entorno: tiempo, transporte, alertas y mapas" \
      org.opencontainers.image.source="https://github.com/jjstudio-dev/otea" \
      org.opencontainers.image.licenses="PolyForm-Noncommercial-1.0.0"
COPY --from=build /opt/venv /opt/venv
COPY infrastructure/docker/entrypoint.py /usr/local/bin/otea-entrypoint
WORKDIR /app
# /data (historial, copias y caché) y /config (claves y plugins propios) es lo único escribible.
# Arranca como root solo para dar esas carpetas a PUID:PGID y suelta los privilegios antes de abrir Otea.
# Con `user: "1000:1000"` tampoco pasa por root: entonces las carpetas ya deben ser de ese usuario.
RUN mkdir -p /data /config && chown 1000:1000 /data /config
VOLUME ["/data", "/config"]
EXPOSE 8000
ENTRYPOINT ["python", "/usr/local/bin/otea-entrypoint"]
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/v1/health', timeout=3)"
# La contraseña se crea en la web la primera vez, o se indica con DT_PASSWORD
CMD ["dash-tiempo", "serve"]
