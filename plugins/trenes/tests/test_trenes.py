from datetime import date
from pathlib import Path

import httpx

from conftest import fixture_json
from dash_core.sdk import iso  # noqa: E402
from dash_core.testing import ReplayTransport, make_ctx
from dt_plugins import trenes
from dt_plugins.trenes.gtfs import parse_static
from dt_plugins.trenes.normalize import (
    build_trains,
    cercanias_line,
    parse_positions,
    parse_trip_updates,
    percentile,
)
from dt_plugins.trenes.pb import ProtobufError, decode_feed

PLUGIN_DIR = Path(trenes.__file__).parent
TODAY = date(2026, 10, 28)


def _static():
    cer = parse_static((PLUGIN_DIR / "fixtures/static_cercanias.zip").read_bytes(), with_trips=False, today=TODAY)
    ld = parse_static((PLUGIN_DIR / "fixtures/static_ld.zip").read_bytes(), with_trips=True, today=TODAY)
    return {"stops": {**cer["stops"], **ld["stops"]}, "trips": ld["trips"]}


def test_cercanias_line_from_trip_id():
    assert cercanias_line("3099X35713C5") == "C5"
    assert cercanias_line("3099X23432T1") == "T1"
    assert cercanias_line("3099X36711C4a") == "C4a"
    assert cercanias_line("0019012026-10-28") is None and cercanias_line(None) is None


def test_parse_positions_real_cercanias():
    pos = parse_positions(fixture_json("trenes/fixtures/vehicle_positions.json"), "cercanias")
    assert len(pos) == 40
    assert all(p["id"].startswith("cer:") and p["updated_at"].endswith("Z") for p in pos)
    assert {p["status"] for p in pos} <= {"stopped", "arriving", "moving"}


def test_ld_positions_without_timestamp_use_feed_time():
    pos = parse_positions(fixture_json("trenes/fixtures/vehicle_positions_LD.json"), "larga_distancia")
    assert pos and all(p["id"].startswith("ld:") and p["updated_at"] for p in pos)


def test_trip_updates_keep_unknown_and_cancelled():
    delays = parse_trip_updates(fixture_json("trenes/fixtures/trip_updates.json"))
    cancelled = [d for d in delays.values() if d["cancelled"]]
    assert cancelled and all(d["delay_s"] is None for d in cancelled)        # null, no 0 inventado
    assert any(d["delay_s"] and d["delay_s"] > 0 for d in delays.values())
    assert any(d["delay_s"] == 0 for d in delays.values())                    # el cero es un dato válido


def test_build_trains_names_and_ld_service():
    static = _static()
    cer = build_trains(parse_positions(fixture_json("trenes/fixtures/vehicle_positions.json"), "cercanias"),
                       parse_trip_updates(fixture_json("trenes/fixtures/trip_updates.json")), static)
    assert any(t["line"] and t["stop_name"] for t in cer)
    ld = build_trains(parse_positions(fixture_json("trenes/fixtures/vehicle_positions_LD.json"), "larga_distancia"),
                      parse_trip_updates(fixture_json("trenes/fixtures/trip_updates_LD.json")), static)
    assert any(t["line"] and t["commercial_number"] for t in ld)             # p. ej. ALVIA / 00190


def test_build_trains_degrades_without_static():
    pos = parse_positions(fixture_json("trenes/fixtures/vehicle_positions.json"), "cercanias")
    trains = build_trains(pos, {}, {})
    assert len(trains) == len(pos) and all(t["stop_name"] is None and t["delay_s"] is None for t in trains)


def test_static_trips_filtered_by_date_window():
    far = parse_static((PLUGIN_DIR / "fixtures/static_ld.zip").read_bytes(), with_trips=True, today=date(2027, 6, 1))
    assert far["trips"] == {} and far["stops"]


def test_percentile():
    assert percentile([], 0.9) is None
    assert percentile([0, 0, 0, 600], 0.5) == 0.0
    assert percentile(list(range(0, 101)), 0.9) == 90.0


