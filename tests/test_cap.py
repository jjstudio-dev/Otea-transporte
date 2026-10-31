"""Motor C-CAP: CAP 1.2 en XML y en JSON de Meteoalarm → Alert canónico."""

from pathlib import Path

import pytest

from dash_core.cap import alert_from_cap, parse_cap_xml

FIXTURES = Path(__file__).resolve().parents[1] / "plugins" / "meteoalarm" / "fixtures"


def test_real_aemet_cap_xml():
    cap = parse_cap_xml((FIXTURES / "cap_aemet_ES193_2026-10-19.xml").read_bytes())
    alert = alert_from_cap(cap, "aemet")
    assert alert.external_id == "2.49.0.0.724.0.ES.261019171609.694305PRP1192230169"
    assert (alert.msg_type, alert.status, alert.severity, alert.level, alert.hazard) == (
        "update", "actual", "severe", "orange", "rain")
    assert alert.onset == "2026-10-19T17:00:00Z" and alert.expires == "2026-10-19T21:59:59Z"
    assert alert.areas == [{"name": "Prelitoral sur de Tarragona", "geocodes": {"EMMA_ID": "ES193"}}]
    assert alert.language == "es-ES" and alert.headline.startswith("Aviso de lluvias de nivel naranja")
    assert alert.properties["references"] == ["2.49.0.0.724.0.ES.261019064010.694305PRP1192292010",
                                              "2.49.0.0.724.0.ES.261019092110.694305PRP2200201670",
                                              "2.49.0.0.724.0.ES.261019092110.694305PRP1200201670"]
    assert alert_from_cap(cap, "aemet", languages=("en",)).headline.startswith("Severe rain warning")


def test_polygon_cancel_and_bad_input():
    xml = """<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2"><identifier>x1</identifier>
      <sender>s</sender><sent>2026-10-20T10:00:00+02:00</sent><status>Actual</status><msgType>Cancel</msgType>
      <info><language>es-ES</language><event>Viento</event><severity>Extreme</severity>
      <expires>2026-10-21T00:00:00+02:00</expires><parameter><valueName>awareness_type</valueName>
      <value>7; coastalevent</value></parameter>
      <area><areaDesc>Costa</areaDesc><polygon>36.0,-6.0 36.5,-6.0 36.5,-5.5 36.0,-6.0</polygon></area>
      </info></alert>"""
    alert = alert_from_cap(parse_cap_xml(xml), "local")
    assert alert.status == "cancelled" and alert.severity == "extreme" and alert.hazard == "coastal-event"
    assert alert.geometry == {"type": "MultiPolygon",
                              "coordinates": [[[[-6.0, 36.0], [-6.0, 36.5], [-5.5, 36.5], [-6.0, 36.0]]]]}
    assert alert.sent == "2026-10-20T08:00:00Z" and alert.onset is None
    with pytest.raises(ValueError):
        alert_from_cap({"identifier": "x"}, "s")
    with pytest.raises(ValueError):
        parse_cap_xml("<feed/>")
