"""The old pilots' events are still readable after the current summary dropped them."""
from pathlib import Path

from atal.runtime.recorder import EvaluationRecorder
from legacy.corridor.mission import MissionPlan
from legacy.summarize_pilot import summarize

MISSIONS = Path(__file__).resolve().parents[1] / "corridor" / "missions"


def test_corridor_summary_accepts_a_corridor_mission(tmp_path):
    plan = MissionPlan.load(MISSIONS / "inspection_5.json")
    rec = EvaluationRecorder(path=tmp_path / "corridor.jsonl", include_git=False,
                             run_config={"script": "test_corridors_live.py",
                                         "mission": plan.model_dump(mode="json")})
    rec.close("finished")
    text = summarize(rec.path)
    assert "complete, outcome finished" in text and "not a search mission" in text
    assert "sectors swept" not in text


def test_pilot_events_follow_the_current_summary(tmp_path):
    rec = EvaluationRecorder(run_config={}, path=tmp_path / "run.jsonl", include_git=False)
    v = {"vehicle_id": "Drone1"}
    rec.record("agent_wake", **v, reason="conflict")
    rec.record("llm_session", **v, provider="ollama", model="m", harness="pydantic")
    rec.record("llm_turn", **v, latency_s=2.0, usage={"input_tokens": 10, "output_tokens": 3})
    rec.record("tool_call", **v)
    rec.record("agent_comment", **v, text="done")
    rec.record("agent_end", **v, ended="completed")
    rec.record("separation", status="fail", violations=["too close"], coverage_problems=[],
               pairs=[{"pair": ["Drone1", "Drone2"], "min_3d_m": 1.5, "phase_at_min": "cruise"}])
    rec.close("pass")
    text = summarize(rec.path)
    for part in ("complete, outcome pass", "wake-ups: conflict x1",
                 "llm: ollama:m [pydantic], 1 turns, latency mean 2.0s max 2.0s, "
                 "tokens in 10 out 3, 1 tool calls", "comment: done", "agent: completed",
                 "separation: FAIL", "Drone1-Drone2: min 1.50 m during 'cruise'", "! too close"):
        assert part in text, part
