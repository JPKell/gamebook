"""The Turnstile token lookup must not deadlock when service code runs inside Database.run."""

import asyncio
import time

from sqlalchemy.util import greenlet_spawn

from gamebook.api.deps import blocking_resolver


async def _token() -> str:
    await asyncio.sleep(0)
    return "fresh"


async def test_resolver_inside_a_database_step_does_not_block_the_loop():
    resolve = blocking_resolver(_token, asyncio.get_running_loop(), "stale")
    started = time.monotonic()
    assert await greenlet_spawn(resolve) == "fresh"  # how Database.run calls service code
    assert time.monotonic() - started < 2


async def test_resolver_from_a_worker_thread_uses_the_loop():
    resolve = blocking_resolver(_token, asyncio.get_running_loop(), "stale")
    assert await asyncio.to_thread(resolve) == "fresh"


async def test_resolver_on_the_loop_outside_a_greenlet_falls_back():
    resolve = blocking_resolver(_token, asyncio.get_running_loop(), "stale")
    assert resolve() == "stale"
