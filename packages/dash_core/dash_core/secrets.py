import os
from pathlib import Path


class SecretStore:
    """Lee secretos de Docker secrets (/run/secrets/<nombre>) o de DT_SECRET_<NOMBRE>.

    Nunca se registran en logs ni se devuelven por la API.
    """

    def __init__(self, secrets_dir: Path):
        self._dir = secrets_dir

    def get(self, name: str) -> str | None:
        path = self._dir / name
        if path.is_file():
            value = path.read_text(encoding="utf-8").strip()
            return value or None
        return os.environ.get(f"DT_SECRET_{name.upper()}") or None

    def has(self, name: str) -> bool:
        return self.get(name) is not None
