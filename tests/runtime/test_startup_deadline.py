"""The startup ground wait: GROUND_WAIT_S of sim time from the first sample, plus a host
watchdog for a clock that stops advancing."""
import asyncio
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from atal.airspace.transition_manager import Sample
from atal.core.mission import load_mission
from atal.runtime import airspace
from atal.runtime.rates import Timing


def team():
    mission = load_mission("bundled:missions/sar/mission_dev.yaml")
    return airspace.TeamAirspace.build(mission, ["Drone1", "Drone2"], Mock(), Timing(100), 600)


def sample(t, east):
    return Sample(t, 0, east, 0, 0, 0, True)


def test_progress_while_simulator_is_slow():
    async def check():
        air = team()
        clock = SimpleNamespace(seconds=0)
        air.manager.update(0, {"Drone1": sample(0, 0)})
        # Simulate one surveillance update per host second. The clock is advancing
        # and the second drone is seen well before the 30 simulated seconds expire.
        async def tick(_):
            clock.seconds += 1
            t = clock.seconds
            samples = {"Drone1": sample(t, 0)}
            if t >= 7:
                samples["Drone2"] = sample(t, 3)
            air.manager.update(t, samples)

        with patch.object(airspace, "time", SimpleNamespace(monotonic=lambda: clock.seconds)), \
             patch.object(airspace, "asyncio", SimpleNamespace(sleep=tick)):
            assert await air.startup("Drone2") is not None

    asyncio.run(check())


def test_first_complete_ground_sample_after_deadline_is_too_late():
    async def check():
        air = team()
        air.manager.update(0, {"Drone1": sample(0, 0)})
        # The first survey to include Drone2 arrives just after the deadline.
        async def tick(_):
            t = round(air.manager.now + 0.21, 2)
            samples = {"Drone1": sample(t, 0)}
            if t > 30:
                samples["Drone2"] = sample(t, 3)
            air.manager.update(t, samples)

        with patch.object(airspace, "asyncio", SimpleNamespace(sleep=tick)):
            with pytest.raises(airspace.StartupAborted):
                await air.startup("Drone2")

    asyncio.run(check())


def test_a_frozen_clock_still_aborts():
    async def check():
        air = team()
        air.manager.update(0, {"Drone1": sample(0, 0)})
        clock = SimpleNamespace(seconds=0)

        async def tick(_):
            clock.seconds += 1
            assert clock.seconds <= 7, "host watchdog never fired"

        with patch.object(airspace, "time", SimpleNamespace(monotonic=lambda: clock.seconds)), \
             patch.object(airspace, "asyncio", SimpleNamespace(sleep=tick)):
            with pytest.raises(airspace.StartupAborted, match="sim time did not advance"):
                await air.startup("Drone2")

    asyncio.run(check())
