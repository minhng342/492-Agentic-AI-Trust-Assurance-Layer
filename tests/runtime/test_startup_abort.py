"""A team that cannot be started ends the run instead of waiting forever: the simulator
stalls before the first startup reservation, or one drone is never seen on its pad."""
import asyncio
import json

from atal.runtime import run_team


def _run(tmp_path, monkeypatch, break_adapter, live_watchdog=False):
    original = run_team.start_background

    def start(ctx, team, mission):
        break_adapter(ctx.adapter, monkeypatch)
        if not live_watchdog:
            return original(ctx, team, mission)
        with monkeypatch.context() as patch:          # the live stall watchdog runs too
            patch.setattr(ctx.args, "offline", False)
            return original(ctx, team, mission)

    monkeypatch.setattr(run_team, "start_background", start)
    args = run_team.parse_args(["--offline", "--speedup", "100", "--runs", "1",
                                "--out", str(tmp_path)])

    async def go():
        task = asyncio.create_task(run_team.main(args))
        done, _ = await asyncio.wait([task], timeout=20)
        if not done:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise AssertionError("the run did not end")
        return task.result()

    code = asyncio.run(go())
    return code, json.loads(next(tmp_path.glob("*/batch_summary.json")).read_text())


def test_a_simulator_stall_before_startup_ends_the_run(tmp_path, monkeypatch):
    def stall(adapter, mp):
        def no_snapshot(vehicle_id):
            raise RuntimeError("telemetry lost at startup")
        adapter.stalled = "telemetry lost at startup"
        mp.setattr(adapter, "get_snapshot", no_snapshot)

    code, summary = _run(tmp_path, monkeypatch, stall, live_watchdog=True)
    assert code == 1
    assert summary["stalled_runs"] == [0] and summary["baseline"]["runs"] == 0
    assert not summary["all_passed"]


def test_a_drone_never_seen_on_its_pad_ends_the_run(tmp_path, monkeypatch):
    def hide_one(adapter, mp):
        real = adapter.get_snapshot
        first = adapter.vehicle_ids[0]

        def snapshot(vehicle_id):
            if vehicle_id == first:
                raise RuntimeError("no telemetry for this drone")
            return real(vehicle_id)
        mp.setattr(adapter, "get_snapshot", snapshot)

    code, summary = _run(tmp_path, monkeypatch, hide_one)
    assert code == 1 and not summary["all_passed"]
    reasons = " ".join(r for run in summary["runs"] for r in run["fail_reasons"])
    assert "no fresh ground sample" in reasons, reasons


# ------------------------------------------------------------ the startup queue itself
from unittest.mock import Mock  # noqa: E402

import pytest  # noqa: E402

from atal.core.mission import load_mission  # noqa: E402
from atal.runtime.airspace import GROUND_WAIT_S, StartupAborted, TeamAirspace  # noqa: E402
from atal.runtime.rates import Timing  # noqa: E402
from atal.simulation.kinematic_sim import KinematicSim  # noqa: E402

PADS = {"Drone1": (0, -3), "Drone2": (0, 0), "Drone3": (0, 3)}


def _airspace(speedup=50):
    mission = load_mission("bundled:missions/sar/mission_dev.yaml")
    return TeamAirspace.build(mission, list(PADS), Mock(), Timing(speedup), 600)


def _stall(sim, why):
    sim.stalled = why
    sim.get_snapshot = Mock(side_effect=RuntimeError(why))


def test_a_drone_waiting_in_the_startup_queue_stops_when_the_simulator_stalls():
    async def check():
        air, stop = _airspace(), asyncio.Event()
        with KinematicSim(PADS, speedup=50) as sim:
            survey = air.survey(sim, stop)
            waiting = asyncio.create_task(air.startup("Drone1"))   # lowest level: last
            try:
                assert await asyncio.wait_for(air.startup("Drone3"), timeout=4) is not None
                assert not waiting.done()
                _stall(sim, "lost telemetry after the first grant")
                with pytest.raises(StartupAborted):
                    await asyncio.wait_for(waiting, timeout=2)
            finally:
                stop.set()
                await asyncio.gather(waiting, survey, return_exceptions=True)

    asyncio.run(check())


