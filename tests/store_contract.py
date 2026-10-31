"""Suite de contrato del almacén.

Cualquier implementación de `dash_core.store.Store` debe pasarla tal cual: la ejecuta
tests/test_store_contract.py con la fixture `store` parametrizada por backend. Aquí no se importa
ninguna implementación concreta ni se toca SQL.
"""

from dash_core.store import Event, Forecast, IngestResult, Observation, SeriesPoint, TrackPoint


async def test_locations_crud(store):
    loc = await store.add_location(name="Valencia", lat=39.4739, lon=-0.3797, timezone="Europe/Madrid")
    assert loc["site_key"] == "c:39.47,-0.38"
    await store.update_location(loc["id"], elevation_m=15.0, bogus="x")
    got = await store.get_location(loc["id"])
    assert got["elevation_m"] == 15.0 and got["timezone"] == "Europe/Madrid"
    assert [x["id"] for x in await store.list_locations()] == [loc["id"]]
    assert loc["extra"] == {} and loc["sort_order"] == 0 and loc["created_at"].endswith("Z")
    assert got["extra"] == {} and (await store.list_locations())[0]["extra"] == {}
    assert await store.delete_location(loc["id"]) is True
    assert await store.get_location(loc["id"]) is None


async def test_observations_idempotent_and_aggregation(store):
    rows = [Observation("om", "reanalysis", "c:1.00,1.00", "t2m", f"2026-01-0{d}T{h:02d}:00:00Z", float(h))
            for d in (1, 2) for h in range(24)]
    first = await store.upsert_observations(rows)
    again = await store.upsert_observations(rows)
    assert (first.accepted, again.accepted, again.duplicates) == (48, 0, 48)
    nulls = await store.upsert_observations([Observation("om", "reanalysis", "c:1.00,1.00", "t2m",
                                                         "2026-01-03T00:00:00Z", None)])
    assert nulls.rejected == 1
    daily = await store.series("c:1.00,1.00", "t2m", agg="day", stat="max")
    assert daily == [{"t": "2026-01-01T00:00:00Z", "v": 23.0, "n": 24},
                     {"t": "2026-01-02T00:00:00Z", "v": 23.0, "n": 24}]
    raw = await store.series("c:1.00,1.00", "t2m", start="2026-01-02T22:00:00Z")
    assert [r["v"] for r in raw] == [22.0, 23.0]
    top = await store.top_values("c:1.00,1.00", "t2m", limit=1)
    assert top[0]["v"] == 23.0


async def test_forecast_issues_dedupe_latest_and_evolution(store):
    def issue(issued, value):
        return [Forecast("om", "ifs", "c:1.00,1.00", "t2m", "hourly", issued, f"2026-01-01T{h:02d}:00:00Z", value + h)
                for h in range(3)]
    r1 = await store.upsert_forecast_issue(issue("2025-12-31T00:00:00Z", 10.0))
    r_same = await store.upsert_forecast_issue(issue("2025-12-31T01:00:00Z", 10.0))
    r2 = await store.upsert_forecast_issue(issue("2025-12-31T06:00:00Z", 12.0))
    assert (r1.accepted, r_same.duplicates, r2.accepted) == (3, 3, 3)
    latest = await store.latest_forecast("c:1.00,1.00", ["t2m"])
    assert latest["ifs"]["issued_at"] == "2025-12-31T06:00:00Z"
    assert latest["ifs"]["series"]["t2m"][0] == ["2026-01-01T00:00:00Z", 12.0]
    evo = await store.forecast_evolution("c:1.00,1.00", "t2m", "2026-01-01T02:00:00Z")
    assert [(e["issued_at"], e["value"]) for e in evo] == [("2025-12-31T00:00:00Z", 12.0),
                                                           ("2025-12-31T06:00:00Z", 14.0)]


