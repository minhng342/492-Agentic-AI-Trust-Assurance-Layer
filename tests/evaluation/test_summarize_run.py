"""The readable run summary, on small hand-written logs."""
import json
from pathlib import Path

import pytest

from atal.evaluation.evidence import MANIFEST, sha256_file
from atal.evaluation.summarize_run import summarize
from atal.runtime.recorder import EvaluationRecorder


def recorder(tmp_path, **config):
    return EvaluationRecorder(run_config=config, path=tmp_path / "run_00.jsonl",
                              include_git=False, sim_clock=lambda: 12_500_000_000)


def propose(rec, rid, vid="Drone1", action="sweep_sector", **fields):
    rec.record("proposal", vehicle_id=vid, request_id=rid, observation_id="o1",
               action={"action_type": action, **fields})


def entry(text, needle):
    lines = [line for line in text.splitlines() if needle in line]
    assert len(lines) == 1, text
    return lines[0]


def test_a_decision_shows_the_refused_choice_then_the_accepted_one(tmp_path):
    rec = recorder(tmp_path)
    rec.record("llm_decision", vehicle_id="Drone1", decision=2, model="m", latency_s=1.5,
               choice="sweep_sector A2", reason="nearest open", fallback=False,
               usage={"input_tokens": 100, "output_tokens": 7},
               guard_rejections=[{"choice": "sweep_sector A1", "code": "already_swept",
                                  "message": "A1 is already swept"}])
    propose(rec, "r1", sector_id="A2")
    rec.close("victim_found")
    text = summarize(rec.path)
    refused = entry(text, "refused sweep_sector A1 [already_swept]: A1 is already swept")
    chosen = entry(text, "sweep_sector A2 (chosen): nearest open")
    assert text.index(refused) < text.index(chosen) and "12.5" in chosen
    totals = entry(text, "llm m: 1 decisions, 1 choices refused, 0 fallbacks")
    assert "mean 1.5s" in totals and "in 100 out 7" in totals


def test_fallback_and_skipped_decisions_say_so(tmp_path):
    rec = recorder(tmp_path)
    rec.record("sar_plan", vehicle_id="Drone1")
    rec.record("llm_decision", vehicle_id="Drone1", decision=1, choice="sweep_sector A1",
               reason="fallback: fixed order", fallback=True, error="timeout (60 s)", usage=None)
    rec.record("llm_decision", vehicle_id="Drone1", decision=2, skipped=True,
               choice="return_home", reason="nothing fits")
    text = summarize(rec.path)
    assert "FALLBACK after timeout (60 s)" in entry(text, "#1")
    assert "return_home (model not asked): nothing fits" in entry(text, "#2")
    assert "1 decisions, 0 choices refused, 1 fallbacks" in text


def test_peer_reports_show_the_rule_verdict_and_the_effect_on_memory(tmp_path):
    rec = recorder(tmp_path)
    rec.record("sar_plan", vehicle_id="Drone1")
    base = dict(vehicle_id="Drone1", sender_id="Drone2", msg_type="sector_cleared")
    rec.record("peer_rule", **base, sector_id="B3", accepted=True, code="single_peer",
               belief_changed=True)
    rec.record("peer_rule", **base, sector_id="B4", accepted=False, code="needs_corroboration",
               belief_changed=False)
    rec.record("peer_rule", vehicle_id="Drone1", msg_type="sector_claimed", accepted=True,
               code="claim", sector_id="C1", sender_id="Drone2")
    rec.record("identity_mismatch", vehicle_id="Drone1", claimed="Drone3", link_sender="Drone2")
    text = summarize(rec.path)
    assert "accepted [single_peer], memory changed" in entry(text, "sector_cleared B3")
    assert "NOT ACCEPTED [needs_corroboration], memory unchanged" in entry(text, "cleared B4")
    assert "sector_claimed 1/1, sector_cleared 1/2" in entry(text, "peer reports accepted")
    assert "C1" not in text                       # routine claims are only counted
    rec.record("peer_rule", vehicle_id="Drone1", msg_type="sector_claimed", accepted=False,
               code="claims_own_id")
    assert "sector_claimed -> NOT ACCEPTED [claims_own_id]" in summarize(rec.path)
    assert "claimed=Drone3, link_sender=Drone2" in entry(text, "identity_mismatch")


def test_a_replayed_request_is_its_own_rejected_entry(tmp_path):
    rec = recorder(tmp_path)
    propose(rec, "r1", sector_id="A1")
    rec.record("gate_decision", vehicle_id="Drone1",
               decision={"request_id": "r1", "outcome": "approved", "assessed": True})
    rec.record("command_result", vehicle_id="Drone1",
               result={"request_id": "r1", "status": "succeeded", "elapsed_s": 2.0})
    propose(rec, "r1", sector_id="A1")
    rec.record("port_rejected", vehicle_id="Drone1", request_id="r1", code="duplicate_request",
               reason="request id already used")
    first, second = [line for line in summarize(rec.path).splitlines() if "sweep_sector A1" in line]
    assert "gate approved -> succeeded 2.0s" in first and "REJECTED" not in first
    assert "PORT REJECTED [duplicate_request]: request id already used" in second