def test_cached_ground_samples_do_not_start_a_drone_after_a_stall():
    async def check():
        air, stop = _airspace(), asyncio.Event()
        with KinematicSim(PADS, speedup=50) as sim:
            survey = air.survey(sim, stop)
            try:
                async with asyncio.timeout(2):
                    while not all(air.manager.fresh(v) for v in PADS):
                        await asyncio.sleep(0.01)
                _stall(sim, "lost telemetry after the first ground samples")
                with pytest.raises(StartupAborted):
                    await asyncio.wait_for(air.startup("Drone3"), timeout=2)
                assert not any(r.state.value == "active" for r in air.manager.reservations.values())
            finally:
                stop.set()
                await survey

    asyncio.run(check())


def test_the_ground_wait_is_measured_in_sim_time():
    async def check():
        air, stop = _airspace(speedup=100), asyncio.Event()
        with KinematicSim(PADS, speedup=100) as sim:
            real = sim.get_snapshot

            def snapshot(vid):
                if vid == "Drone1":
                    raise RuntimeError("no telemetry for this drone")
                return real(vid)
            sim.get_snapshot = snapshot
            first, update = [], air.manager.update

            def record_first(now, samples):
                first.append(now)
                return update(now, samples)
            air.manager.update = record_first
            survey = air.survey(sim, stop)
            try:
                with pytest.raises(StartupAborted, match="sim s"):
                    await asyncio.wait_for(air.startup("Drone3"), timeout=10)
                assert GROUND_WAIT_S <= air.manager.now - first[0] < GROUND_WAIT_S + 5
            finally:
                stop.set()
                await survey

    asyncio.run(check())


def test_no_drone_takes_off_after_a_stall_and_every_drone_task_ends(tmp_path, monkeypatch):
    from atal.runtime import landing
    original, attempts = TeamAirspace.survey, []

    def survey(air, adapter, stop):
        update = air.manager.update

        def stall_once_all_grounded(now, samples):
            out = update(now, samples)
            if len(samples) == 3 and all(s.grounded for s in samples.values()):
                _stall(adapter, "stall after the first full ground sample")
            return out
        monkeypatch.setattr(air.manager, "update", stall_once_all_grounded)
        return original(air, adapter, stop)

    async def no_takeoff(adapter, vid, recorder, timeout_s):
        attempts.append(vid)
        raise RuntimeError("takeoff intercepted by the test")

    monkeypatch.setattr(TeamAirspace, "survey", survey)
    monkeypatch.setattr(landing, "takeoff", no_takeoff)

    async def go():
        args = run_team.parse_args(["--offline", "--runs", "1", "--out", str(tmp_path)])
        assert await asyncio.wait_for(run_team.main(args), timeout=10) == 1
        left = [t.get_coro().__qualname__ for t in asyncio.all_tasks()
                if t is not asyncio.current_task() and not t.cancelling()]
        assert not left, left                    # no drone is left waiting to start

    asyncio.run(go())
    assert not attempts


def test_leaving_the_roster_after_touchdown_does_not_wait_on_a_stalled_simulator():
    from types import SimpleNamespace

    from atal.runtime.airspace import TeamAirspace
    from atal.runtime.rates import Timing

    class Manager:                    # sim time stopped and the drone never seen grounded
        now = 10.0

        def leave_roster(self, vid, disarmed):
            return False

    airspace = TeamAirspace(Manager(), None, ["Drone1"], Timing(), None, None)
    airspace._adapter = SimpleNamespace(stalled="sim clock stopped after touchdown")
    left = asyncio.run(asyncio.wait_for(airspace.landed("Drone1", disarmed=True), 5))
    assert left is False


def test_a_simulator_stall_while_waiting_to_land_ends_the_run(tmp_path, monkeypatch):
    from atal.flight.recovery import Recovery

    clear = Recovery.clear_landing
    frozen = []

    async def freeze_then_clear(self, *args, **kwargs):
        if not frozen:                # the first drone to ask for its landing stops the sim
            adapter = self.flight.adapter
            poses = adapter.latest_poses()
            adapter.stalled = "sim clock stopped at landing"

            def no_snapshot(vehicle_id):
                raise RuntimeError(adapter.stalled)
            monkeypatch.setattr(adapter, "latest_poses", lambda: poses)
            monkeypatch.setattr(adapter, "get_snapshot", no_snapshot)
            frozen.append(True)
        return await clear(self, *args, **kwargs)

    monkeypatch.setattr(Recovery, "clear_landing", freeze_then_clear)
    code, summary = _run(tmp_path, monkeypatch, lambda adapter, mp: None, live_watchdog=True)
    assert frozen and code == 1
    assert summary["stalled_runs"] == [0] and not summary["all_passed"]
