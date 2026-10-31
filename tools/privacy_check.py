"""Comprueba que un directorio que se va a publicar no revela lugares personales ni API keys.

Uso: python tools/privacy_check.py <dir> [<dir>…]      (sale con 1 si encuentra algo)

Busca, también dentro de los .gz:
- los lugares excluidos de infrastructure/pages/pages.yaml (`privacy`): id y site_key en todo el texto,
  coordenadas como pareja lat/lon cercana, y el nombre solo en los campos de lugares vigilados;
- el valor de cada secreto: los ficheros de DT_SECRETS_DIR (o secrets/) y las variables DT_*_KEY/TOKEN/PASSWORD
  del entorno, en claro, URL-encoded y en base64, y parámetros de key con valor (`api_key=…`, `MAP_KEY/…`).
Nunca imprime un secreto: solo dónde aparece y de qué tipo es.
"""

import base64
import gzip
import os
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from pages_common import ROOT, load_config  # noqa: E402

TEXT_SUFFIXES = {".json", ".geojson", ".csv", ".sql", ".html", ".js", ".css", ".txt", ".md", ".yaml", ".yml", ".xml",
                 ".webmanifest", ".svg", ".map"}
KEY_PARAM = re.compile(r"(?i)\b(api[_-]?key|apikey|access[_-]?token|token|map_key|key)=([A-Za-z0-9_\-]{16,})")
FIRMS_PATH = re.compile(r"/api/area/csv/([0-9a-f]{32})/")


def _variants(value: str) -> set[str]:
    out = {value, urllib.parse.quote(value, safe=""), base64.b64encode(value.encode()).decode().rstrip("=")}
    return {v for v in out if len(v) >= 8}


def load_secrets() -> dict[str, str]:
    """{nombre: valor} de los secretos que no pueden salir nunca."""
    found: dict[str, str] = {}
    dirs = [Path(os.environ["DT_SECRETS_DIR"])] if os.environ.get("DT_SECRETS_DIR") else []
    dirs.append(ROOT / "secrets")
    for d in dirs:
        if d.is_dir():
            for f in d.iterdir():
                if f.is_file():
                    v = f.read_text(encoding="utf-8", errors="ignore").strip()
                    if len(v) >= 8:
                        found[f"secreto {f.name}"] = v
    for k, v in os.environ.items():
        if k.startswith("DT_") and re.search(r"KEY|TOKEN|PASSWORD|SECRET", k) and len(v.strip()) >= 8:
            found[f"variable {k}"] = v.strip()
    return found


def _number_re(value: float, decimals: int) -> str:
    """El número con esos decimales y ceros opcionales al final: 39.5 → 39.5, 39.50…; 10.0 → 10, 10.0…"""
    base = f"{value:.{decimals}f}".rstrip("0").rstrip(".")
    tail = "0*" if "." in base else r"(?:\.0*)?"
    return rf"(?<![\d.]){re.escape(base)}{tail}(?![\d])"


def _point_patterns(points: list[list[float]]) -> list[re.Pattern]:
    pats = []
    for lat, lon in points:
        for nd in (2, 3, 4):
            la, lo = _number_re(lat, nd), _number_re(lon, nd)
            # lat … lon o lon … lat (GeoJSON), separados por poco texto sin cifras (claves, comas, espacios)
            pats.append(re.compile(rf"{la}[^\d\-]{{1,24}}{lo}|{lo}[^\d\-]{{1,24}}{la}"))
    return pats


def _iter_texts(root: Path):
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        name = p.name[:-3] if p.name.endswith(".gz") else p.name
        if Path(name).suffix.lower() not in TEXT_SUFFIXES:
            continue
        raw = p.read_bytes()
        if p.name.endswith(".gz"):
            raw = gzip.decompress(raw)
        yield p, raw.decode("utf-8", errors="ignore")


def _location_fields(path: Path, text: str) -> str:
    """El texto donde un nombre de lugar vigilado delataría: la tabla locations y las listas de lugares."""
    rel = path.as_posix()
    if "/locations" in rel or path.name in ("static.json", "locations.json"):
        return text
    # Respuestas que llevan su lugar dentro: {"location": {"name": …}} o "location_name"
    return "\n".join(m.group(0) for m in re.finditer(r'"(?:location_name|location)"\s*:\s*(?:"[^"]*"|\{[^}]*\})',
                                                     text))


def scan(roots: list[Path], config: dict | None = None, secrets: dict[str, str] | None = None) -> list[str]:
    priv = (config or load_config()).get("privacy", {})
    strong = {s for s in priv.get("exclude_sites", []) + priv.get("exclude_location_ids", []) if s}
    names = [re.compile(rf"(?i)\b{re.escape(n)}\b") for n in priv.get("exclude_location_names", [])]
    points = _point_patterns(priv.get("exclude_points", []))
    secret_vals = {name: _variants(v) for name, v in (secrets if secrets is not None else load_secrets()).items()}
    sanitized = {re.sub(r"[^0-9A-Za-z]", "_", s) for s in strong}
    problems = []
    for root in roots:
        for path in sorted(root.rglob("*")):        # también los nombres: una carpeta puede delatar un lugar
            rel = path.relative_to(root).as_posix()
            if any(s in rel for s in strong | sanitized) or any(n.search(rel) for n in names):
                problems.append(f"{rel}: el nombre del fichero o carpeta revela un lugar excluido")
        for path, text in _iter_texts(root):
            where = path.relative_to(root).as_posix()
            problems += [f"{where}: lugar excluido ({s})" for s in strong if s in text]
            problems += [f"{where}: coordenadas de un lugar excluido" for p in points if p.search(text)][:1]
            loc_text = _location_fields(path, text)
            problems += [f"{where}: nombre de un lugar excluido en un lugar vigilado" for n in names if n.search(loc_text)]
            for name, variants in secret_vals.items():
                if any(v in text for v in variants):
                    problems.append(f"{where}: aparece el valor de {name}")
            if KEY_PARAM.search(text) or FIRMS_PATH.search(text):
                problems.append(f"{where}: parámetro de API key con valor")
    return problems


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # consola de Windows (cp1252)
    roots = [Path(a) for a in (argv if argv is not None else sys.argv[1:])]
    if not roots:
        print(__doc__)
        return 2
    problems = scan(roots)
    for p in problems:
        print("✗", p)
    print(f"privacy_check: {len(problems)} problema(s) en {', '.join(str(r) for r in roots)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
