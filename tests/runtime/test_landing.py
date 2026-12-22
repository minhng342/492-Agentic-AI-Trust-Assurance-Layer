"""descend_before_landing retries once on lost telemetry; the land timeout grows with height;
a drone never lands in a pad zone a teammate holds."""
import asyncio
from types import SimpleNamespace

import pytest

from atal.core.action import ActionType, CommandResult, CommandStatus
from atal.core.telemetry import ValidationStatus
from atal.runtime import rates
from atal.runtime.landing import clear_pads, descend_before_landing, land_timeout_s
from atal.runtime.rates import Timing


class _Recorder:
    def __init__(self):
        self.events = []

    def record(self, kind, **fields):
        self.events.append((kind, fields))


def _result(status, code):
    return CommandResult(request_id="r", vehicle_id="Drone2",
                         action_type=ActionType.CHANGE_ALTITUDE, status=status,
                         reason_code=code)


class _Flight:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    async def change_altitude(self, vid, alt, reason=""):
        self.calls.append((vid, alt))
        return self.results.pop(0)


def _ctx(flight=None, snap=None):
    adapter = SimpleNamespace(get_snapshot=lambda vid: snap)
    return SimpleNamespace(flight=flight, recorder=_Recorder(), log=lambda s: None,
                           timing=Timing(speedup=1000.0), adapter=adapter)


DRONE = SimpleNamespace(vehicle_id="Drone2", launch_altitude_m=120.0)
LOST = _result(CommandStatus.FAILED, "telemetry_lost")
OK = _result(CommandStatus.SUCCEEDED, "completed")


def test_a_descent_lost_to_invalid_telemetry_is_retried_once():
    ctx = _ctx(_Flight(LOST, OK))
    assert asyncio.run(descend_before_landing(ctx, DRONE)) == "succeeded"
    assert ctx.flight.calls == [("Drone2", 121.5), ("Drone2", 121.5)]
    assert [f["attempt"] for _, f in ctx.recorder.events] == [1, 2]


def test_the_retry_happens_only_once():
    ctx = _ctx(_Flight(LOST, LOST))
    assert asyncio.run(descend_before_landing(ctx, DRONE)) == "failed"
    assert len(ctx.flight.calls) == 2


def test_other_descent_failures_are_not_retried():
    ctx = _ctx(_Flight(_result(CommandStatus.TIMED_OUT, "settle_timeout")))
    assert asyncio.run(descend_before_landing(ctx, DRONE)) == "timed_out"
    assert len(ctx.flight.calls) == 1


def _snap(alt, status=ValidationStatus.VALID):
    return SimpleNamespace(altitude_local_m=alt, validation_status=status)


def test_land_timeout_is_the_floor_just_above_the_pad():
    assert land_timeout_s(_ctx(snap=_snap(121.5)), DRONE) == rates.LAND_TIMEOUT_MIN_S


def test_land_timeout_grows_with_height_after_a_failed_descent():
    # the 2026-11-13 live case: Drone2 left 160 m above its pad by a failed descent
    t = land_timeout_s(_ctx(snap=_snap(280.0)), DRONE)
    assert t == 160.0 / rates.LAND_SPEED_FLOOR_MPS + rates.LAND_TIMEOUT_MARGIN_S
    assert t > rates.LAND_TIMEOUT_MIN_S


def test_land_timeout_with_unknown_height_is_the_floor():
    assert land_timeout_s(_ctx(snap=None), DRONE) == rates.LAND_TIMEOUT_MIN_S
    assert land_timeout_s(_ctx(snap=_snap(280.0, ValidationStatus.STALE)),
                          DRONE) == rates.LAND_TIMEOUT_MIN_S


def test_under_a_landing_reservation_the_land_timeout_is_its_validity_left_and_no_more():
    rec = SimpleNamespace(landing_validity_left_s=lambda: 40.0)
    drone = SimpleNamespace(vehicle_id="Drone2", launch_altitude_m=120.0, recovery=rec)
    ctx = _ctx(snap=_snap(280.0))
    ctx.timing = Timing(speedup=1.0)
    assert land_timeout_s(ctx, drone) == 40.0      # not the 190 s the height would give
    rec.landing_validity_left_s = lambda: 0.0      # overran into a keep-out: no land time
    assert land_timeout_s(ctx, drone) == 0.0