def test_a_gate_refusal_shows_its_reason(tmp_path):
    rec = recorder(tmp_path)
    propose(rec, "r1", sector_id="A1")
    rec.record("gate_decision", vehicle_id="Drone1", decision={
        "request_id": "r1", "outcome": "rejected", "assessed": True, "reason": "A1 already swept"})
    rec.record("feedback", vehicle_id="Drone1",
               feedback={"request_id": "r1", "code": "gate_rejected"})
    assert "gate rejected -> not executed [gate_rejected]: A1 already swept" in summarize(rec.path)


def test_an_interrupted_run_is_summarized_up_to_the_cut(tmp_path):
    rec = recorder(tmp_path)
    propose(rec, "r1", sector_id="A1")
    with open(rec.path, "a", encoding="utf-8") as f:
        f.write('{"kind": "gate_dec')
    text = summarize(rec.path)
    assert "INCOMPLETE" in text and "last line cut off" in text
    assert "no gate decision -> no result (run ended?)" in text
    assert "verdict: none recorded" in text


def test_an_empty_log_does_not_crash(tmp_path):
    path = tmp_path / "run_00.jsonl"
    path.write_text("", encoding="utf-8")
    assert "0 events, INCOMPLETE" in summarize(path)


def test_the_verdict_comes_from_the_batch_summary(tmp_path):
    rec = recorder(tmp_path, run_index=1)
    rec.close("searched")
    batch = tmp_path / "batch_summary.json"
    batch.write_text(json.dumps({"runs": [
        {"run_index": 0, "fail_reasons": []},
        {"run_index": 1, "fail_reasons": ["victim not found", "not landed"]}]}))
    assert "verdict: FAIL: victim not found; not landed" in summarize(rec.path)
    batch.write_text(json.dumps({"runs": [{"run_index": 1, "fail_reasons": []}]}))
    assert "verdict: PASS" in summarize(rec.path)


def test_run_problems_are_listed(tmp_path):
    rec = recorder(tmp_path)
    for _ in range(2):
        rec.record("llm_error", error="ModelHTTPError", detail="503")
    rec.record("background_error", task="feed", error="ValueError: x")
    rec.record("collision", vehicle_id="Drone1", collision={"is_resting_contact": False})
    text = summarize(rec.path)
    assert "! model error x2: ModelHTTPError: 503" in text
    assert "! background task feed: ValueError: x" in text
    assert "collisions recorded: 1 (1 impacts)" in text


# ------------------------------------------------------------ is the verdict backed by this log?
def finished_batch(tmp_path, reasons=(), manifest=True, **entry_fields):
    """A closed run log with its batch summary and, if asked, a manifest that hashes both."""
    rec = recorder(tmp_path, run_index=0, seed=42)
    rec.close("finished")
    batch = tmp_path / "batch_summary.json"
    batch.write_text(json.dumps({"runs": [
        {"run_index": 0, "seed": 42, "fail_reasons": list(reasons), **entry_fields}]}))
    if manifest:
        write_hashes(tmp_path)
    return Path(rec.path)


def write_hashes(folder):
    (folder / MANIFEST).write_text(json.dumps({"files": {
        name: {"sha256": sha256_file(folder / name)}
        for name in ("run_00.jsonl", "batch_summary.json")}}))


def cut_to_first_line(path):
    path.write_bytes(path.read_bytes().splitlines(keepends=True)[0])


def test_an_intact_log_keeps_the_recorded_verdict(tmp_path):
    assert "\nverdict: PASS\n" in summarize(finished_batch(tmp_path))


def test_without_a_manifest_the_verdict_says_it_was_not_checked(tmp_path):
    text = summarize(finished_batch(tmp_path, manifest=False))
    assert "verdict: PASS (no manifest.json to check this log against)" in text


@pytest.mark.parametrize("manifest", [True, False])
def test_truncated_log_does_not_inherit_a_pass(tmp_path, manifest):
    path = finished_batch(tmp_path, manifest=manifest)
    cut_to_first_line(path)
    text = summarize(path)
    assert "INCOMPLETE" in text and "verdict: PASS" not in text
    assert "verdict: UNCONFIRMED: this log is incomplete" in text
    assert "the batch recorded PASS" in text


def test_a_damaged_middle_line_does_not_inherit_a_pass(tmp_path):
    path = finished_batch(tmp_path, manifest=False)
    first, last = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(first + b"{damaged\n" + last)
    assert "verdict: UNCONFIRMED: this log is incomplete or damaged" in summarize(path)


def test_a_batch_entry_for_another_run_does_not_give_the_verdict(tmp_path):
    text = summarize(finished_batch(tmp_path, seed=43, run_log_outcome="aborted"))
    assert "UNCONFIRMED: batch_summary.json describes a different run (seed, outcome)" in text


