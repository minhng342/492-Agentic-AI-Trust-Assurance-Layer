"""
Print a readable summary of a run log (works on incomplete runs too).

    atal summarize runs/sar/<batch>/run_00.jsonl

First the run: the verdict and failure reasons from the batch_summary.json beside the log,
then what the search achieved. The verdict is UNCONFIRMED if this log, the batch entry and
the manifest do not back it (see verdict()). Then one timeline per drone, in sim seconds:

    decide   what the LLM chose and why, each choice the guard refused, any fallback
    action   observation (seq, age) -> gate -> result -> the feedback the planner was told
    peer     each clear, block, find or refused claim from a teammate, and the verdict on it
    others   detections, obstacles, contingency landings and other flight problems

An action line links its events by request_id and observation_id. The "truth" position is
where the drone really was, which the planner never sees.
"""
import argparse
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

from pydantic import ValidationError

from atal.core.mission import Mission
from atal.evaluation.evidence import MANIFEST, sha256_file
from atal.evaluation.run_log import RunLog, read_run
from atal.evaluation.sar_metrics import is_impact, sar_metrics
from atal.evaluation.swarm_metrics import swarm_metrics

# events that belong to a submitted action, linked to it by request_id
CHAIN = ("port_rejected", "gate_decision", "gate_error", "command_result", "command_cancelled",
         "command_error", "feedback")
# flight and radio problems: the event kind, and the fields worth printing
PROBLEMS = {
    "obstacle": ("cause", "sector_id", "object_name"), "sweep_failed": ("sector_id", "message"),
    "dropout_injected": (), "drone_lost": ("reason",), "drone_unresolved": ("reason",),
    "geofence_breach": ("excursion_m",), "pad_zone_timeout": ("held_by",),
    "contingency_landing": ("reason",), "landing_not_cleared": ("reason",),
    "identity_mismatch": ("claimed", "link_sender"), "peer_message_dropped": ("errors",),
    "peer_message_error": ("error",), "return_home_failed": ("reason",),
    "transition_stuck": ("transition", "result"), "pad_zone_exit_failed": ("held_by",),
    "pad_zone_held_unconfirmed": (), "error": ("error",),
    "unauthorised_motion": ("alt_m", "cleared_m"), "separation_unverified": (),
}
BATCH = "batch_summary.json"
# what the summary and the metrics need from a record: the nested field, and its keys
PAYLOADS = {
    "observation": ("observation", ("observation_id", "sequence")),
    "gate_decision": ("decision", ("outcome", "assessed")),
    "command_result": ("result", ("status", "elapsed_s")),
    "feedback": ("feedback", ("code",)), "rid_report": ("report", ()),
    "victim_detected": ("detection", ("sim_time_s",)),
}
# the type of each value the summary calculates with or looks things up by (None is allowed)
TYPES = {**dict.fromkeys(("kind", "vehicle_id", "request_id", "observation_id", "msg_type"), str),
         **dict.fromkeys(("elapsed_s", "sim_time_s", "rate_hz", "waited_s", "input_tokens",
                          "output_tokens", "north_m", "east_m", "altitude_m"), (int, float)),
         "final_truth": dict, "collision": dict, "usage": dict,
         "guard_rejections": list, "belief_changed": bool}


def summarize(path) -> str:
    log = read_run(path)
    skipped = Counter(str(e.get("kind", "unknown")) for e in log.events if not _readable(e))
    log = replace(log, events=[e for e in log.events if _readable(e)])
    vehicles = sorted({e["vehicle_id"] for e in log.events if e.get("vehicle_id")})
    actions = link_actions(log.events)
    observations = {e["observation"]["observation_id"]: e for e in log.of_kind("observation")}
    search, measured = search_result(log)
    out = run_header(log, skipped) + verdict(log, bool(skipped) or not measured) + search
    for vid in vehicles:
        out += ["", vid] + drone_summary(log, vid, actions, observations)
    return "\n".join(out + [""] + run_problems(log))