async def test_poll_stores_trains_series_and_router(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = trenes.create_plugin()
    plugin.register(ctx)
    await plugin.refresh_static()
    await plugin.poll()
    data = ctx.cache.get(trenes.CACHE_KEY)
    assert {t["product"] for t in data["items"]} == {"cercanias", "larga_distancia", "fgc"} and not data["errors"]
    assert any(t["stop_name"] for t in data["items"])                          # el estático llegó antes del sondeo
    assert await ctx.store.scalar_series("trains.count", region="es-cercanias")
    assert await ctx.store.scalar_series("trains.cancelled", region="es-larga-distancia")
    runs = await ctx.store.recent_runs(limit=5)
    assert {r["product"] for r in runs} == {"positions", "static"}
    await ctx.http.aclose()
    ctx.store.close()


async def test_poll_keeps_previous_trains_when_a_product_fails(tmp_path):
    replay = ReplayTransport([PLUGIN_DIR.parent])
    state = {"fail": False}

    def handler(req: httpx.Request) -> httpx.Response:
        if state["fail"] and req.url.path.endswith("_LD.json"):
            return httpx.Response(503)
        return replay._handle(req)

    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=httpx.MockTransport(handler))
    plugin = trenes.create_plugin()
    plugin.register(ctx)
    await plugin.poll()
    before = [t for t in ctx.cache.get(trenes.CACHE_KEY)["items"] if t["product"] == "larga_distancia"]
    state["fail"] = True
    await plugin.poll()
    data = ctx.cache.get(trenes.CACHE_KEY)
    assert "larga_distancia" in data["errors"]
    assert [t for t in data["items"] if t["product"] == "larga_distancia"] == before
    await ctx.http.aclose()
    ctx.store.close()


def test_metrics_skip_failed_product_and_zero_is_valid():
    trains = [
        {"product": "cercanias", "lat": 40.4, "lon": -3.7, "delay_s": 0, "cancelled": False},
        {"product": "cercanias", "lat": 40.5, "lon": -3.6, "delay_s": 900, "cancelled": False},
        {"product": "cercanias", "lat": 41.4, "lon": 2.1, "delay_s": None, "cancelled": False},
    ]
    points = trenes.TrenesPlugin._metrics(trains, {"cercanias": 2}, {"larga_distancia": "x"}, "2026-10-28T10:00:00Z")
    pts = {(p.series_key, p.region): p.value for p in points}
    assert pts[("trains.count", "es-cercanias")] == 3 and pts[("trains.count", "nucleo-madrid")] == 2
    assert pts[("trains.delayed", "nucleo-madrid")] == 1 and pts[("trains.cancelled", "es-cercanias")] == 2
    assert pts[("trains.delay_p90_s", "nucleo-madrid")] == 810.0
    assert pts[("trains.count", "nucleo-barcelona")] == 1 and ("trains.delay_p90_s", "nucleo-barcelona") not in pts
    assert not any(region == "es-larga-distancia" for _, region in pts)


# ------------------------------------------------------------------ avisos oficiales e incidencias derivadas
from datetime import UTC, datetime  # noqa: E402

from dt_plugins.trenes.derive import (  # noqa: E402
    classify,
    delay_anomalies,
    nucleo_of_point,
    parse_alerts,
    spanish_part,
)

FEED_AT = datetime(2026, 10, 7, 9, 0, tzinfo=UTC)          # 1 h 27 min después de la cabecera del feed grabado


def test_classify_levels_and_noise():
    cut = classify("Por causas ajenas a Rodalies no se puede garantizar la prestaci\ufffdn del servicio")
    assert cut["level"] == "orange"
    assert classify("Se produce un descarrilamiento en la v\ufffda 2")["grave"] is True
    assert classify("Aver\ufffda en la catenaria, trenes con retraso")["level"] == "yellow"
    works = classify("Por obras de mejora los trenes no prestan servicio entre A y B")
    assert works["level"] == "yellow" and works["hazard"] == "rail-works" and not works["grave"]
    lift = classify("El ascensor de v\ufffda 2 se encuentra fuera de servicio", "INFO_1")
    assert lift["level"] == "green" and lift["hazard"] == "rail-station"
    assert classify("Pruebas, disculpen las molestias") is None


def test_spanish_part_of_bilingual_notice():
    assert spanish_part("BEASAIN: igogailua zerbitzuz kanpo dago. // El ascensor est\u00e1 fuera de servicio.") \
        == "El ascensor est\u00e1 fuera de servicio."
    assert spanish_part("Solo castellano") == "Solo castellano"


def test_parse_alerts_real_fixture():
    items = parse_alerts(fixture_json("trenes/fixtures/alerts.json"))
    assert len(items) == 11
    by_id = {a["id"]: a for a in items}
    assert by_id["AVISO_518335"]["nucleos"] == ["10"] and by_id["AVISO_518335"]["stops"] == []
    assert by_id["INFO_518355"]["stops"] == ["70100"] and by_id["INFO_518355"]["kind"] == "info"
    assert all(a["start"].endswith("Z") for a in items)


