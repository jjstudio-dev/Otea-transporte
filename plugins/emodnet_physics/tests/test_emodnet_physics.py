import copy
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest
from fastapi.testclient import TestClient

from dash_core.sdk import SourceUnavailable, parse_iso, station_key, utcnow
from dash_core.testing import load_fixture, make_app, make_ctx, make_registry, make_settings
from dt_plugins.emodnet_physics import SOURCE, create_plugin, query_url
from dt_plugins.emodnet_physics.normalize import normalize, with_age

DIR = Path(__file__).parents[1]
NOW = parse_iso("2023-09-17T00:00:00Z")


def fixture():
    return load_fixture(DIR, "slev_2023-09-17.json")


def sample(**changes):
    data = fixture()
    columns = data["table"]["columnNames"]
    row = dict(zip(columns, data["table"]["rows"][0], strict=True))
    row.update(changes)
    data["table"]["rows"] = [[row[c] for c in columns]]
    return data


def test_real_fixture_and_metadata():
    data = fixture()
    rows, rejected = normalize(data, NOW)
    assert rows and rejected == 0
    assert len(rows) == len(data["table"]["rows"])
    coruna = next(r for r in rows if r["platform"] == "1088" and r["provider"] == "tad")
    assert coruna["lat"] == 43.46 and coruna["lon"] == -8.33
    assert coruna["sea_level_m"] == pytest.approx(1.414)
    assert coruna["observed_at"] == "2023-09-17T00:00:00Z"
    assert coruna["quality"] == "unchecked"
    assert "time=2023-09-17T00:00:00Z" in coruna["url"]
    metadata = load_fixture(DIR, "metadata_2026-10-23.json")["table"]["rows"]
    assert any(r[2] == "license" and "Attribution Share-Alike" in r[4] for r in metadata)


@pytest.mark.parametrize("number", [0, -1.2, 2.3])
def test_zero_and_negative_local_levels_are_valid(number):
    rows, _ = normalize(sample(SLEV=number, SLEV_QC=1), NOW)
    assert rows[0]["sea_level_m"] == number and rows[0]["quality"] == "good"


@pytest.mark.parametrize("number", [None, float("nan"), float("inf"), 9.969209968386869e36, True, "bad"])
def test_missing_value_never_becomes_zero(number):
    rows, _ = normalize(sample(SLEV=number), NOW)
    assert rows[0]["sea_level_m"] is None


@pytest.mark.parametrize("flag", [3, 4, 9, True, "1", float("nan")])
def test_rejected_quality_keeps_location_but_not_measurement(flag):
    rows, _ = normalize(sample(SLEV_QC=flag), NOW)
    assert rows[0]["sea_level_m"] is None and rows[0]["quality"] == "rejected"


@pytest.mark.parametrize("changes", [
    {"time": "2034-08-01T08:51:00Z"}, {"time": "bad"}, {"time": "2023-09-17"},
    {"TIME_QC": 4}, {"POSITION_QC": 4}, {"latitude": 90}, {"longitude": float("nan")},
    {"PLATFORMCODE": None}, {"SOURCE": ""}, {"SENSOR": None},
])
def test_bad_row_is_counted(changes):
    assert normalize(sample(**changes), NOW) == ([], 1)


def test_columns_may_reorder_but_units_and_schema_must_match():
    data = fixture()
    table = data["table"]
    for key in ("columnNames", "columnTypes", "columnUnits"):
        table[key].reverse()
    table["rows"] = [list(reversed(r)) for r in table["rows"]]
    assert normalize(data, NOW) == normalize(fixture(), NOW)
    table["columnUnits"][table["columnNames"].index("SLEV")] = "cm"
    with pytest.raises(ValueError, match="Unidades"):
        normalize(data, NOW)
    with pytest.raises(ValueError, match="tabla"):
        normalize({"message": "upstream error"}, NOW)


def test_latest_per_provider_and_sensor_independent_of_input_order():
    old = sample(time="2023-09-16T20:00:00Z", SLEV=1)
    new = sample(time="2023-09-16T21:00:00Z", SLEV=2)
    other = sample(time="2023-09-16T21:00:00Z", SLEV=3, SOURCE="other")
    new["table"]["rows"] += old["table"]["rows"] + other["table"]["rows"]
    rows, rejected = normalize(new, NOW)
    assert rejected == 0 and len(rows) == 2
    assert sorted(r["sea_level_m"] for r in rows) == [2, 3]


