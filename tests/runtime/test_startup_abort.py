"""A team that cannot be started ends the run instead of waiting forever: the simulator
stalls before the first startup reservation, or one drone is never seen on its pad."""
import asyncio
import json

from atal.runtime import run_team
from atal.simulation.airsim import SimStalled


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
            raise SimStalled("telemetry lost at startup")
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
                raise SimStalled("no telemetry for this drone")
            return real(vehicle_id)
        mp.setattr(adapter, "get_snapshot", snapshot)

    code, summary = _run(tmp_path, monkeypatch, hide_one)
    assert code == 1 and not summary["all_passed"]
    reasons = " ".join(r for run in summary["runs"] for r in run["fail_reasons"])
    assert "no fresh ground sample" in reasons, reasons
