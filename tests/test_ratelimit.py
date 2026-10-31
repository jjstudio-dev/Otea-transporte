from dash_core.ratelimit import WeightedRateLimiter


class FakeClock:
    def __init__(self):
        self.t = 1000.0
        self.slept = []

    def __call__(self):
        return self.t

    async def sleep(self, s):
        self.slept.append(round(s, 2))
        self.t += s


async def test_weighted_window_waits_when_full():
    clock = FakeClock()
    lim = WeightedRateLimiter(500, 60, clock=clock, sleep=clock.sleep)
    await lim.acquire(300)
    await lim.acquire(150)
    assert clock.slept == [] and lim.used() == 450
    await lim.acquire(200)                     # 650 > 500: espera a que caduque la primera
    assert clock.slept == [60.05] and lim.used() == 200   # 300 y 150 (mismo instante) ya caducaron


async def test_single_call_bigger_than_limit_is_allowed_alone():
    clock = FakeClock()
    lim = WeightedRateLimiter(100, 60, clock=clock, sleep=clock.sleep)
    await lim.acquire(250)
    assert clock.slept == []


async def test_replay_mode_never_waits(monkeypatch):
    from dash_core.ratelimit import WeightedRateLimiter

    async def no_sleep(_):
        raise AssertionError("en modo replay no se espera")

    monkeypatch.setenv("DT_HTTP_REPLAY", "fixtures")
    rl = WeightedRateLimiter(1, 60, sleep=no_sleep)
    for _ in range(5):
        await rl.acquire(1)


async def test_reserve_keeps_room_for_priority_calls():
    clock = FakeClock()
    lim = WeightedRateLimiter(100, 60, reserve=0.1, clock=clock, sleep=clock.sleep)
    await lim.acquire(85)
    await lim.acquire(5)                       # 90 = límite normal (100 - 10 % de reserva)
    assert clock.slept == []
    await lim.acquire(1, priority=True)        # lo interactivo usa la reserva sin esperar
    await lim.acquire(9, priority=True)
    assert clock.slept == [] and lim.used() == 100


async def test_priority_does_not_queue_behind_waiting_backfill():
    import asyncio

    real_sleep = asyncio.sleep
    t = {"now": 1000.0}

    async def slow_sleep(s):                   # el relleno queda dormido con el lock tomado
        await real_sleep(0.05)
        t["now"] += s

    lim = WeightedRateLimiter(100, 60, reserve=0.1, clock=lambda: t["now"], sleep=slow_sleep)
    await lim.acquire(90)
    backfill = asyncio.create_task(lim.acquire(50))   # no cabe: espera 60 s con el lock tomado
    await real_sleep(0.01)
    assert lim._lock.locked()
    await asyncio.wait_for(lim.acquire(1, priority=True), timeout=0.5)   # no espera al lock
    await backfill


async def test_timeout_raises_instead_of_hanging():
    import pytest

    clock = FakeClock()
    lim = WeightedRateLimiter(10, 3600, clock=clock, sleep=clock.sleep)
    await lim.acquire(10)
    with pytest.raises(TimeoutError):
        await lim.acquire(1, priority=True, max_wait=10)
    assert clock.slept == []


async def test_registry_replay_disables_waits(make_settings, monkeypatch):
    from dash_core import ratelimit
    from dash_core.plugins.registry import PluginRegistry

    monkeypatch.delenv("DT_HTTP_REPLAY", raising=False)
    monkeypatch.setattr(ratelimit, "_replay", False)
    PluginRegistry(make_settings(http_replay="fixtures"), store=None, bus=None, cache=None)

    async def no_sleep(_):
        raise AssertionError("en modo replay no se espera")

    rl = WeightedRateLimiter(1, 60, sleep=no_sleep)
    await rl.acquire(1)
    await rl.acquire(1)
