"""docker-compose.yml: un solo contenedor, coherente con la imagen y sin privilegios."""

import yaml

from conftest import ROOT


def test_compose_is_one_unprivileged_container():
    cfg = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert list(cfg["services"]) == ["otea"]
    s = cfg["services"]["otea"]
    assert s["image"] == "ghcr.io/jjstudio-dev/otea:latest"
    assert "build" not in s and s["restart"] == "unless-stopped"
    assert not {"privileged", "network_mode", "env_file"} & set(s)
    assert {"PUID", "PGID", "TZ"} <= set(s["environment"])
    assert s["environment"]["DT_PASSWORD"] == "${OTEA_PASSWORD:-}"      # sin claves fijas
    assert {v.rsplit(":", 1)[1] for v in s["volumes"]} == {"/data", "/config"} and "docker.sock" not in str(s)
    assert "8321" in str(s["ports"]) and "8000" in str(s["ports"])
