# Catálogo de temas del bus

Los plugins se suscriben con `ctx.subscribe(tema, handler)`. Los temas admiten comodines (`events.*`, `series.*.appended`, `*`). La carga útil es un `dict` serializable a JSON.

| Tema | Quién publica | Carga útil |
|---|---|---|
| `location.created` · `location.deleted` | Core (rutas `/v1/locations`) | La ubicación (`id`, `name`, `lat`, `lon`, `site_key`, …) |
| `ingest.finished` | Core, al cerrar `ctx.ingest(...)` o `/v1/ingest` | `source`, `product`, `status`, `read`, `accepted`, `updated`, `duplicates`, `rejected` |
| `events.<type>.created` · `events.<type>.updated` | Core, al guardar eventos nuevos o con cambios reales | `source`, `type`, `items: [{source, external_id}]` |
| `series.<series_key>.appended` | Core, al guardar puntos nuevos o con otro valor | `source`, `series_key`, `region`, `count` |
| `tracks.updated` | Core, al guardar posiciones nuevas | `source`, `object_type`, `count` |
| `connectivity.changed` | Core (`ConnectivityMonitor`) | `from`, `to` (`online` \| `degraded` \| `offline`) |
| `alerts.created` · `alerts.updated` | Core, al guardar avisos CAP nuevos o con cambios. Los retirados del feed solo cambian de estado (se ven en `/sync`) | `source`, `items: [{source, external_id, severity, level, hazard}]` |
| `disk.state_changed` | Core (tarea `core.disk_watch`) | `from`, `to` (`ok` \| `warn` \| `act` \| `critical`), `used_ratio` |

**Reservados** para etapas siguientes:
- `storms.updated`: C-GRID/nowcast.
- `location.updated`.

**Reglas:**
- Un handler que falla se registra en el log y no afecta a los demás.
- No se publica nada si la ingesta falla: solo `ingest_runs` registra el error.
- Los temas `events.*`, `alerts.*`, `series.*`, `tracks.updated` y `ingest.finished` alimentan `WS /v1/x/app-api/stream`.
- Con el worker arq separado (`DT_SCHEDULER=arq`, `DT_BUS=auto`), el bus es `RedisStreamsBus`: todo va al stream de Redis `dt:bus`, con el tema dentro del mensaje. Así el worker publica y la API entrega, comodines incluidos.
- Añadir un tema sube el *minor* de `core_api`; cambiar o quitar uno, el *major*.