def test_delay_anomalies_needs_enough_trains():
    def train(delay):
        return {"product": "cercanias", "lat": 40.45, "lon": -3.7, "delay_s": delay, "cancelled": False}
    slow = [train(1200)] * 9 + [train(0)] * 3
    found = delay_anomalies(slow, min_trains=8, delay_min=15)
    assert [d["name"] for d in found] == ["Madrid"] and found[0]["late"] == 9 and found[0]["p90_min"] == 20.0
    assert delay_anomalies(slow[:5], min_trains=8, delay_min=15) == []                  # pocos trenes medidos
    assert delay_anomalies([train(120)] * 12, min_trains=8, delay_min=15) == []         # retraso normal
    assert nucleo_of_point(38.0, -3.0) is None                                          # fuera de todo núcleo


async def _active(ctx, source):
    """Avisos vigentes en el instante simulado del plugin (el almacén usaría la hora real)."""
    return await ctx.store.query_alerts(active_at=iso(trenes.utcnow()), sources=[source])


async def _ctx_with_madrid(tmp_path, monkeypatch, now):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    monkeypatch.setattr(trenes, "utcnow", lambda: now)
    loc = await ctx.store.add_location(name="Madrid (prueba)", lat=40.42, lon=-3.70, country="ES")
    plugin = trenes.create_plugin()
    plugin.register(ctx)
    await plugin.refresh_static()
    return ctx, plugin, loc


async def test_official_notices_become_alerts_and_events(tmp_path, monkeypatch):
    ctx, plugin, loc = await _ctx_with_madrid(tmp_path, monkeypatch, FEED_AT)
    await plugin.refresh_alerts()
    rows = await _active(ctx, trenes.SOURCE)
    by_ext = {r["external_id"]: r for r in rows}
    assert f"AVISO_518335:{loc['id']}" in by_ext  # C4: la ubicación está en el núcleo
    assert f"INFO_518355:{loc['id']}" in by_ext  # ascensor de Vicálvaro, a ~10 km
    assert f"AVISO_516334:{loc['id']}" not in by_ext  # «Pruebas, disculpen»: ruido
    assert by_ext[f"AVISO_516750:{loc['id']}"]["hazard"] == "rail-works"
    assert all(r["level"] in ("green", "yellow", "orange", "red") for r in rows)
    events = await ctx.store.query_events(types=["rail_incident"])
    assert all(e["origin"] == "official" for e in events)
    cached = ctx.cache.get(trenes.AVISOS_KEY)
    assert cached["stale"] is False and cached["feed_age_h"] < 2
    await ctx.http.aclose()
    ctx.store.close()


async def test_stale_feed_downgrades_and_creates_no_incidents(tmp_path, monkeypatch):
    ctx, plugin, loc = await _ctx_with_madrid(tmp_path, monkeypatch, datetime(2026, 10, 28, 9, 0, tzinfo=UTC))
    await plugin.refresh_alerts()
    rows = await _active(ctx, trenes.SOURCE)
    assert rows and not any(r["level"] in ("orange", "red") for r in rows)
    assert not await ctx.store.query_events(types=["rail_incident"])
    assert ctx.cache.get(trenes.AVISOS_KEY)["stale"] is True
    await ctx.http.aclose()
    ctx.store.close()


async def test_notice_that_leaves_the_feed_is_superseded(tmp_path, monkeypatch):
    now = datetime.now(UTC)                         # supersede_alerts compara con la hora real del almacén
    ctx, plugin, loc = await _ctx_with_madrid(tmp_path, monkeypatch, now)
    await plugin.refresh_alerts()
    assert await _active(ctx, trenes.SOURCE)
    await plugin.update_alerts([], False, now, await plugin.options())
    assert not await _active(ctx, trenes.SOURCE)
    await ctx.http.aclose()
    ctx.store.close()


async def test_widespread_delays_create_derived_event_and_alert(tmp_path, monkeypatch):
    now = datetime.now(UTC)                         # supersede_alerts compara con la hora real del almacén
    ctx, plugin, loc = await _ctx_with_madrid(tmp_path, monkeypatch, now)
    late = [{"product": "cercanias", "lat": 40.45, "lon": -3.7, "delay_s": 2100, "cancelled": False}] * 10
    await plugin.analyze(late, {"cercanias": 12}, now, await plugin.options())
    rows = await _active(ctx, trenes.DERIVED)
    assert [r["level"] for r in rows] == ["orange"] and rows[0]["hazard"] == "rail-delays"   # 35 min >= 2 x 15
    kinds = {e["type"]: e for e in await ctx.store.query_events(sources=[trenes.DERIVED])}
    assert kinds["rail_delays"]["origin"] == "derived" and kinds["rail_cancellations"]["magnitude"] == 12.0
    await plugin.analyze([], {"cercanias": 0}, now, await plugin.options())               # se normaliza
    assert not await _active(ctx, trenes.DERIVED)
    await ctx.http.aclose()
    ctx.store.close()


