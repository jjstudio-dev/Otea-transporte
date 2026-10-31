import asyncio
from datetime import UTC, datetime

from dash_core.cron import parse_cron
from dash_core.plugins.base import TaskSpec
from dash_core.scheduler import InProcessScheduler, cron_matches


def test_cron_matches():
    every10 = parse_cron("*/10 * * * *")
    assert cron_matches(every10, datetime(2026, 10, 19, 12, 20, tzinfo=UTC))
    assert not cron_matches(every10, datetime(2026, 10, 19, 12, 21, tzinfo=UTC))
    monday3 = parse_cron("0 3 * * 1")
    assert cron_matches(monday3, datetime(2026, 10, 19, 3, 0, tzinfo=UTC))      # 19-10-2026 es lunes
    assert not cron_matches(monday3, datetime(2026, 10, 20, 3, 0, tzinfo=UTC))


async def test_trigger_runs_once_and_records_failures():
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow():
        started.set()
        await release.wait()

    async def broken():
        raise RuntimeError("boom")

    s = InProcessScheduler([TaskSpec("p.slow", slow, None), TaskSpec("p.broken", broken, None)])
    assert s.trigger("p.slow") is True
    await started.wait()
    assert s.trigger("p.slow") is False          # no solapa ejecuciones
    release.set()
    s.trigger("p.broken")
    await asyncio.sleep(0.05)
    assert s.last_runs["p.slow"]["ok"] is True
    assert s.last_runs["p.broken"] == {**s.last_runs["p.broken"], "ok": False, "error": "boom"}
    await s.stop()