def test_freshness_uses_measurement_time_and_is_recomputed():
    rows, _ = normalize(sample(time="2023-09-17T00:00:00Z"), NOW)
    assert with_age(rows[0], NOW)["status"] == "fresh"
    assert with_age(rows[0], NOW + timedelta(hours=3))["status"] == "stale"
    assert with_age(rows[0], NOW + timedelta(days=3))["status"] == "expired"
    assert with_age(rows[0], NOW + timedelta(days=3))["age_s"] == 259200


def test_query_is_bounded_and_groups_all_identifiers():
    url = httpx.URL(query_url(NOW))
    assert url.host == "erddap.emodnet-physics.eu"
    query = unquote(url.query.decode())
    assert "time>=2023-09-15T00:00:00Z" in query
    assert "time<=2023-09-17T00:00:00Z" in query
    assert 'orderByMax("SOURCE,PLATFORMCODE,SENSOR,time")' in query


async def test_replay_ingestion_is_idempotent_and_keeps_dates(tmp_path):
    ctx = make_ctx(DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    try:
        await plugin.poll(NOW)
        await plugin.poll(NOW)
        state = await plugin.state(NOW)
        assert len(state["stations"]) == len(fixture()["table"]["rows"])
        item = next(r for r in state["stations"] if r["sea_level_m"] is not None)
        series = await ctx.store.series(station_key(SOURCE, item["id"]), "sea_level")
        assert len(series) == 1 and series[0]["t"] == item["observed_at"]
        assert all(r["status"] == "expired" for r in (await plugin.state(NOW + timedelta(days=4)))["stations"])
    finally:
        await ctx.http.aclose()
        ctx.store.close()


@pytest.mark.parametrize("failure", ["http", "schema", "units", "bad_rows", "timeout", "missing_dataset"])
async def test_failed_poll_preserves_previous_snapshot(tmp_path, failure):
    count = 0

    def handler(request):
        nonlocal count
        count += 1
        if count == 1:
            return httpx.Response(200, json=fixture())
        if failure == "timeout":
            raise httpx.ReadTimeout("test", request=request)
        if failure == "http":
            return httpx.Response(503)
        if failure == "missing_dataset":
            return httpx.Response(404, text="Unknown dataset")
        data = sample(time="2034-08-01T08:51:00Z") if failure == "bad_rows" else copy.deepcopy(fixture())
        if failure == "schema":
            data = {"error": "no table"}
        if failure == "units":
            data["table"]["columnUnits"][8] = "cm"
        return httpx.Response(200, json=data)

    ctx = make_ctx(DIR, tmp_path, transport=httpx.MockTransport(handler))
    plugin = create_plugin()
    plugin.register(ctx)
    try:
        await plugin.poll(NOW)
        before = await plugin.state(NOW)
        with pytest.raises(SourceUnavailable):
            await plugin.poll(NOW)
        assert await plugin.state(NOW) == before
    finally:
        await ctx.http.aclose()
        ctx.store.close()


async def test_real_empty_response_is_not_an_outage(tmp_path):
    body = (DIR / "fixtures/empty_2026-10-23.txt").read_text(encoding="utf-8")
    ctx = make_ctx(DIR, tmp_path, transport=httpx.MockTransport(lambda _: httpx.Response(404, text=body)))
    plugin = create_plugin()
    plugin.register(ctx)
    try:
        await plugin.poll()
        assert (await plugin.state())["stations"] == []
    finally:
        await ctx.http.aclose()
        ctx.store.close()


def test_api_replay_and_missing_snapshot(tmp_path):
    settings = make_settings(tmp_path, plugins_dir=DIR.parent)
    registry = make_registry(settings)
    assert registry.plugins[SOURCE].status == "loaded"
    with TestClient(make_app(settings, registry)) as client:
        response = client.get("/v1/x/emodnet-physics/estaciones")
        assert response.status_code == 503
        client.portal.call(registry.plugins[SOURCE].plugin.poll, NOW)
        response = client.get("/v1/x/emodnet-physics/estaciones")
        assert response.status_code == 200
        body = response.json()
        assert body["meta"]["sources"] == [SOURCE]
        assert body["meta"]["license_notices"] and body["meta"]["freshness"]
        assert body["data"]["stations"] and body["meta"]["warnings"]
        assert all(r["status"] == "expired" for r in body["data"]["stations"])


@pytest.mark.live
async def test_live_bounded_query():
    now = utcnow()
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.get(query_url(now))
    if response.status_code == 404:
        assert "Your query produced no matching results." in response.text
    else:
        response.raise_for_status()
        rows, rejected = normalize(response.json(), now)
        assert rows or not rejected