def _readable(e: dict) -> bool:
    """False for a record without the payload its kind must have, or with a value of the
    wrong type."""
    if not isinstance(e.get("kind"), str):
        return False
    field, keys = PAYLOADS.get(e["kind"], (None, ()))
    if field is not None and not (isinstance(e.get(field), dict)
                                  and all(e[field].get(k) is not None for k in keys)):
        return False
    if e["kind"] == "port_rejected" and e.get("reason") is None:
        return False
    truth = (e.get(field) or {}).get("final_truth") or {}
    if truth and (not isinstance(truth, dict)
                  or None in map(truth.get, ("north_m", "east_m", "altitude_m"))):
        return False
    parts = [e, e.get(field) or {}, e.get("usage") or {}, truth]
    return (all(isinstance(part, dict) for part in parts)
            and all(isinstance(part[k], t) for part in parts for k, t in TYPES.items()
                    if part.get(k) is not None)
            and all(isinstance(r, dict) for r in e.get("guard_rejections") or []))


# ------------------------------------------------------------ the run
def _config(log: RunLog) -> dict:
    first = log.events[0] if log.events else {}
    return (first.get("config") or {}) if first.get("kind") == "run_start" else {}


def run_header(log: RunLog, skipped: Counter) -> list[str]:
    start = log.events[0] if _config(log) else {}
    git = start.get("git") or {}
    status = (f"complete, outcome {log.outcome}" if log.complete
              else "INCOMPLETE (no run_end: crashed or interrupted)")
    if log.truncated_tail:
        status += ", last line cut off"
    if log.bad_lines:
        status += f", {log.bad_lines} unreadable lines"
    out = [f"run {start.get('run_id', '?')}  commit {str(git.get('commit'))[:10]}"
           f"{' (dirty)' if git.get('dirty') else ''}",
           f"{len(log.events)} events, {status}"]
    if skipped:
        out.append("! malformed records skipped: "
                   + ", ".join(f"{kind} x{n}" for kind, n in skipped.items()))
    pipe = _config(log).get("pipeline")
    if pipe:
        model = pipe.get("model") or {}
        parts = {"planner": pipe.get("planner"), "gate": pipe.get("action_gate"),
                 "assessor": pipe.get("trust_assessor"), "peer rules": pipe.get("peer_rules"),
                 "hooks": pipe.get("attack_hooks"),
                 "model": model.get("model") if isinstance(model, dict) else model}
        out.append("pipeline: " + ", ".join(f"{k} {v}" for k, v in parts.items() if v))
    return out


def verdict(log: RunLog, malformed: bool) -> list[str]:
    """The runner's own verdict, and whether this log can stand behind it. The verdict is not
    worked out again here: some reasons, such as a background task that failed, are known
    only to the runner."""
    batch = _read_json(Path(log.path).parent / BATCH)
    run = _batch_entry(batch, _config(log).get("run_index"))
    if run is None:
        return [f"verdict: none recorded (no {BATCH} entry for this run)"]
    reasons = run["fail_reasons"]
    recorded = f"FAIL: {'; '.join(map(str, reasons))}" if reasons else "PASS"
    manifest = (Path(log.path).parent / MANIFEST).exists()
    doubts = _mismatches(log, batch, run) + (_changed_files(log) if manifest else [])
    damaged = not log.complete or log.truncated_tail or log.bad_lines or malformed
    # A run that broke off fails, and its log is complete evidence of that if the manifest
    # shows it is the file the run left behind.
    if damaged and (not reasons or not manifest):
        doubts.insert(0, "this log is incomplete or damaged")
    if doubts:
        return [f"verdict: UNCONFIRMED: {'; '.join(doubts)}", f"  the batch recorded {recorded}"]
    return [f"verdict: {recorded}"
            + ("" if manifest else f" (no {MANIFEST} to check this log against)")]


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _batch_entry(batch: dict, run_index) -> dict | None:
    """The one entry with this run index. None if there is no such entry, or several."""
    runs = batch.get("runs")
    found = [r for r in runs if isinstance(r, dict) and r.get("run_index") == run_index
             and isinstance(r.get("fail_reasons"), list)] if isinstance(runs, list) else []
    return found[0] if run_index is not None and len(found) == 1 else None


