"""Latencia de la API con caché caliente (criterio v1.0: p95 < 300 ms).

Uso: con el servidor en marcha, python tools/perf_check.py [repeticiones]
Otro servidor: DT_BASE_URL=http://127.0.0.1:8001. Con autenticación: DT_API_KEY=dt_…
"""
import json
import os
import statistics
import sys
import time
import urllib.parse
import urllib.request

BASE = os.environ.get("DT_BASE_URL", "http://127.0.0.1:8000").rstrip("/") + "/v1"
KEY = os.environ.get("DT_API_KEY")
LIMIT_MS = 300


def get(path, **params):
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {KEY}"} if KEY else {})
    t = time.perf_counter()
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read()
    return (time.perf_counter() - t) * 1000, json.loads(body)


def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    loc = get("/locations")[1]["data"][0]
    lid = loc["id"]
    checks = [
        ("weather/current", "/weather/current", {"location_id": lid}),
        ("weather/forecast", "/weather/forecast", {"location_id": lid, "hours": 168}),
        ("history/series diaria 1940-hoy", "/history/series", {"location_id": lid, "variable": "temperature_2m_max"}),
        ("history/series mensual", "/history/series", {"location_id": lid, "variable": "temperature_2m_max",
                                                       "agg": "month", "stat": "max"}),
        ("history/compare", "/history/compare", {"location_id": lid, "variable": "temperature_2m_max",
                                                 "years": "2023,2024,2025"}),
        ("events 30d", "/events", {"from": "2026-09-20T00:00:00Z"}),
        ("events/near", "/events/near", {"location_id": lid, "days": 30}),
        ("tracks", "/tracks", {"type": "aircraft"}),
        ("layers", "/layers", {}),
        ("sources", "/sources", {}),
        ("app-api/summary", "/x/app-api/summary", {"location_id": lid}),
        ("app-api/catalog", "/x/app-api/catalog", {}),
    ]
    worst = 0.0
    print(f"{'endpoint':<34} {'p50':>7} {'p95':>7}  (ms, {n} repeticiones con caché caliente)")
    for name, path, params in checks:
        try:
            get(path, **params)  # calentar
            times = sorted(get(path, **params)[0] for _ in range(n))
        except Exception as exc:  # noqa: BLE001
            print(f"{name:<34} ERROR {exc}")
            worst = float("inf")
            continue
        p95 = times[min(len(times) - 1, int(round(0.95 * (len(times) - 1))))]
        worst = max(worst, p95)
        flag = "" if p95 < LIMIT_MS else "  <-- supera el objetivo"
        print(f"{name:<34} {statistics.median(times):7.1f} {p95:7.1f}{flag}")
    print(f"\npeor p95: {worst:.1f} ms (objetivo < {LIMIT_MS} ms)")
    return 0 if worst < LIMIT_MS else 1


if __name__ == "__main__":
    sys.exit(main())