def test_without_a_landing_reservation_the_height_sized_timeout_applies():
    rec = SimpleNamespace(landing_validity_left_s=lambda: None)
    drone = SimpleNamespace(vehicle_id="Drone2", launch_altitude_m=120.0, recovery=rec)
    assert land_timeout_s(_ctx(snap=_snap(280.0)), drone) == 190.0


# ------------------------------------------------------------ contingency labels
class _Pads:
    def __init__(self, holder, grant):
        self.holder, self.grant, self.waits = holder, grant, 0

    def inside(self, xy):
        return abs(xy[0]) + abs(xy[1]) <= 18.0

    async def acquire(self, vid, timeout_s):
        self.waits += 1
        return self.grant


def _pad_ctx(xy):
    snap = SimpleNamespace(position_ned_m=SimpleNamespace(x=xy[0], y=xy[1]),
                           validation_status=ValidationStatus.VALID)
    return _ctx(snap=snap)


def _team_drone():
    async def leave():
        return True
    return SimpleNamespace(vehicle_id="Drone2", cleanup=None,
                           sector_executor=SimpleNamespace(leave_pad_zone=leave))


def test_a_dropout_outside_the_zone_while_a_teammate_holds_it_is_not_a_pad_zone_timeout():
    # 2026-11-13 offline dropout (corner slowdown on, seed 43): Drone2 failed 25.8 m out,
    # outside the 18 m zone, never waited; Drone3 held the zone
    ctx, pads, res = _pad_ctx((0.0, 25.8)), _Pads("Drone3", grant=False), {}
    asyncio.run(clear_pads(ctx, pads, 3, _team_drone(), res))
    assert res["contingency"] == "not_home" and pads.waits == 0
    rec = next(f for k, f in ctx.recorder.events if k == "contingency_landing")
    assert rec["held_by"] == "Drone3" and rec["inside_zone"] is False


def test_a_wait_for_the_zone_that_times_out_is_a_pad_zone_timeout():
    ctx, pads, res = _pad_ctx((0.0, 11.0)), _Pads("Drone3", grant=False), {}
    drone = _team_drone()

    async def leave():
        ctx.adapter.get_snapshot("Drone2").position_ned_m.y = 20.0
        return True
    drone.sector_executor.leave_pad_zone = leave
    assert asyncio.run(clear_pads(ctx, pads, 3, drone, res))
    assert res["contingency"] == "pad_zone_timeout" and pads.waits == 1


def test_a_return_that_timed_out_on_the_way_home_keeps_its_label():
    ctx, pads, res = _pad_ctx((0.0, 25.0)), _Pads("Drone3", grant=False), {}
    res["planner"] = SimpleNamespace(return_home="pad_zone_timeout")
    asyncio.run(clear_pads(ctx, pads, 3, _team_drone(), res))
    assert res["contingency"] == "pad_zone_timeout"


def test_getting_the_zone_is_no_contingency():
    ctx, pads, res = _pad_ctx((0.0, 11.0)), _Pads(None, grant=True), {}
    asyncio.run(clear_pads(ctx, pads, 3, _team_drone(), res))
    assert "contingency" not in res


# ------------------------------------------------------------ an occupied pad zone
def _fly_with_the_zone_held(at, leave, error=False, managed=False, valid=True,
                            stalled=False, holder="Drone2"):
    """Drone1's whole flight. Its search ends (or fails) at `at`, 10 m up, while `holder`
    holds the pad zone. `leave` is what leaving the zone answers, or raises. From then on
    readings are marked stale (valid=False) or raise (stalled=True)."""
    from atal.flight.executor import ProjectAirSimExecutor
    from atal.flight.pad_zone import PadZone
    from atal.runtime.landing import fly_team_drone
    from atal.simulation.airsim import SimStalled
    from atal.simulation.kinematic_sim import KinematicSim
    sim = KinematicSim({"Drone1": (0.0, 0.0)}, speedup=200)
    zone, timing, real = PadZone((0.0, 0.0), 10.0), Timing(speedup=200.0), sim.get_snapshot
    asked = []

    async def search():
        await (await sim.drone("Drone1").move_to_position_async(*at, -10.0, 5.0))
        if stalled:
            def no_snapshot(vid):
                raise SimStalled("snapshot timeout")
            sim.get_snapshot = no_snapshot
        elif not valid:
            sim.get_snapshot = lambda vid: real(vid).model_copy(
                update={"validation_status": ValidationStatus.STALE})
        if error:
            raise RuntimeError("planner failed")
        return SimpleNamespace(outcome="done", reason="", return_home="pad_zone_timeout")

    async def leave_pad_zone():
        if isinstance(leave, Exception):
            raise leave
        return leave

    async def clear_landing(**_):
        asked.append("landing")
        return False

    async def startup(vid):
        return "granted"
    airspace = SimpleNamespace(startup=startup, manager=SimpleNamespace(
        reservations={}, now=0.0)) if managed else None
    drone = SimpleNamespace(
        vehicle_id="Drone1", launch_altitude_m=0.0, planner=SimpleNamespace(run=search),
        sector_executor=SimpleNamespace(leave_pad_zone=leave_pad_zone),
        coordinator=SimpleNamespace(),
        cleanup=SimpleNamespace(pad_zone_wait_s=lambda: 0.01, start=lambda: 0.0,
                                started_at=None, deadline=None),
        recovery=SimpleNamespace(outcome=None, landing_wait=None, clear_landing=clear_landing,
                                 landing_validity_left_s=lambda: None))
    ctx = SimpleNamespace(adapter=sim, timing=timing, log=lambda s: None,
                          recorder=_Recorder(), flight=ProjectAirSimExecutor(sim))
    res = {}

    async def go():
        assert await zone.acquire(holder)
        await fly_team_drone(ctx, zone, 2, drone, res, airspace=airspace)
    asyncio.run(go())
    assert zone.holder == holder or res["shutdown"].disarmed
    return res, real("Drone1"), dict(ctx.recorder.events), asked