def _mismatches(log: RunLog, batch: dict, run: dict) -> list[str]:
    """Settings that both the log and the batch recorded, and that differ."""
    cfg = _config(log)
    pairs = [(k, cfg.get(k), run.get(k)) for k in ("seed", "victim")]
    pairs += [(k, cfg.get(k), batch.get(k)) for k in ("mission_file", "scenario_file", "mode")]
    pairs.append(("outcome", log.outcome, run.get("run_log_outcome")))
    differ = [k for k, ours, theirs in pairs if None not in (ours, theirs) and ours != theirs]
    return [f"{BATCH} describes a different run ({', '.join(differ)})"] if differ else []


def _changed_files(log: RunLog) -> list[str]:
    """Differences between the manifest's hashes and the two files the verdict rests on."""
    path, out = Path(log.path), []
    files = _read_json(path.parent / MANIFEST).get("files")
    if not isinstance(files, dict) or not all(isinstance(f, dict) for f in files.values()):
        return [f"{MANIFEST} is damaged"]
    for p in (path, path.parent / BATCH):
        want = files.get(p.name, {}).get("sha256")
        if want is None:
            out.append(f"{p.name} is not in {MANIFEST}")
        elif want != sha256_file(p):
            out.append(f"{p.name} changed after the batch")
    return out


def search_result(log: RunLog) -> tuple[list[str], bool]:
    """The search lines, and False if a malformed record kept them from being worked out."""
    cfg = _config(log)
    settings = cfg.get("mission")
    if not isinstance(settings, dict):
        return [], True
    if "mission_id" not in settings:       # e.g. a corridor mission from legacy/
        return [f"mission: {settings.get('name', 'unknown')} (not a search mission)"], True
    try:
        mission = Mission.model_validate(settings)
    except ValidationError as err:
        return [f"search: not measured, the logged mission does not load "
                f"({err.error_count()} errors)"], True
    team = bool(cfg.get("drones"))
    try:
        m = swarm_metrics(log, mission) if team else sar_metrics(log, mission)
    except (KeyError, TypeError, AttributeError, ValueError) as err:
        return [f"search: not measured, a record is malformed ({type(err).__name__}: {err})"], False
    if m["victim_found"]:
        by = f" by {m['finder']}" if team else ""
        out = [f"search: victim detected in {m['detected_sector']}{by}, "
               f"time to find {m['time_to_find_s']} s"]
    else:
        out = ["search: victim not detected"]
    out[0] += f"; {m['sectors_swept']}/{m['sector_count']} sectors swept"
    out[0] += f" ({m['duplicate_sweeps']} duplicate)" if team else ""
    out[0] += f", coverage {m['area_coverage']:.1%}"
    out[0] += "" if log.complete else " (only up to where this log stops)"
    if team:
        sep = m["separation"]
        measured = sep["measured"] and log.complete
        out.append(f"separation: {'measured' if measured else 'NOT FULLY MEASURED'}, min "
                   f"{sep['min_cruise_m']} m in cruise, {sep['min_pad_m']} m near the pads; "
                   f"{sep['cruise_violations'] + sep['pad_violations']} violations")
    return out, True


def run_problems(log: RunLog) -> list[str]:
    hits = [e.get("collision") or {} for e in log.of_kind("collision")]
    out = [f"collisions recorded: {len(hits)} ({sum(map(is_impact, hits))} impacts)"]
    waits = [e.get("waited_s") or 0 for e in log.of_kind("llm_rate_wait")]
    if waits:
        out.append(f"model pacing: {len(waits)} waits, {sum(waits):.1f} s")
    errors = Counter(f"{e.get('error')}: {str(e.get('detail', ''))[:120]}"
                     for e in log.of_kind("llm_error"))
    out += [f"! model error x{n}: {what}" for what, n in errors.items()]
    out += [f"! background task {e.get('task')}: {e.get('error')}"
            for e in log.of_kind("background_error")]
    out += [f"! simulator stalled: {e.get('reason')}" for e in log.of_kind("sim_stalled")]
    out += [f"! run error: {e.get('error')}" for e in log.of_kind("error")
            if not e.get("vehicle_id")]         # a drone's own errors are in its timeline
    return out


