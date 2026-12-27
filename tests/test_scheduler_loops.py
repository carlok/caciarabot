"""One bad morning must not end every future one.

The daily-thought and digest loops run as background tasks. An exception
escaping the job would end the task silently -- no log line, no further
posts, until someone restarts the container -- so each loop has to survive
a failing run and fire again the next time it is due.
"""

import asyncio
import dataclasses

import pytest
from caciarabot.digest import digest as digest_module
from caciarabot.llm import scheduler


async def _drive(loop_fn, monkeypatch, make_runtime, module, job_name: str, seconds_name: str):
    """Runs the loop with zero delay; the first job run raises, later ones count."""
    runs: list[int] = []
    second_run = asyncio.Event()

    async def flaky_job(_bot, _runtime):
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("boom")
        second_run.set()

    monkeypatch.setattr(module, job_name, flaky_job)
    monkeypatch.setattr(module, seconds_name, lambda *_a, **_k: 0)

    task = asyncio.create_task(loop_fn(object(), make_runtime()))
    try:
        await asyncio.wait_for(second_run.wait(), timeout=2)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    return runs


def test_daily_thought_loop_survives_a_failing_run(make_runtime, monkeypatch):
    runs = asyncio.run(
        _drive(
            scheduler.run_daily_thought_loop,
            monkeypatch,
            make_runtime,
            scheduler,
            "post_daily_thought",
            "seconds_until_next",
        )
    )
    assert len(runs) >= 2


def test_digest_loop_survives_a_failing_run(make_runtime, monkeypatch):
    runs = asyncio.run(
        _drive(
            digest_module.run_digest_loop,
            monkeypatch,
            make_runtime,
            digest_module,
            "post_digest",
            "seconds_until_next",
        )
    )
    assert len(runs) >= 2


def test_daily_thought_is_posted_only_while_switched_on(make_runtime, monkeypatch):
    runtime = make_runtime(bot_config={"llm_daily_thought_enabled": False})
    ticks = 0
    posted_on = []

    def next_run(*_args):
        nonlocal ticks
        ticks += 1
        if ticks == 3:
            # the switch is flipped from the chat while the loop is running
            runtime.bot_config = dataclasses.replace(
                runtime.bot_config, llm_daily_thought_enabled=True
            )
        if ticks == 5:
            raise asyncio.CancelledError
        return 0

    async def job(_bot, _runtime):
        posted_on.append(ticks)

    monkeypatch.setattr(scheduler, "seconds_until_next", next_run)
    monkeypatch.setattr(scheduler, "post_daily_thought", job)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scheduler.run_daily_thought_loop(object(), runtime))

    assert posted_on == [3, 4]