async def test_events_upsert_near_and_timeline(store):
    evs = [Event("usgs", "a", "earthquake", "2026-10-01T10:00:00Z", lat=39.5, lon=-0.4, magnitude=3.1),
           Event("usgs", "b", "earthquake", "2026-10-02T10:00:00Z", lat=28.1, lon=-15.4, magnitude=4.0),
           Event("eonet", "c", "fire", "2026-10-02T11:00:00Z", lat=40.0, lon=-3.0, properties={"x": 1})]
    first = await store.upsert_events(evs)
    evs[0].magnitude = 3.3
    second = await store.upsert_events(evs)
    assert (first.accepted, second.accepted, second.duplicates) == (3, 0, 3)
    near = await store.query_events(near=(39.47, -0.38, 100))
    assert [e["external_id"] for e in near] == ["a"] and near[0]["magnitude"] == 3.3
    assert near[0]["distance_km"] < 10
    assert len(await store.query_events(types=["earthquake"], min_magnitude=3.5)) == 1
    timeline = await store.events_timeline(bucket="day")
    assert {(t["t"][:10], t["type"], t["n"]) for t in timeline} == {
        ("2026-10-01", "earthquake", 1), ("2026-10-02", "earthquake", 1), ("2026-10-02", "fire", 1)}
    assert (await store.query_events(sources=["eonet"]))[0]["properties"] == {"x": 1}


async def test_series_tracks_snapshots_kv_runs(store):
    await store.upsert_series([SeriesPoint("swpc", "kp", f"2026-10-01T{h:02d}:00:00Z", float(h)) for h in range(6)])
    agg = await store.scalar_series("kp", agg="day", stat="max")
    assert agg[0]["v"] == 5.0
    await store.add_track_points([TrackPoint("aircraft", "abc", "2026-10-01T00:00:00Z", 40.0, -3.0, "t")],
                                 {("aircraft", "abc"): {"label": "IBE1", "source": "t",
                                                        "properties": {"type": "A320"}}})
    assert (await store.get_track("aircraft", "abc"))["properties"]["type"] == "A320"
    assert len(await store.trail("aircraft", "abc")) == 1
    await store.put_snapshot("x", "k", {"a": 1}, ttl_s=60)
    assert (await store.get_snapshot("x", "k"))["data"] == {"a": 1}
    await store.put_snapshot("x", "old", [1], ttl_s=-10)
    assert await store.get_snapshot("x", "old") is None
    assert (await store.get_snapshot("x", "old", allow_expired=True))["data"] == [1]
    await store.kv_set("k", {"v": 2})
    assert await store.kv_get("k") == {"v": 2}
    run = await store.start_run("swpc", "kp")
    await store.finish_run(run, IngestResult(read=6, accepted=6), calls=1)
    summary = await store.source_summary()
    assert summary[0]["source"] == "swpc" and summary[0]["last_status"] == "success"


async def test_latest_forecast_skips_models_without_requested_variables(store):
    await store.upsert_forecast_issue([Forecast("om", "ifs", "c:1.00,1.00", "t2m", "hourly", "2026-01-01T00:00:00Z",
                                                "2026-01-01T01:00:00Z", 5.0)])
    await store.upsert_forecast_issue([Forecast("om", "cams", "c:1.00,1.00", "pm2_5", "hourly", "2026-01-01T00:00:00Z",
                                                "2026-01-01T01:00:00Z", 9.0)])
    assert list(await store.latest_forecast("c:1.00,1.00", ["t2m"])) == ["ifs"]
    assert list(await store.latest_forecast("c:1.00,1.00", ["pm2_5"])) == ["cams"]


async def test_api_keys_lifecycle(store):
    key = await store.add_api_key(name="movil", token_hash="h" * 64, scopes=["read:weather", "read:weather", "stream"])
    assert key["scopes"] == ["read:weather", "stream"] and key["revoked"] is False
    assert "token_hash" not in key and key["last_used_at"] is None
    found = await store.find_api_key("h" * 64)
    assert found["id"] == key["id"] and "token_hash" not in found
    assert await store.find_api_key("x" * 64) is None
    await store.touch_api_key(key["id"])
    assert (await store.list_api_keys())[0]["last_used_at"] is not None
    assert await store.revoke_api_key(key["id"]) is True
    assert await store.revoke_api_key(key["id"]) is False
    assert (await store.find_api_key("h" * 64))["revoked"] is True