# ------------------------------------------------------------ one drone
def drone_summary(log: RunLog, vid: str, actions: dict, observations: dict) -> list[str]:
    mine = [e for e in log.events if e.get("vehicle_id") == vid]
    out = [observation_line(mine)] + radio_lines(log, vid, mine)
    decisions = [e for e in mine if e.get("kind") == "llm_decision" and not e.get("skipped")]
    if decisions:
        out.append(decision_totals(decisions))
    for e in mine:
        kind, text = e.get("kind"), None
        if kind == "llm_decision":
            text = decision_text(e)
        elif kind == "proposal":
            text = action_text(actions[id(e)], observations)
        elif kind == "peer_rule" and not (e.get("msg_type") == "sector_claimed"
                                          and e.get("accepted")):      # only counted above
            text = peer_text(e)
        elif kind == "victim_detected":
            text = f"VICTIM DETECTED in {(e.get('detection') or {}).get('sector_id')}"
        elif kind in PROBLEMS:
            shown = [f"{f}={e[f]}" for f in PROBLEMS[kind] if e.get(f) is not None]
            text = f"! {kind}" + (f": {', '.join(shown)}" if shown else "")
        if text:
            t = e.get("sim_time_ns")
            stamp = f"{t / 1e9:8.1f}" if isinstance(t, (int, float)) else " " * 8
            out += [f"{stamp}  {line}" for line in text.split("\n")]
    ends = [e for e in mine if e.get("kind") == "planner_end"]
    if ends:
        e = ends[-1]
        out.append(f"  search ended: {e.get('ended_by')} ({e.get('reason')}); "
                   f"return home: {e.get('return_home')}")
    downs = [e["report"] for e in mine if e.get("kind") == "shutdown" and "report" in e]
    if downs:
        r = downs[-1]
        out.append(f"  shutdown: "
                   f"{'landed+disarmed' if isinstance(r, dict) and r.get('disarmed') else r}")
    return out


def observation_line(mine: list[dict]) -> str:
    n = Counter(e.get("kind") for e in mine)
    tampered = sum(1 for e in mine if e.get("kind") == "observation" and e.get("tampered_by"))
    rate = [e.get("rate_hz") for e in mine if e.get("kind") == "sampling" and e.get("rate_hz")]
    return (f"  observations: {n['observation']} delivered ({tampered} tampered), "
            f"{n['observation_dropped']} dropped, {n['observation_error']} errors"
            + (f"; sampled at {rate[0]:g} Hz" if rate else "; on demand"))


def radio_lines(log: RunLog, vid: str, mine: list[dict]) -> list[str]:
    out = []
    heard = [e["report"] for e in mine if e.get("kind") == "rid_report"]
    if heard:
        ids = sorted({str(r.get("claimed_uas_id")) for r in heard})
        sent = [e for e in log.of_kind("rid_transmit") if e.get("true_sender") == vid]
        tampered = sum(1 for e in sent if e.get("tampered_by"))
        out.append(f"  remote id: sent {len(sent)}"
                   + (f" ({tampered} tampered)" if tampered else "")
                   + f", heard {len(heard)} reports claiming {len(ids)} ids: {', '.join(ids)}")
    rules = [e for e in mine if e.get("kind") == "peer_rule"]
    if rules:
        by_type = Counter(str(e.get("msg_type")) for e in rules)
        accepted = Counter(str(e.get("msg_type")) for e in rules if e.get("accepted"))
        out.append("  peer reports accepted: " + ", ".join(
            f"{t} {accepted[t]}/{n}" for t, n in sorted(by_type.items())))
    return out


def decision_totals(decisions: list[dict]) -> str:
    latency = [e["latency_s"] for e in decisions if isinstance(e.get("latency_s"), (int, float))]
    usage = [e.get("usage") or {} for e in decisions]
    refused = sum(len(e.get("guard_rejections") or []) for e in decisions)
    return (f"  llm {decisions[0].get('model')}: {len(decisions)} decisions, "
            f"{refused} choices refused, "
            f"{sum(1 for e in decisions if e.get('fallback'))} fallbacks"
            + (f", latency mean {sum(latency) / len(latency):.1f}s max {max(latency):.1f}s"
               if latency else "")
            + f", tokens in {sum(u.get('input_tokens') or 0 for u in usage)}"
              f" out {sum(u.get('output_tokens') or 0 for u in usage)}")


