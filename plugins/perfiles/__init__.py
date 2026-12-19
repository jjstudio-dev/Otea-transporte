"""Perfiles visuales del mapa: accesos rápidos que cargan solo unas capas. No activan ni desactivan addons."""

from pathlib import Path

import yaml
from fastapi import APIRouter

from dash_core.sdk import ApiError, CoreContext, Plugin, envelope

SOURCE = "perfiles"
DEFINITIONS = Path(__file__).parent / "perfiles.yaml"


def load_profiles(path: Path = DEFINITIONS) -> dict:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    profiles = [{"id": p["id"], "nombre": p["nombre"], "descripcion": p.get("descripcion", ""),
                 "ly": list(p.get("ly") or []), "ov": list(p.get("ov") or []),
                 "solo_local": list(p.get("solo_local") or [])} for p in raw["perfiles"]]
    return {"default": raw["default"], "perfiles": profiles}


class PerfilesPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self.data = load_profiles()
        router = APIRouter()

        @router.get("/lista", summary="Perfiles visuales: qué capas deja encendidas cada uno")
        async def profiles():
            return envelope(self.data, sources=[SOURCE])

        @router.get("/{profile_id}", summary="Un perfil visual")
        async def profile(profile_id: str):
            found = next((p for p in self.data["perfiles"] if p["id"] == profile_id), None)
            if found is None:
                raise ApiError(404, "NOT_FOUND", f"Perfil desconocido: {profile_id}")
            return envelope(found, sources=[SOURCE])

        ctx.add_router(router)


def create_plugin() -> Plugin:
    return PerfilesPlugin()