async def test_changes_cursor_never_loses_or_repeats(store):
    evs = [Event("usgs", f"e{i:02d}", "earthquake", f"2026-10-01T{i:02d}:00:00Z", lat=1, lon=1) for i in range(7)]
    await store.upsert_events(evs)
    seen, cursor, more = [], None, True
    while more:
        rows, cursor, more = await store.changes("events", after=cursor, limit=3)
        seen += [r["external_id"] for r in rows]
    assert seen == [f"e{i:02d}" for i in range(7)]
    rows, again, more = await store.changes("events", after=cursor, limit=3)
    assert rows == [] and again == cursor and not more              # nada nuevo: mismo cursor

    evs[3].magnitude = 5.0                                         # un cambio real reaparece
    res = await store.upsert_events(evs)
    assert (res.accepted, res.updated) == (0, 1)
    assert [c["op"] for c in res.changes] == ["updated"]
    unchanged = await store.upsert_events(evs)                      # sin cambios: nada que sincronizar
    assert unchanged.updated == 0 and unchanged.changes == []
    rows, cursor, _ = await store.changes("events", after=cursor)
    assert [r["external_id"] for r in rows] == ["e03"] and rows[0]["magnitude"] == 5.0

    await store.upsert_observations([Observation("om", "reanalysis", "c:1.00,1.00", "t2m",
                                                 "2026-01-01T00:00:00Z", 1.0),
                                     Observation("om", "reanalysis", "c:2.00,2.00", "t2m",
                                                 "2026-01-01T00:00:00Z", 2.0)])
    obs, _, _ = await store.changes("observations", key="c:2.00,2.00")
    assert [o["value"] for o in obs] == [2.0]

    first = await store.upsert_series([SeriesPoint("swpc", "kp", "2026-10-01T00:00:00Z", 3.0)])
    same = await store.upsert_series([SeriesPoint("swpc", "kp", "2026-10-01T00:00:00Z", 3.0)])
    assert (first.accepted, same.accepted, same.duplicates) == (1, 0, 1)
    pts, _, _ = await store.changes("series", key="kp")
    assert [p["value"] for p in pts] == [3.0]


async def test_prune_removes_only_older_rows(store):
    import pytest

    obs = [Observation("om", "observed", "c:1.00,1.00", "t2m", f"2026-0{m}-01T00:00:00Z", 1.0) for m in (1, 2, 3)]
    await store.upsert_observations(obs)
    assert await store.prune("observations", "2026-02-15T00:00:00Z") == 2
    assert [p["t"] for p in await store.series("c:1.00,1.00", "t2m")] == ["2026-03-01T00:00:00Z"]
    await store.add_track_points([TrackPoint("aircraft", "old", "2026-01-01T00:00:00Z", 40.0, -3.0, "t"),
                                  TrackPoint("aircraft", "new", "2026-03-01T00:00:00Z", 40.0, -3.0, "t")],
                                 {("aircraft", o): {"label": o, "source": "t"} for o in ("old", "new")})
    assert await store.get_track("aircraft", "old") is not None
    assert await store.prune("track_points", "2026-02-01T00:00:00Z") == 1
    assert await store.get_track("aircraft", "old") is None          # sin puntos: el objeto también se va
    assert await store.get_track("aircraft", "new") is not None
    await store.upsert_events([Event("usgs", "e1", "earthquake", "2026-01-01T00:00:00Z", lat=1, lon=1),
                               Event("usgs", "e2", "earthquake", "2026-01-01T00:00:00Z", lat=1, lon=1,
                                     updated_at="2026-03-01T00:00:00Z")])
    assert await store.prune("events", "2026-02-01T00:00:00Z") == 1     # e2 sigue vivo (se actualizó después)
    assert [e["external_id"] for e in await store.query_events()] == ["e2"]
    assert await store.prune("series_points", "2000-01-01T00:00:00Z") == 0
    with pytest.raises(ValueError):
        await store.prune("api_keys", "2030-01-01T00:00:00Z")