def decode_feed_entities(doc):
    return doc["entity"]


def test_decode_real_fgc_feeds():
    """Los .pb reales de FGC (29-10-2026) se leen a la misma forma que el JSON de Renfe."""
    vp = decode_feed((PLUGIN_DIR / "fixtures/fgc_vehicle_positions_2026-10-29.pb").read_bytes())
    pos = parse_positions(vp, "fgc")
    assert len(decode_feed_entities(vp)) == 51 and len(pos) == 49
    assert all(p["id"].startswith("fgc:") and p["updated_at"].endswith("Z") for p in pos)
    # las 2 entidades sin posición (o sin id de vehículo) se descartan, no se inventan
    assert all(40.9 < p["lat"] < 42.6 and 0.8 < p["lon"] < 3.3 for p in pos)            # red de FGC, en Cataluña
    assert {p["status"] for p in pos} <= {"stopped", "arriving", "moving"}
    tu = decode_feed((PLUGIN_DIR / "fixtures/fgc_trip_updates_2026-10-29.pb").read_bytes())
    delays = parse_trip_updates(tu)
    assert len(delays) == 56
    # FGC solo publica horas absolutas: el retraso se queda en null, nunca se inventa un 0
    assert all(d["delay_s"] is None for d in delays.values()) and all(d["next_stop_at"] for d in delays.values())
    trains = build_trains(pos, delays, {})
    assert all(t["delay_s"] is None and t["line"] is None and t["commercial_number"] is None for t in trains)


def test_decode_feed_skips_unknown_fields_and_rejects_truncation():
    # header (campo 1) con campo desconocido 99 (varint) y una entidad vacía; después, un mensaje cortado
    ok = bytes([0x0A, 0x05, 0x18, 0x07, 0x98, 0x06, 0x01, 0x12, 0x00])
    assert decode_feed(ok) == {"header": {"timestamp": 7}, "entity": [{}]}
    try:
        decode_feed(bytes([0x0A, 0x05, 0x01]))
    except ProtobufError:
        pass
    else:
        raise AssertionError("un campo delimitado truncado debe fallar")


# ------------------------------------------------------------------ visores de Renfe (opcionales)
from dt_plugins.trenes.visor import enrich, local_to_iso, parse_flota_cercanias, parse_flota_ld  # noqa: E402


def test_visor_local_time_becomes_utc():
    assert local_to_iso("2026-10-30T22:09:00") == "2026-10-30T21:09:00Z"
    assert local_to_iso("2026-07-01T12:00:00") == "2026-07-01T10:00:00Z"        # horario de verano
    assert local_to_iso(None) is None and local_to_iso("nada") is None


def test_parse_visor_real_fixtures():
    ld = parse_flota_ld(fixture_json("trenes/fixtures/visor_flota_LD.json"))
    cer = parse_flota_cercanias(fixture_json("trenes/fixtures/visor_flota.json"))
    assert len(ld) == 30 and len(cer) == 30
    delays = [v["delay_s"] for v in ld.values() if v["delay_s"] is not None]
    assert delays and all(isinstance(d, int) and d % 60 == 0 for d in delays)
    assert any(v["unit"] for v in ld.values()) and any(v["track"] for v in cer.values())


def test_enrich_does_not_override_gtfsrt_delay_and_skips_unknown():
    stops = {"A": ["Alfa", 0, 0], "B": ["Beta", 0, 0]}
    trains = [{"product": "larga_distancia", "commercial_number": "18014", "delay_s": 0, "next_stop_id": "A"},
              {"product": "fgc", "commercial_number": None, "delay_s": None}]
    larga = {"18014": {"origin_id": "A", "destination_id": "B", "prev_stop_id": "A", "next_stop_id": "B",
                       "next_stop_at": None, "delay_s": 5340, "unit": "449039", "track": None, "next_track": None,
                       "progress": None, "product_code": 16, "accessible": False}}
    enrich(trains, {}, larga, stops)
    assert trains[0]["delay_s"] == 0 and trains[0]["next_stop_id"] == "A"       # manda el GTFS-RT
    assert trains[0]["origin_name"] == "Alfa" and trains[0]["destination_name"] == "Beta" and trains[0]["visor"]
    assert "visor" not in trains[1]


