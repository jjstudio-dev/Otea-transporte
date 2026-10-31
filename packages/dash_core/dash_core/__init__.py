"""Core de Otea (antes Dash Tiempo): todo lo que no es específico de una fuente (ver )."""

from importlib.metadata import PackageNotFoundError, version

# Contrato con los plugins (semver): añadir sube el minor, romper sube el major.
# 1.1: dash_core.sdk, dash_core.testing, interfaz Store y modo replay.
# 1.2: API keys en Store, provides.route_scope, ApiError(headers=...).
# 1.3: Store.changes(), Freshness.status/age_s, manifiesto freshness, Bus Protocol, IngestResult.changes.
# 1.4: categoría service, permissions.store, ctx.add_router(scope=), ctx.freshness(), ctx.directory.
# 1.5: manifiesto web, /v1/plugins/<id>/web/ y web_entry en /v1/plugins.
# 1.6: Store.backup().
# 1.7: Store.prune() y PRUNABLE, WeightedRateLimiter(reserve=) y acquire(priority=, max_wait=), tema
#      disk.state_changed, reglas shift en replay.yaml.
# 1.8: avisos CAP: Alert, alert_from_cap y parse_cap_xml en el sdk, Store.upsert_alerts/query_alerts/
#      supersede_alerts, changes("alerts"), temas alerts.created/updated, scope read:alerts y /v1/ingest/alert.
CORE_API_VERSION = "1.13"

def _installed_version() -> str:
    """Versión única: la de pyproject.toml, leída de los metadatos (distribución `otea`; antes `dash-tiempo`)."""
    for dist in ("otea", "dash-tiempo"):
        try:
            return version(dist)
        except PackageNotFoundError:
            continue
    return "0.0.0+local"  # ejecución desde el código fuente sin instalar


__version__ = _installed_version()