async def test_alerts_upsert_query_supersede_and_changes(store):
    from dash_core.store import Alert

    def alert(i, severity, level, *, expires="2099-01-01T00:00:00Z", headline="h", geocode="ES072"):
        return Alert("ma", f"id{i}", "Aviso", severity, "2026-10-20T00:00:00Z", expires,
                     onset=f"2026-10-2{i}T00:00:00Z",
                     level=level, hazard="rain", headline=headline,
                     areas=[{"name": "Poniente", "geocodes": {"EMMA_ID": geocode}}])
    first = await store.upsert_alerts([alert(1, "moderate", "yellow"), alert(2, "severe", "orange", geocode="ES083"),
                                       alert(3, "minor", "green", expires="2000-01-01T00:00:00Z")])
    assert (first.accepted, first.updated) == (3, 0) and {c["op"] for c in first.changes} == {"created"}
    again = await store.upsert_alerts([alert(1, "moderate", "yellow", headline="nuevo")])
    assert (again.accepted, again.updated, again.duplicates) == (0, 1, 1)
    active = await store.query_alerts()
    assert [a["external_id"] for a in active] == ["id2", "id1"]          # más grave primero; caducado fuera
    assert active[1]["headline"] == "nuevo" and active[0]["areas"][0]["geocodes"] == {"EMMA_ID": "ES083"}
    assert [a["external_id"] for a in await store.query_alerts(min_severity="severe")] == ["id2"]
    assert [a["external_id"] for a in await store.query_alerts(geocode="ES072")] == ["id1"]
    assert len(await store.query_alerts(include_inactive=True)) == 3
    rows, cursor, more = await store.changes("alerts")
    assert {r["external_id"] for r in rows} == {"id1", "id2", "id3"} and not more
    assert await store.supersede_alerts("ma", keep=["id2"]) == 1          # id1 ya no está en el feed
    assert [a["external_id"] for a in await store.query_alerts()] == ["id2"]
    rows, _, _ = await store.changes("alerts", after=cursor)
    assert [(r["external_id"], r["status"]) for r in rows] == [("id1", "superseded")]
    assert await store.prune("alerts", "2001-01-01T00:00:00Z") == 1


async def test_copy_between_stores_roundtrip(store, copy_target):
    """export_rows/import_rows: copia completa a otro almacén vacío (`copy_target`), idempotente
    y por lotes."""
    import pytest

    from dash_core.store import Alert
    from dash_core.store.base import COPY_TABLES
    from dash_core.store.copy import copy_store

    await store.add_location(name="Valencia", lat=39.4739, lon=-0.3797, timezone="Europe/Madrid")
    await store.upsert_observations([Observation("om", "reanalysis", "c:1.00,1.00", "t2m",
                                                 f"2026-01-01T{h:02d}:00:00Z", float(h)) for h in range(7)])
    await store.upsert_events([Event("usgs", "a", "earthquake", "2026-10-01T10:00:00Z", lat=39.5, lon=-0.4,
                                     properties={"mag_type": "ml"})])
    await store.upsert_alerts([Alert("ma", "x", "Aviso", "moderate", "2026-10-20T00:00:00Z", "2099-01-01T00:00:00Z",
                                     areas=[{"name": "Poniente", "geocodes": {"EMMA_ID": "ES072"}}])])
    await store.add_track_points([TrackPoint("aircraft", "abc", "2026-10-01T00:00:00Z", 40.0, -3.0, "t")],
                                 {("aircraft", "abc"): {"label": "IBE1", "source": "t", "properties": {"t": 1}}})
    await store.put_snapshot("x", "k", {"a": 1}, ttl_s=60)
    await store.kv_set("plugin:state", {"daily_until": "2026-10-01"})
    await store.add_api_key(name="app", token_hash="h" * 64, scopes=["read:*"])
    run = await store.start_run("swpc", "kp")
    await store.finish_run(run, IngestResult(read=1, accepted=1))

    other = copy_target
    seen = []
    report = await copy_store(store, other, batch=3, progress=lambda t, n, total: seen.append((t, n, total)))
    assert report.ok and report.tables["observations"] == {"source": 7, "copied": 7, "target": 7}
    assert ("observations", 3, 7) in seen                               # por lotes
    assert report.tables["kv"]["source"] == 1                           # sin schema_version
    for table in COPY_TABLES:
        assert await other.export_rows(table, limit=100) == await store.export_rows(table, limit=100), table
    again = await copy_store(other, store)                              # de vuelta: upsert, sin duplicar
    assert again.ok and all(t["target"] == t["source"] for t in again.tables.values())
    assert (await other.get_location((await store.list_locations())[0]["id"]))["extra"] == {}
    assert (await other.kv_get("plugin:state")) == {"daily_until": "2026-10-01"}
    new_run = await other.start_run("swpc", "kp")                       # la secuencia sigue tras el copiado
    assert new_run > run
    with pytest.raises(ValueError):
        await store.export_rows("sqlite_master")
