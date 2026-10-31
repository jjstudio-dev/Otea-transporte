"""Recorrido de humo: llama a los endpoints que usa la web contra el servidor real.

Uso: con el servidor en marcha y al menos una ubicación, python tools/smoke_api.py
Otro servidor: DT_BASE_URL=http://127.0.0.1:8001
"""
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta

BASE = os.environ.get("DT_BASE_URL", "http://127.0.0.1:8000").rstrip("/") + "/v1"


def get(path, **params):
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            body = r.read()
            status, ctype = r.status, r.headers.get("content-type", "")
    except urllib.error.HTTPError as e:
        body, status, ctype = e.read(), e.code, e.headers.get("content-type", "")
    ms = (time.perf_counter() - t) * 1000
    data = json.loads(body) if "json" in ctype else body
    return status, ms, data


def show(name, status, ms, summary):
    flag = "OK " if status < 400 else "ERR"
    print(f"{flag} {status} {ms:7.0f} ms  {name:38} {summary}")


now = datetime.now(UTC)
loc = get("/locations")[2]["data"][0]
lid = loc["id"]
print("Ubicación:", loc["name"], loc["timezone"], loc["elevation_m"])

checks = [
    ("ready", "/ready", {}, lambda d: d["data"]["checks"]["store"]),
    ("weather/current", "/weather/current", {"location_id": lid},
     lambda d: {k: v["value"] for k, v in list(d["data"]["values"].items())[:4]}),
    ("weather/forecast hourly", "/weather/forecast", {"location_id": lid, "variables": "temperature_2m,precipitation",
                                                     "hours": 168},
     lambda d: {m: len(v["series"]["temperature_2m"]) for m, v in d["data"]["models"].items()}),
    ("weather/forecast daily", "/weather/forecast", {"location_id": lid, "resolution": "daily", "hours": 264,
                                                    "variables": "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_gusts_10m_max,weather_code"},
     lambda d: {m: len(v["series"]["temperature_2m_max"]) for m, v in d["data"]["models"].items()}),
    ("weather/forecast cams", "/weather/forecast", {"location_id": lid, "models": "cams", "hours": 96,
                                                   "variables": "european_aqi,pm2_5,dust,uv_index,grass_pollen,olive_pollen"},
     lambda d: {k: len(v) for k, v in d["data"]["models"].get("cams", {}).get("series", {}).items()}),
    ("events/near 300km 7d", "/events/near", {"location_id": lid, "radius_km": 300, "days": 7},
     lambda d: [(e["type"], e["title"], e["distance_km"]) for e in d["data"][:3]]),
    ("series aircraft.count", "/series/aircraft.count", {"region": "es-peninsula",
                                                         "from": (now - timedelta(days=2)).isoformat()},
     lambda d: (len(d["data"]), d["data"][-1] if d["data"] else None)),
    ("series swpc.kp", "/series/swpc.kp", {"from": (now - timedelta(days=7)).isoformat()},
     lambda d: (len(d["data"]), d["data"][-1]["v"] if d["data"] else None)),
    ("history/variables", "/history/variables", {"location_id": lid},
     lambda d: sorted({o["variable"] for o in d["data"]["observations"]})),
    ("history/series todo mensual", "/history/series", {"location_id": lid, "variable": "temperature_2m_max",
                                                        "from": "1940-01-01", "agg": "month", "stat": "avg"},
     lambda d: (len(d["data"]["points"]), d["data"]["points"][0], d["data"]["points"][-1])),
    ("history/series 30d raw", "/history/series", {"location_id": lid, "variable": "temperature_2m",
                                                   "from": (now - timedelta(days=30)).isoformat()},
     lambda d: len(d["data"]["points"])),
    ("history/compare", "/history/compare", {"location_id": lid, "variable": "temperature_2m_max",
                                             "years": f"{now.year},{now.year - 1}"},
     lambda d: (d["data"]["normal_years_with_data"], d["data"]["normal_band"][200],
                d["data"]["years"][str(now.year)][200])),
    ("history/records", "/history/records", {"location_id": lid},
     lambda d: [(r["label"], r["top"][0]["v"], r["top"][0]["t"][:10]) for r in d["data"]]),
    ("history/forecast-evolution", "/history/forecast-evolution",
     {"location_id": lid, "variable": "temperature_2m",
      "valid_at": (now + timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0).isoformat()},
     lambda d: {m: len(v) for m, v in d["data"]["models"].items()}),
    ("events/timeline españa 30d", "/events/timeline", {"bucket": "day", "bbox": "-19.5,26.5,6,45",
                                                        "from": (now - timedelta(days=30)).isoformat()},
     lambda d: len(d["data"])),
    ("events lista mundo 30d", "/events", {"from": (now - timedelta(days=30)).isoformat(), "limit": 1500},
     lambda d: len(d["features"])),
    ("events stats", "/events/stats", {}, lambda d: [(r["source"], r["type"], r["n"]) for r in d["data"][:6]]),
    ("tracks aircraft", "/tracks", {"type": "aircraft"}, lambda d: (len(d["data"]["items"]), d["data"]["updated_at"])),
    ("layers", "/layers", {}, lambda d: [lay["id"] for lay in d["data"]]),
    ("celestrak stations", "/x/celestrak/gp", {"group": "stations"}, lambda d: d["meta"]["total_count"]),
    ("celestrak visual", "/x/celestrak/gp", {"group": "visual"}, lambda d: d["meta"]["total_count"]),
    ("geocode Zaragoza", "/geocode", {"q": "Zaragoza"}, lambda d: [(r["name"], r["admin1"]) for r in d["data"][:2]]),
    ("open-meteo current punto", "/x/open-meteo/current", {"lat": 43.36, "lon": -8.41},
     lambda d: d["data"]["values"]["temperature_2m"]),
    ("plugins", "/plugins", {}, lambda d: {p["id"]: p["status"] for p in d["data"]}),
]
for name, path, params, summ in checks:
    st, ms, d = get(path, **params)
    try:
        s = summ(d) if st < 400 else d.get("error")
    except Exception as e:  # noqa: BLE001
        s = f"!! resumen falló: {type(e).__name__}: {e}"
    show(name, st, ms, str(s)[:150])

# Aviones: ficha con ruta
st, ms, d = get("/tracks", type="aircraft")
plane = next((p for p in d["data"]["items"] if p.get("callsign")), None)
if plane:
    st, ms, det = get(f"/x/adsb-lol/aircraft/{plane['id']}")
    r = det["data"]["route"] if st < 400 else det
    show("aircraft detail+route", st, ms, f"{plane['label']} -> {r and (r.get('origin') or {}).get('iata_code')}"
         f" a {r and (r.get('destination') or {}).get('iata_code')}")

# Teselas reales a través del proxy
for layer, z, x, y in [("eumetview.geocolour", 5, 15, 12), ("gibs.viirs_noaa20", 5, 15, 12), ("base.s2cloudless", 6, 31, 24),
                       ("base.pnoa", 7, 63, 48), ("gibs.bluemarble", 3, 3, 3), ("eumetview.ir108", 5, 15, 12)]:
    for _ in range(2):
        t = time.perf_counter()
        try:
            with urllib.request.urlopen(f"{BASE}/tiles/{layer}/{z}/{x}/{y}", timeout=60) as r:
                b = r.read()
                info = f"{r.headers.get('content-type')} {len(b)} B cache={r.headers.get('x-cache')}"
                st = r.status
        except urllib.error.HTTPError as e:
            st, info = e.code, e.read()[:150]
        show(f"tile {layer}", st, (time.perf_counter() - t) * 1000, info)