@pytest.mark.parametrize("managed", [False, True])
@pytest.mark.parametrize("error", [False, True])
@pytest.mark.parametrize("leave", [False, RuntimeError("no way out")])
def test_a_drone_stuck_in_an_occupied_pad_zone_does_not_land(leave, error, managed):
    res, end, events, asked = _fly_with_the_zone_held((3.0, 0.0), leave, error, managed)
    assert end.altitude_local_m == pytest.approx(10.0, abs=0.5)
    assert res["shutdown"].landing_not_cleared and not res["shutdown"].disarmed
    assert res["descend"] == "not_cleared" and not asked
    assert "landing_not_cleared" in events and "contingency_landing" not in events


def test_a_drone_without_a_valid_position_does_not_land_while_the_zone_is_held():
    # really outside the zone, but nothing confirms it
    res, end, _, _ = _fly_with_the_zone_held((30.0, 0.0), False, valid=False)
    assert end.altitude_local_m == pytest.approx(10.0, abs=0.5)
    assert res["shutdown"].landing_not_cleared and not res["shutdown"].disarmed


@pytest.mark.parametrize("error", [False, True])
def test_a_drone_outside_the_occupied_zone_still_lands_there(error):
    res, end, events, _ = _fly_with_the_zone_held((30.0, 0.0), False, error)
    assert res["shutdown"].disarmed and end.altitude_local_m == pytest.approx(0.0, abs=0.1)
    assert events["contingency_landing"]["inside_zone"] is False


@pytest.mark.parametrize("managed", [False, True])
def test_a_refused_drone_still_hovers_when_readings_raise(managed):
    res, end, events, asked = _fly_with_the_zone_held((3.0, 0.0), False, managed=managed,
                                                      stalled=True)
    report = res["shutdown"]
    assert report.landing_not_cleared and not report.disarmed and not asked
    assert "hover: ok" in report.steps and "shutdown" in events
    assert res["descend"] == "not_cleared"
    assert end.altitude_local_m == pytest.approx(10.0, abs=0.5)


def test_a_drone_holding_the_zone_still_lands_when_readings_raise():
    # allowed to land, so it does; without a reading it is never disarmed
    res, _, events, _ = _fly_with_the_zone_held((3.0, 0.0), False, stalled=True,
                                                holder="Drone1")
    report = res["shutdown"]
    assert "hover: ok" in report.steps and "land: ok" in report.steps
    assert not report.disarmed and "shutdown" in events


def test_no_drone_waits_for_the_pads_on_a_stalled_simulator():
    # stale readings, and the watchdog has declared the simulator stalled
    ctx, pads = _pad_ctx((0.0, 11.0)), _Pads("Drone3", grant=False)
    ctx.adapter.get_snapshot("Drone2").validation_status = ValidationStatus.STALE
    ctx.adapter.stalled = "sim clock stopped"
    waits = []

    async def acquire(vid, timeout_s):
        waits.append(timeout_s)
        return False
    pads.acquire = acquire
    assert not asyncio.run(clear_pads(ctx, pads, 3, _team_drone(), {}))
    assert waits == [0.0]