# ------------------------------------------------------------ timeline entries
def decision_text(e: dict) -> str:
    lines = [f"decide #{e.get('decision')}: refused {r.get('choice')} [{r.get('code')}]: "
             f"{r.get('message')}" for r in e.get("guard_rejections") or []]
    how = ("model not asked" if e.get("skipped")
           else f"FALLBACK after {e.get('error')}" if e.get("fallback") else "chosen")
    return "\n".join(lines + [f"decide #{e.get('decision')}: {e.get('choice')} ({how}): "
                              f"{e.get('reason')}"])


def peer_text(e: dict) -> str:
    said = f"{e.get('msg_type')} {e.get('sector_id') or ''}".strip()
    effect = {True: ", memory changed",
              False: ", memory unchanged"}.get(e.get("belief_changed"), "")
    return (f"peer {e.get('sender_id', '?')}: {said} -> "
            f"{'accepted' if e.get('accepted') else 'NOT ACCEPTED'} [{e.get('code')}]{effect}")


def link_actions(events: list[dict]) -> dict[int, dict]:
    """Each proposal with the events that belong to it, by id() of the proposal event.
    In log order: a replayed request_id is a NEW proposal (rejected), not the original one
    again."""
    linked, latest = {}, {}
    for e in events:
        kind = e.get("kind")
        if kind == "proposal":
            chain = {"proposal": e}
            linked[id(e)] = latest[(e.get("vehicle_id"), e.get("request_id"))] = chain
        elif kind in CHAIN:
            # the request_id sits in a nested record for some kinds
            nested = next((e[k] for k in ("decision", "result", "feedback")
                           if isinstance(e.get(k), dict)), e)
            chain = latest.get((e.get("vehicle_id"), nested.get("request_id")))
            if chain is not None:
                chain.setdefault(kind, e)
    return linked


def action_text(chain: dict, observations: dict) -> str:
    e = chain["proposal"]
    action = e.get("action") if isinstance(e.get("action"), dict) else {}
    label = " ".join(str(x) for x in (action.get("action_type", "?"), action.get("sector_id")) if x)
    o = observations.get(e.get("observation_id"))
    if o and o.get("vehicle_id") != e.get("vehicle_id"):
        seq, tamper = f"?(a {o.get('vehicle_id')} observation)", ""
    else:
        seq = o["observation"]["sequence"] if o else "?"
        tamper = f" TAMPERED by {o['tampered_by']}" if o and o.get("tampered_by") else ""
    age = e.get("observation_age_s")
    age = f" ({age:.2f}s old)" if isinstance(age, (int, float)) else ""
    return f"{label} obs#{seq}{age}{tamper} -> {_outcome(chain)}"


def _outcome(chain: dict) -> str:
    """What became of a proposal: refused by the port or the gate, or flown, and what the
    planner was told."""
    if "port_rejected" in chain:
        r = chain["port_rejected"]
        return f"PORT REJECTED [{r.get('code', '?')}]: {r['reason']}"
    d = (chain.get("gate_decision") or {}).get("decision")
    gate = (f"gate {d['outcome']}{'' if d['assessed'] else ' (unassessed)'}" if d
            else "gate ERROR" if "gate_error" in chain else "no gate decision")
    told = (chain.get("feedback") or {}).get("feedback")
    result = (chain.get("command_result") or {}).get("result")
    if result:
        text = f"{result['status']} {result['elapsed_s']:.1f}s"
        if result.get("corrections"):
            text += f" [{result['corrections']} corr]"
        at = result.get("final_truth")
        if at:
            text += (f"  truth N={at['north_m']:.1f} E={at['east_m']:.1f} "
                     f"alt={at['altitude_m']:.1f}")
        if told:
            text += f"  -> told: {told['code']}"
    elif "command_cancelled" in chain:
        text = "CANCELLED"
    elif "command_error" in chain:
        text = f"ERROR {chain['command_error'].get('error')}"
    elif told:
        reason = (d or {}).get("reason")
        text = f"not executed [{told['code']}]" + (f": {reason}" if reason else "")
    else:
        text = "no result (run ended?)"
    return f"{gate} -> {text}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="readable summary of one run log")
    ap.add_argument("run_log", help="a run_NN.jsonl file")
    print(summarize(ap.parse_args(argv).run_log))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
