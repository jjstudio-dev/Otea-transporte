"""E3: frescura, conectividad, bus, ingesta y ETag."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from dash_core.auth import hash_token
from dash_core.bus import InProcessBus, RedisStreamsBus
from dash_core.connectivity import ConnectivityMonitor
from dash_core.envelope import envelope
from dash_core.freshness import FreshnessPolicy, Ttl, evaluate, warnings_for
from dash_core.plugins.base import TaskSpec
from dash_core.scheduler import InProcessScheduler
from dash_core.schemas import SCHEMAS
from dash_core.testing import make_app, make_ctx

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)


# ------------------------------------------------------------------ frescura
def test_freshness_statuses_and_policy(make_settings):
    from dash_core.testing import make_registry
    policy = make_registry(make_settings()).freshness_policy()
    assert policy.ttl("usgs-eq", "day_m25") == Ttl(600, 1800)            # schedule */5 -> 2 y 6 intervalos
    assert policy.ttl("open-meteo", "current") == Ttl(900, 3600)         # declarado en plugin.yaml
    assert policy.ttl("adsb.lol", "positions") == Ttl(900, 3600)          # clave fuente/producto
    summary = [
        {"source": "open-meteo", "product": "current", "last_success_at": "2026-10-20T11:50:00Z"},
        {"source": "open-meteo", "product": "forecast", "last_success_at": "2026-10-20T05:00:00Z"},
        {"source": "usgs-eq", "product": "day_m25", "last_success_at": "2026-10-20T11:40:00Z"},
        {"source": "gdacs", "product": "tc", "last_success_at": None},
    ]
    f = evaluate(summary, policy, ["open-meteo", "usgs-eq", "gdacs", "nadie"], now=NOW)
    assert (f["open-meteo"].status, f["open-meteo"].age_s, f["open-meteo"].stale) == ("fresh", 600, False)
    assert f["usgs-eq"].status == "stale" and f["gdacs"].status == "unknown" and f["nadie"].status == "unknown"
    assert evaluate(summary, policy, ["open-meteo"], product="forecast", now=NOW)["open-meteo"].status == "expired"
    assert any("usgs-eq" in w for w in warnings_for(f))


def test_routes_report_real_freshness(full_app):
    with TestClient(full_app) as client:
        tasks = {t.name: t for t in full_app.state.registry.tasks()}
        client.portal.call(tasks["usgs-eq.day_m25"].fn)
        meta = client.get("/v1/events", params={"sources": "usgs-eq"}).json()["meta"]
        assert meta["freshness"]["usgs-eq"]["status"] == "fresh" and meta["freshness"]["usgs-eq"]["age_s"] < 60
        assert meta["warnings"] == []
        never = client.get("/v1/events", params={"sources": "eonet"}).json()["meta"]
        assert never["freshness"]["eonet"]["status"] == "unknown" and never["warnings"]


# ------------------------------------------------------------------ conectividad
def _transport(status_by_host: dict[str, int | Exception]):
    def handler(request):
        outcome = status_by_host[request.url.host]
        if isinstance(outcome, Exception):
            raise outcome
        return httpx.Response(outcome)
    return httpx.MockTransport(handler)


@pytest.mark.parametrize("outcomes,expected", [
    ({"a.test": 204, "b.test": 200}, "online"),
    ({"a.test": 204, "b.test": httpx.ConnectError("x")}, "degraded"),
    ({"a.test": httpx.ConnectError("x"), "b.test": httpx.ReadTimeout("x")}, "offline"),
])
async def test_connectivity_states(outcomes, expected):
    changes = []
    m = ConnectivityMonitor(["https://a.test/", "https://b.test/"], transport=_transport(outcomes),
                            on_change=lambda a, b: changes.append((a, b)))
    assert await m.check() == expected
    assert changes == ([] if expected == "online" else [("online", expected)])
    assert m.snapshot()["state"] == expected
    await m.stop()


async def test_scheduler_skips_internet_tasks_when_offline():
    ran = []

    async def job():
        ran.append(1)
    tasks = [TaskSpec("p.net", job, None), TaskSpec("p.lan", job, None, network="lan")]
    sched = InProcessScheduler(tasks, skip=lambda t: "offline" if t.network == "internet" else None)
    sched.trigger("p.net")
    sched.trigger("p.lan")
    await asyncio.gather(*sched._running.values())
    assert ran == [1] and sched.last_runs["p.net"]["skipped"] == "offline" and "skipped" not in sched.last_runs["p.lan"]


def test_envelope_reports_current_connectivity(make_settings):
    app = make_app(make_settings())
    app.state.connectivity.state = "offline"
    with TestClient(app) as client:
        assert client.get("/v1/plugins").json()["meta"]["connectivity"] == "offline"
        assert client.get("/v1/ready").json()["data"]["checks"]["connectivity"]["state"] == "offline"
    assert envelope(None)["meta"]["connectivity"] == "online"


# ------------------------------------------------------------------ bus
async def test_bus_wildcards_and_failures_are_isolated():
    bus, got = InProcessBus(), []

    async def ok(p):
        got.append(p)

    async def boom(p):
        raise RuntimeError("x")
    bus.subscribe("events.*", ok)
    bus.subscribe("events.earthquake.created", boom)
    bus.subscribe("*", ok)
    bus.publish("events.earthquake.created", 1)
    bus.publish("ingest.finished", 2)
    await bus.drain()
    assert sorted(got) == [1, 1, 2]
    bus.unsubscribe("*", ok)
    bus.publish("x", 3)
    await bus.drain()
    assert 3 not in got


async def test_ingest_publishes_new_and_changed_rows(tmp_path):
    ctx = make_ctx(ROOT / "plugins" / "usgs_eq", tmp_path)
    seen = []

    async def record(payload):
        seen.append(payload)
    for topic in ("ingest.finished", "events.*"):
        ctx.bus.subscribe(topic, record)
    from dash_core.sdk import Event
    evs = [Event("usgs-eq", "a", "earthquake", "2026-10-01T00:00:00Z", lat=1, lon=1)]
    for _ in range(2):  # la segunda vez no hay nada nuevo: solo ingest.finished
        async with ctx.ingest("usgs-eq", "test") as run:
            run.add(await ctx.store.upsert_events(evs))
        await ctx.bus.drain()
    created = [p for p in seen if p.get("type") == "earthquake"]
    assert len(created) == 1 and created[0]["items"] == [{"source": "usgs-eq", "external_id": "a"}]
    assert [p["accepted"] for p in seen if "product" in p] == [1, 0]
    await ctx.http.aclose()
    ctx.store.close()


class FakeRedis:
    """Lo mínimo de redis.asyncio que usa RedisStreamsBus (xadd/xread)."""

    def __init__(self):
        self.streams: dict[str, list] = {}

    async def xadd(self, name, fields, maxlen=None, approximate=True):
        entries = self.streams.setdefault(name, [])
        entry_id = f"{len(entries) + 1}-0"
        entries.append((entry_id, {k.encode(): v.encode() for k, v in fields.items()}))
        return entry_id

    async def xread(self, streams, block=None, count=None):
        out = []
        for name, last in streams.items():
            entries = self.streams.get(name, [])
            start = 0 if last == "0" else len(entries) if last == "$" else int(last.split("-")[0])
            if entries[start:]:
                out.append((name.encode(), entries[start:]))
        return out


async def test_redis_streams_bus_crosses_processes():
    redis = FakeRedis()
    worker, api = RedisStreamsBus(redis, origin="worker"), RedisStreamsBus(redis, origin="api")
    got, wild = [], []

    async def on(p):
        got.append(p)

    async def on_events(p):
        wild.append(p)
    api.subscribe("ingest.finished", on)
    api.subscribe("events.*", on_events)
    api._last_id = "0"
    worker.publish("ingest.finished", {"source": "x"})
    worker.publish("events.earthquake.created", {"source": "y"})
    await worker.drain()
    await api._read_once()
    await api.drain()
    assert got == [{"source": "x"}] and wild == [{"source": "y"}]
    first = json.loads(redis.streams["dt:bus"][0][1][b"data"])
    assert first["origin"] == "worker" and first["topic"] == "ingest.finished"
    api.publish("ingest.finished", {"source": "z"})   # lo propio no se entrega dos veces
    await api.drain()
    await api._read_once()
    await api.drain()
    assert got == [{"source": "x"}, {"source": "z"}]


def test_make_bus_picks_backend(make_settings):
    from dash_core.bus import make_bus
    assert type(make_bus(make_settings())) is InProcessBus
    assert isinstance(make_bus(make_settings(scheduler="arq")), RedisStreamsBus)   # sin conectar todavía
    assert type(make_bus(make_settings(scheduler="arq", bus="inprocess"))) is InProcessBus
    with pytest.raises(ValueError):
        make_bus(make_settings(bus="kafka"))


# ------------------------------------------------------------------ /v1/ingest
@pytest.fixture
def ingest_client(make_settings):
    app = make_app(make_settings(auth="on"))
    with TestClient(app) as client:
        store = app.state.store
        for name, scopes in (("sdr", ["ingest:position"]), ("todo", ["ingest:*", "read:*"])):
            client.portal.call(lambda n=name, s=scopes: store.add_api_key(name=n, token_hash=hash_token(f"dt_{n}"),
                                                                          scopes=s))
        yield client, app


def test_ingest_positions_and_events(ingest_client):
    client, app = ingest_client
    sdr = {"Authorization": "Bearer dt_sdr"}
    body = {"items": [
        {"source": "readsb-local", "object_type": "aircraft", "object_id": "34510b", "at": "2026-10-20T12:00:00+02:00",
         "lat": 40.4, "lon": -3.6, "alt_m": 3000, "label": "IBE123"},
        {"source": "readsb-local", "object_type": "aircraft", "object_id": "34510b", "at": "2026-10-20T10:00:10Z",
         "lat": 40.5, "lon": -3.6},
        {"source": "readsb-local", "object_type": "aircraft", "object_id": "x", "at": "ayer", "lat": 99, "lon": 0},
    ]}
    r = client.post("/v1/ingest/position", json=body, headers=sdr)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert (data["accepted"], data["rejected"]) == (2, 1) and data["errors"][0]["index"] == 2
    trail = client.get("/v1/tracks/aircraft/34510b", params={"hours": 24 * 365},
                       headers={"Authorization": "Bearer dt_todo"}).json()["data"]
    assert trail["track"]["label"] == "IBE123" and trail["trail"][0]["at"] == "2026-10-20T10:00:00Z"

    assert client.post("/v1/ingest/event", json={"items": [{"source": "x", "external_id": "1", "type": "fire",
                                                            "started_at": "2026-10-20T10:00:00Z"}]},
                       headers=sdr).status_code == 403
    ev = client.post("/v1/ingest/event", json={"items": [{"source": "estacion", "external_id": "1", "type": "fire",
                                                          "started_at": "2026-10-20T10:00:00Z", "lat": 40, "lon": -3}]},
                     headers={"Authorization": "Bearer dt_todo"})
    assert ev.json()["data"]["accepted"] == 1
    runs = client.get("/v1/sources", headers={"Authorization": "Bearer dt_todo"}).json()["data"]["summary"]
    assert {(r["source"], r["product"]) for r in runs} >= {("readsb-local", "ingest:position"),
                                                            ("estacion", "ingest:event")}
    assert client.post("/v1/ingest/nada", json={"items": [{}]}, headers=sdr).status_code == 404
    bad = client.post("/v1/ingest/position", json={"items": [{"source": "x"}]}, headers=sdr)
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "INVALID_PARAMETER"
    assert client.post("/v1/ingest/position", json={"items": [{}]}).status_code == 401


def test_published_json_schemas_match_code():
    import importlib.util
    spec = importlib.util.spec_from_file_location("gen_schemas", ROOT / "tools" / "gen_schemas.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    for name in SCHEMAS:
        path = ROOT / "packages" / "schemas" / f"{name}.schema.json"
        assert path.read_text(encoding="utf-8") == gen.render(name), f"regenera con python tasks.py schemas ({name})"


# ------------------------------------------------------------------ ETag
def test_etag_and_304(make_settings):
    app = make_app(make_settings())
    with TestClient(app) as client:
        first = client.get("/v1/plugins")
        etag = first.headers["etag"]
        assert etag.startswith('W/"') and first.headers["cache-control"] == "private, no-cache"
        again = client.get("/v1/plugins", headers={"If-None-Match": etag})
        assert again.status_code == 304 and again.content == b""
        assert client.get("/v1/plugins").headers["etag"] == etag      # generated_at no cambia el ETag


def test_freshness_policy_from_manifest_rejects_nothing_unknown():
    p = FreshnessPolicy()
    assert p.ttl("x", "y") == Ttl(3600, 21600)
