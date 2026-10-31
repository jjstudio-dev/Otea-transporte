"""Normalización pura del addon embalses (sin E/S; se prueba con un recorte real de la BD-Embalses del MITECO).

La base del boletín hidrológico (`BD-Embalses.mdb`, verificada el 21-10-2026) tiene una tabla
`T_Datos Embalses 1988-2026` con una fila por embalse y semana: FECHA (martes, '2026-10-20 00:00:00'),
AMBITO_NOMBRE (cuenca: 'Júcar', 'Miño - Sil'…), EMBALSE_NOMBRE, AGUA_TOTAL (capacidad, hm³, '308,00'),
AGUA_ACTUAL (embalsada, hm³) y ELECTRICO_FLAG ('1.' si es hidroeléctrico). No trae coordenadas.
"""

import re
import unicodedata
from collections import defaultdict
from datetime import date
from typing import Any

NATIONAL = "España"
SAME_WEEK_DAYS = 4          # «la misma semana» de otro año: el boletín más cercano a ±4 días
MEAN_YEARS = 10


def _num(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(str(v).replace(".", "").replace(",", ".")) if "," in str(v) else float(v)
    except ValueError:
        return None


def slug(text: str) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def rows_from_table(table: dict[str, list]) -> list[dict[str, Any]]:
    """Tabla columnar (como la devuelve access_parser) → filas limpias. Descarta las que no tienen datos."""
    out = []
    cols = table.get("FECHA", [])
    for i in range(len(cols)):
        cap, vol = _num(table["AGUA_TOTAL"][i]), _num(table["AGUA_ACTUAL"][i])
        if not cols[i] or cap is None or vol is None or cap <= 0:
            continue
        out.append({"date": cols[i][:10], "ambito": (table["AMBITO_NOMBRE"][i] or "").strip(),
                    "name": (table["EMBALSE_NOMBRE"][i] or "").strip(), "capacity_hm3": cap, "volume_hm3": vol,
                    "hydro": str(table["ELECTRICO_FLAG"][i]).startswith("1")})
    return out


def totals(rows: list[dict]) -> dict[str, dict[str, tuple[float, float]]]:
    """{fecha: {ámbito | 'España': (embalsado, capacidad)}}."""
    acc: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))
    for r in rows:
        for key in (r["ambito"], NATIONAL):
            a = acc[r["date"]][key]
            a[0] += r["volume_hm3"]
            a[1] += r["capacity_hm3"]
    return {d: {k: (v[0], v[1]) for k, v in by.items()} for d, by in acc.items()}


def _pct(vol: float | None, cap: float | None) -> float | None:
    return None if vol is None or not cap else round(100 * vol / cap, 1)


def _closest(dates: list[str], target: date) -> str | None:
    best = min(dates, key=lambda d: abs((date.fromisoformat(d) - target).days), default=None)
    return best if best and abs((date.fromisoformat(best) - target).days) <= SAME_WEEK_DAYS else None


def _same_week(dates: list[str], ref: date, years_back: int) -> str | None:
    try:
        target = ref.replace(year=ref.year - years_back)
    except ValueError:                       # 29 de febrero
        target = ref.replace(year=ref.year - years_back, day=28)
    return _closest(dates, target)


def summary(rows: list[dict]) -> dict[str, Any]:
    """Último boletín por cuenca, total nacional y por embalse, con comparaciones (semana, año y media de 10 años)."""
    tot = totals(rows)
    dates = sorted(tot)
    if not dates:
        return {"date": None, "national": None, "ambitos": [], "reservoirs": []}
    last = dates[-1]
    ref = date.fromisoformat(last)
    prev = dates[-2] if len(dates) > 1 else None
    year_ago = _same_week(dates, ref, 1)
    past = [d for d in (_same_week(dates, ref, k) for k in range(1, MEAN_YEARS + 1)) if d]

    def block(key: str) -> dict[str, Any] | None:
        if key not in tot[last]:
            return None
        vol, cap = tot[last][key]
        pct = _pct(vol, cap)
        prev_pct = _pct(*tot[prev][key]) if prev and key in tot[prev] else None
        ly = _pct(*tot[year_ago][key]) if year_ago and key in tot[year_ago] else None
        hist = [_pct(*tot[d][key]) for d in past if key in tot[d]]
        mean = round(sum(hist) / len(hist), 1) if len(hist) >= 5 else None
        return {"name": key, "slug": slug(key), "volume_hm3": round(vol, 1), "capacity_hm3": round(cap, 1),
                "pct": pct, "week_change_pct": None if prev_pct is None else round(pct - prev_pct, 1),
                "last_year_pct": ly, "mean10_pct": mean, "years_in_mean": len(hist)}

    ambitos = sorted({r["ambito"] for r in rows if r["date"] == last})
    by_res_prev = {(r["ambito"], r["name"]): r for r in rows if r["date"] == prev}
    by_res_ly = {(r["ambito"], r["name"]): r for r in rows if r["date"] == year_ago}
    reservoirs = []
    for r in rows:
        if r["date"] != last:
            continue
        p, y = by_res_prev.get((r["ambito"], r["name"])), by_res_ly.get((r["ambito"], r["name"]))
        pct = _pct(r["volume_hm3"], r["capacity_hm3"])
        reservoirs.append({"name": r["name"], "ambito": r["ambito"], "ambito_slug": slug(r["ambito"]),
                           "capacity_hm3": r["capacity_hm3"], "volume_hm3": r["volume_hm3"], "pct": pct,
                           "week_change_hm3": None if not p else round(r["volume_hm3"] - p["volume_hm3"], 1),
                           "last_year_pct": None if not y else _pct(y["volume_hm3"], y["capacity_hm3"]),
                           "hydro": r["hydro"]})
    reservoirs.sort(key=lambda x: (x["ambito"], -x["capacity_hm3"]))
    return {"date": last, "previous_date": prev, "last_year_date": year_ago, "national": block(NATIONAL),
            "ambitos": [b for b in (block(a) for a in ambitos) if b], "reservoirs": reservoirs}


def series_points(rows: list[dict]) -> list[tuple[str, str, float, float]]:
    """(clave, fecha, % lleno, hm³) de cada cuenca y del total, para guardar la historia semanal."""
    out = []
    for d, by in totals(rows).items():
        for key, (vol, cap) in by.items():
            out.append((slug(key), d, _pct(vol, cap), round(vol, 1)))
    return out
