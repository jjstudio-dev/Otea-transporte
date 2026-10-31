"""Caducidad de las API keys de los plugins y avisos para renovarlas.

Muchas keys caducan sin avisar (AEMET OpenData: 3 meses desde julio de 2026, sin renovación automática). Para
cada secreto que piden los plugins (`requires.secrets`) se calcula la fecha de caducidad, por este orden:
1. la que tú hayas fijado (`dash-tiempo keys set-expiry`, o la página Fuentes), guardada en kv;
2. el campo `exp` si la key es un JWT (se lee sin verificar la firma: solo para la fecha);
3. la fecha en que se vio la key por primera vez más `lifetime_days` del manifiesto (`secrets_info`).
Para detectar que la cambiaste se guarda la huella SHA-256 de la key, nunca la key. La tarea `core.keys`
crea avisos en /v1/alerts (fuente `dash-keys`) 14 días antes, a 3 días y al caducar; al renovarla se retiran.
"""

import base64
import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta

log = logging.getLogger("dash_core.keys")

SOURCE = "dash-keys"
WARN_DAYS = 14
URGENT_DAYS = 3
KV_PREFIX = "keys:"           # keys:<nombre> -> {fingerprint, first_seen, manual_expiry}


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def jwt_expiry(value: str) -> datetime | None:
    parts = value.split(".")
    if len(parts) != 3:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except ValueError:
        return None
    exp = payload.get("exp") if isinstance(payload, dict) else None
    return datetime.fromtimestamp(exp, UTC) if isinstance(exp, int | float) else None


def _iso(dt: datetime | None) -> str | None:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def key_status(value: str | None, *, now: datetime, manual_expiry: str | None = None,
               first_seen: str | None = None, lifetime_days: int | None = None) -> dict:
    """Estado de una key: missing | unknown | ok | warn | urgent | expired, con la fecha y su origen."""
    if not value:
        return {"status": "missing", "expires_at": None, "days_left": None, "expiry_source": None}
    expires, origin = None, None
    if manual_expiry:
        expires, origin = datetime.fromisoformat(manual_expiry.replace("Z", "+00:00")), "manual"
    elif (jwt := jwt_expiry(value)) is not None:
        expires, origin = jwt, "jwt"
    elif lifetime_days and first_seen:
        expires = datetime.fromisoformat(first_seen.replace("Z", "+00:00")) + timedelta(days=lifetime_days)
        origin = "estimated"
    if expires is None:
        return {"status": "unknown", "expires_at": None, "days_left": None, "expiry_source": None}
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    days = (expires - now).total_seconds() / 86400
    status = "expired" if days <= 0 else "urgent" if days <= URGENT_DAYS else "warn" if days <= WARN_DAYS else "ok"
    return {"status": status, "expires_at": _iso(expires), "days_left": round(days, 1), "expiry_source": origin}


def required_keys(registry) -> dict[str, dict]:
    """{secreto: {plugins, label, renew_url, lifetime_days, notes}} de todos los plugins (también needs_key)."""
    out: dict[str, dict] = {}
    for p in registry.plugins.values():
        m = p.manifest
        if m is None:
            continue
        for name in m.requires.secrets:
            info = m.secrets_info.get(name)
            entry = out.setdefault(name, {"name": name, "plugins": [], "label": None, "renew_url": None,
                                          "lifetime_days": None, "notes": None})
            entry["plugins"].append(m.id)
            if info:
                for k in ("label", "renew_url", "lifetime_days", "notes"):
                    entry[k] = entry[k] or getattr(info, k)
    return out


async def keys_report(registry, secrets, store, now: datetime | None = None) -> list[dict]:
    """Estado de cada key requerida. Anota la huella y la primera vez que se vio (para `lifetime_days`)."""
    now = now or datetime.now(UTC)
    report = []
    for name, info in sorted(required_keys(registry).items()):
        value = secrets.get(name)
        state = await store.kv_get(KV_PREFIX + name) or {}
        if value:
            fp = fingerprint(value)
            if state.get("fingerprint") != fp:        # key nueva o renovada: la fecha manual ya no vale
                state = {"fingerprint": fp, "first_seen": _iso(now), "manual_expiry": None}
                await store.kv_set(KV_PREFIX + name, state)
        status = key_status(value, now=now, manual_expiry=state.get("manual_expiry"),
                            first_seen=state.get("first_seen"), lifetime_days=info["lifetime_days"])
        report.append({**info, **status, "present": bool(value), "first_seen": state.get("first_seen")})
    return report


async def set_manual_expiry(store, secrets, name: str, expires_at: str | None) -> None:
    value = secrets.get(name)
    if not value:
        raise LookupError(f"no hay key {name}")
    state = await store.kv_get(KV_PREFIX + name) or {}
    state.update({"fingerprint": fingerprint(value), "manual_expiry": expires_at})
    state.setdefault("first_seen", _iso(datetime.now(UTC)))
    await store.kv_set(KV_PREFIX + name, state)


LEVELS = {"warn": ("minor", "yellow"), "urgent": ("moderate", "orange"), "expired": ("severe", "red")}


def key_alerts(report: list[dict], now: datetime) -> list:
    """Avisos de mantenimiento para las keys que caducan pronto o ya caducaron."""
    from .store.models import Alert
    out = []
    for k in report:
        if k["status"] not in LEVELS:
            continue
        severity, level = LEVELS[k["status"]]
        label = k["label"] or k["name"]
        day = k["expires_at"][:10]
        if k["status"] == "expired":
            headline = f"La key de {label} caducó el {day}"
        else:
            headline = f"La key de {label} caduca el {day} (quedan {max(0, k['days_left']):.0f} días)"
        note = " (fecha estimada: cuéntala desde que la guardaste)" if k["expiry_source"] == "estimated" else ""
        where = f" en {k['renew_url']}" if k["renew_url"] else ""
        steps = f"Pide una nueva{where} y guárdala en secrets/{k['name']}. No hace falta reiniciar."
        expires = k["expires_at"] if k["status"] != "expired" else _iso(now + timedelta(days=7))
        out.append(Alert(SOURCE, f"{k['name']}:{k['status']}:{day}", "Mantenimiento: API key", severity,
                         _iso(now), expires, level=level, hazard="maintenance", headline=headline + note,
                         description=f"Plugins afectados: {', '.join(k['plugins'])}.", instruction=steps,
                         language="es", sender="Otea", web=k["renew_url"],
                         properties={"derived": True, "maintenance": True, "key": k["name"]}))
    return out


class KeysWatch:
    """Tarea `core.keys`: avisos de caducidad y retirada de los que ya no aplican."""

    def __init__(self, registry, store) -> None:
        self.registry, self.store = registry, store

    async def __call__(self) -> dict:
        now = datetime.now(UTC)
        report = await keys_report(self.registry, self.registry.secrets, self.store, now)
        alerts = key_alerts(report, now)
        if alerts:
            await self.store.upsert_alerts(alerts)
            for a in alerts:
                log.warning("%s", a.headline)
        await self.store.supersede_alerts(SOURCE, keep=[a.external_id for a in alerts])
        return {k["name"]: k["status"] for k in report}
