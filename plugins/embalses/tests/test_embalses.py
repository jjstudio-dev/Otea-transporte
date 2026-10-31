from pathlib import Path

import httpx
import pytest

from dash_core.testing import make_ctx
from dt_plugins.embalses import create_plugin, read_mdb_table
from dt_plugins.embalses.normalize import rows_from_table, series_points, slug, summary

PLUGIN_DIR = Path(__file__).parents[1]
FIXTURE = PLUGIN_DIR / "fixtures" / "bd_embalses_2026-10-20_recorte.zip"


@pytest.fixture(scope="module")
def table():
    return read_mdb_table(FIXTURE.read_bytes())


def test_rows_parse_spanish_decimals(table):
    rows = rows_from_table(table)
    assert rows and all(r["capacity_hm3"] > 0 for r in rows)
    assert {r["ambito"] for r in rows} == {"Júcar", "Segura"}
    assert rows_from_table({"FECHA": ["2026-10-20 00:00:00"], "AMBITO_NOMBRE": ["X"], "EMBALSE_NOMBRE": ["Y"],
                            "AGUA_TOTAL": ["1.120,50"], "AGUA_ACTUAL": ["560,25"], "ELECTRICO_FLAG": ["1."]}) == [
        {"date": "2026-10-20", "ambito": "X", "name": "Y", "capacity_hm3": 1120.5, "volume_hm3": 560.25, "hydro": True}]


def test_summary_of_real_bulletin(table):
    s = summary(rows_from_table(table))
    assert s["date"] == "2026-10-20" and s["previous_date"] == "2026-10-13"
    assert s["last_year_date"] is not None and s["last_year_date"].startswith("2025-10")
    names = {a["name"] for a in s["ambitos"]}
    assert names == {"Júcar", "Segura"}
    nat = s["national"]
    jucar = next(a for a in s["ambitos"] if a["name"] == "Júcar")
    segura = next(a for a in s["ambitos"] if a["name"] == "Segura")
    assert nat["capacity_hm3"] == pytest.approx(jucar["capacity_hm3"] + segura["capacity_hm3"], abs=0.2)
    assert 0 < jucar["pct"] < 100 and jucar["years_in_mean"] == 10 and jucar["mean10_pct"] is not None
    assert {r["ambito_slug"] for r in s["reservoirs"]} == {"jucar", "segura"}
    big = max(s["reservoirs"], key=lambda r: r["capacity_hm3"])
    assert big["pct"] == pytest.approx(100 * big["volume_hm3"] / big["capacity_hm3"], abs=0.1)


def test_series_points_and_slug(table):
    pts = series_points(rows_from_table(table))
    keys = {k for k, *_ in pts}
    assert keys == {"jucar", "segura", "espana"}
    assert slug("Miño - Sil") == "mino-sil" and slug("Cuencas Internas de Cataluña") == "cuencas-internas-de-cataluna"


async def test_ingest_downloads_once_per_bulletin(tmp_path, table, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.method)
        return httpx.Response(200, content=b"zip", headers={"last-modified": "Tue, 20 Oct 2026 14:11:48 GMT"})
    import dt_plugins.embalses as mod
    monkeypatch.setattr(mod, "read_mdb_table", lambda content: table)
    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=httpx.MockTransport(handler))
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.ingest()
    assert calls == ["HEAD", "GET"]
    await plugin.ingest()                                     # mismo Last-Modified: solo HEAD
    assert calls == ["HEAD", "GET", "HEAD"]
    snap = await ctx.store.get_snapshot("embalses", "summary")
    assert snap["data"]["date"] == "2026-10-20"
    rows = await ctx.store.scalar_series("embalses.jucar.pct", start="2026-01-01T00:00:00Z")
    assert rows and rows[-1]["t"].startswith("2026-10-20") and 0 < rows[-1]["v"] < 100
    await ctx.http.aclose()
    ctx.store.close()


async def test_replay_ingests_the_trimmed_bulletin(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.ingest()
    snap = await ctx.store.get_snapshot("embalses", "summary")
    assert snap["data"]["date"] == "2026-10-20" and {a["name"] for a in snap["data"]["ambitos"]} == {"Júcar", "Segura"}
    await ctx.http.aclose()
    ctx.store.close()