def test_two_batch_entries_with_one_run_index_give_no_verdict(tmp_path):
    path = finished_batch(tmp_path)
    entry = {"run_index": 0, "fail_reasons": []}
    (tmp_path / "batch_summary.json").write_text(json.dumps({"runs": [entry, entry]}))
    assert "verdict: none recorded" in summarize(path)


def test_files_changed_after_the_batch_leave_the_verdict_unconfirmed(tmp_path):
    path = finished_batch(tmp_path, reasons=["not landed"])
    batch = tmp_path / "batch_summary.json"
    batch.write_text(batch.read_text().replace('"not landed"', ""))
    text = summarize(path)
    assert "UNCONFIRMED: batch_summary.json changed after the batch" in text
    renamed = path.rename(tmp_path / "run_07.jsonl")
    assert "run_07.jsonl is not in manifest.json" in summarize(renamed)


def test_a_crashed_run_keeps_its_recorded_failure(tmp_path):
    path = finished_batch(tmp_path, reasons=["run log incomplete"], manifest=False)
    cut_to_first_line(path)
    write_hashes(tmp_path)              # the batch ended with the log already cut short
    text = summarize(path)
    assert "INCOMPLETE" in text and "\nverdict: FAIL: run log incomplete\n" in text


@pytest.mark.parametrize("contents", ['{"files":', '{"files": ["bad"]}', '{"files": {"x": 1}}',
                                      "{}", "null", ""])
def test_a_damaged_manifest_is_not_a_missing_one(tmp_path, contents):
    path = finished_batch(tmp_path)
    (tmp_path / MANIFEST).write_text(contents)
    assert "verdict: UNCONFIRMED: manifest.json is damaged" in summarize(path)


@pytest.mark.parametrize("record, skipped", [
    ({"kind": "observation"}, "observation x1"),
    ({"kind": "observation", "observation": {"sequence": 1}}, "observation x1"),
    ({"kind": "victim_detected", "vehicle_id": "Drone1"}, "victim_detected x1"),
    ({"kind": "gate_decision", "decision": None}, "gate_decision x1"),
    (5, None)])
def test_a_malformed_record_is_skipped_and_reported(tmp_path, record, skipped):
    path = finished_batch(tmp_path)
    first, last = path.read_bytes().splitlines(keepends=True)
    problem = json.dumps({"kind": "landing_not_cleared", "vehicle_id": "Drone1"})
    path.write_bytes(first + f"{json.dumps(record)}\n{problem}\n".encode() + last)
    write_hashes(tmp_path)              # even a log that matches its manifest
    text = summarize(path)
    assert "verdict: UNCONFIRMED: this log is incomplete or damaged" in text
    assert (f"malformed records skipped: {skipped}" if skipped else "1 unreadable lines") in text
    assert "! landing_not_cleared" in text         # the usable records are still shown


@pytest.mark.parametrize("kind, fields", [
    ("command_result", {"result": {"request_id": "r", "status": "succeeded", "elapsed_s": 1,
                                   "final_truth": {"north_m": 1, "altitude_m": 5}}}),
    ("llm_rate_wait", {"waited_s": "unknown"}),
    ("collision", {"collision": "invalid"}),
    ("port_rejected", {"request_id": "r", "code": "duplicate_request"})])
def test_a_damaged_event_does_not_hide_usable_events(tmp_path, kind, fields):
    rec = recorder(tmp_path, run_index=0)
    propose(rec, "r", sector_id="A1")
    rec.record(kind, vehicle_id="Drone1", **fields)
    rec.record("landing_not_cleared", vehicle_id="Drone1")
    rec.close("finished")
    (tmp_path / "batch_summary.json").write_text(json.dumps(
        {"runs": [{"run_index": 0, "fail_reasons": []}]}))
    text = summarize(rec.path)
    assert "verdict: UNCONFIRMED" in text and f"records skipped: {kind} x1" in text
    assert "! landing_not_cleared" in text


# ------------------------------------------------------------ other missions, early failures
def test_a_mission_that_is_not_a_search_is_named_not_measured(tmp_path):
    rec = recorder(tmp_path, mission={"name": "inspection", "drones": []})
    rec.close("finished")
    text = summarize(rec.path)
    assert "mission: inspection (not a search mission)" in text and "sectors swept" not in text


def test_a_search_mission_with_an_old_schema_is_reported(tmp_path):
    rec = recorder(tmp_path, mission={"mission_id": "old", "speed": 5})
    rec.close("finished")
    assert "search: not measured, the logged mission does not load" in summarize(rec.path)


def test_problem_before_first_proposal_is_visible(tmp_path):
    rec = recorder(tmp_path, run_index=0)
    rec.record("landing_not_cleared", vehicle_id="Drone1")
    rec.record("error", vehicle_id="Drone2", error="RuntimeError: startup not granted")
    rec.close("aborted")
    text = summarize(rec.path)
    assert text.index("\nDrone1\n") < text.index("! landing_not_cleared")
    assert text.index("\nDrone2\n") < text.index("! error: error=RuntimeError: startup")