async def test_visor_is_off_by_default_and_opt_in(tmp_path, monkeypatch):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = trenes.create_plugin()
    plugin.register(ctx)
    await plugin.refresh_static()
    await plugin.poll()
    assert ctx.cache.get(trenes.CACHE_KEY)["visor"] is False
    assert not any(t.get("visor") for t in ctx.cache.get(trenes.CACHE_KEY)["items"])
    real_options = plugin.options

    async def with_visor():
        return {**await real_options(), "use_visor": True}

    monkeypatch.setattr(plugin, "options", with_visor)
    await plugin.poll()
    data = ctx.cache.get(trenes.CACHE_KEY)
    assert data["visor"] is True and data["visor_error"] is None
    # Las fixtures de los visores y del GTFS-RT son de días distintos: no comparten viajes, no se enriquece ninguno
    assert data["items"] and not any(t.get("visor") for t in data["items"])
    await ctx.http.aclose()
    ctx.store.close()


def test_aviso_con_punto_para_centrar_el_mapa():
    locate = trenes.TrenesPlugin._located
    stops = {"S1": ["Atocha", 40.40, -3.69]}
    assert locate({"stops": ["S1"], "nucleos": ["10"]}, stops)["where"] == "Atocha"
    nucleo = locate({"stops": [], "nucleos": ["10"]}, stops)
    assert (nucleo["where"], nucleo["lat"]) == ("Madrid", 40.42)
    assert locate({"stops": [], "nucleos": []}, stops)["lat"] is None


def test_cercanias_shapes_simplified_and_colored():
    cer = parse_static((PLUGIN_DIR / "fixtures/static_cercanias.zip").read_bytes(), with_trips=False, today=TODAY,
                       with_shapes=True)
    shapes = cer["shapes"]
    assert {"10_C1", "10_C3", "30_C1", "40_C6"} <= set(shapes)
    c1 = shapes["10_C1"]
    assert c1["line"] == "C1" and c1["nucleus"] == "10" and c1["color"] == "75B6E0"      # color de routes.txt
    assert len(c1["pts"]) >= 2 and all(-90 <= la <= 90 and -180 <= lo <= 180 for la, lo in c1["pts"])
    raw = sum(1 for _ in (PLUGIN_DIR / "fixtures").glob("static_cercanias.zip"))
    assert raw == 1 and all(len(s["pts"]) < 700 for s in shapes.values())                    # simplificados
    # sin la opción, el GTFS de larga distancia (que no trae shapes) no devuelve trazados
    ld = parse_static((PLUGIN_DIR / "fixtures/static_ld.zip").read_bytes(), with_trips=True, today=TODAY)
    assert ld["shapes"] == {}


def test_route_hints_use_known_stops_only():
    from dt_plugins.trenes.visor import add_route_hints
    stops = {"A": ["A", 40.0, -3.0], "B": ["B", 40.1, -3.1], "C": ["C", 40.2, -3.2]}
    trains = [{"origin_id": "A", "prev_stop_id": "B", "next_stop_id": "C", "destination_id": "C"},
              {"origin_id": "Z", "prev_stop_id": None, "next_stop_id": None, "destination_id": None}]
    add_route_hints(trains, stops)
    assert trains[0]["route_before"] == [[40.0, -3.0], [40.1, -3.1]] and trains[0]["route_after"] == [[40.2, -3.2]]
    assert trains[1]["route_before"] == [] and trains[1]["route_after"] == []


async def test_routes_endpoint_serves_cercanias_lines(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = trenes.create_plugin()
    plugin.register(ctx)
    await plugin.refresh_static()
    await plugin.poll()
    route = next(r for r in ctx.routers[0].routes if r.path == "/routes")
    body = await route.endpoint(line="C1", nucleus=None)
    feats = body["data"]["features"]
    assert body["data"]["status"] == "ok" and feats and all(f["properties"]["line"] == "C1" for f in feats)
    assert feats[0]["geometry"]["type"] == "LineString" and len(feats[0]["geometry"]["coordinates"][0]) == 2
    trains = ctx.cache.get(trenes.CACHE_KEY)["items"]
    assert all("route_before" in t and "route_after" in t for t in trains)
    await ctx.http.aclose()
    ctx.store.close()
