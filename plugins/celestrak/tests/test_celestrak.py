from conftest import PLUGINS
from dt_plugins.celestrak import parse_3le


def test_parse_real_3le_fixture():
    sats = parse_3le((PLUGINS / "celestrak/fixtures/stations.3le").read_text(encoding="utf-8"))
    assert len(sats) == 17
    iss = sats[0]
    assert iss["name"] == "ISS (ZARYA)" and iss["norad"] == 25544
    assert iss["line1"].startswith("1 25544U") and len(iss["line2"]) == 69
