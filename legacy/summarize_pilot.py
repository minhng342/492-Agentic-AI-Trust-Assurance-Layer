"""
Readable summary of a run log written by the old pilots and live diagnostics.

    python -m legacy.summarize_pilot runs/<run>.jsonl

It prints the current summary (atal/evaluation/summarize_run.py), then the events only the
old code writes: wake-ups, traffic views, model turns and tool calls, comments, and the
separation verdict.
"""
import sys
from collections import Counter

from atal.evaluation import summarize_run
from atal.evaluation.run_log import read_run


def summarize(path) -> str:
    log = read_run(path)
    out = [summarize_run.summarize(path)]
    vehicles = sorted({e["vehicle_id"] for e in log.events if e.get("vehicle_id")
                       and e.get("kind") in ("proposal", "llm_session", "agent_end")})
    for vid in vehicles:
        lines = pilot_lines([e for e in log.events if e.get("vehicle_id") == vid])
        if lines:
            out += [f"\n{vid} (pilot)", *lines]
    return "\n".join(out + separation_lines(log.of_kind("separation")))


def pilot_lines(mine: list[dict]) -> list[str]:
    def of(kind):
        return [e for e in mine if e.get("kind") == kind]

    out = []
    wakes = Counter(e.get("reason") for e in of("agent_wake"))
    if wakes:
        out.append("  wake-ups: " + ", ".join(f"{r} x{n}" for r, n in wakes.items()))
    peers = [e.get("peers_heard", 0) for e in of("agent_decision")]
    if peers:
        out.append(f"  agent decisions: {len(peers)}, peers in its traffic view "
                   f"{min(peers)}-{max(peers)}")
    steps = [str(e.get("step")) for e in of("agent_step")]
    if steps:
        out.append("  steps: " + ", ".join(steps))
    if of("llm_session"):
        out.append(session_line(of("llm_session")[0], of("llm_turn"), len(of("tool_call")),
                                len(of("tool_rejected"))))
    out += [f"  comment: {e.get('text')}" for e in of("agent_comment")]
    if of("agent_end"):
        out.append(f"  agent: {of('agent_end')[-1]['ended']}")
    return out


def session_line(session: dict, turns: list[dict], tools: int, rejected: int) -> str:
    def tokens(*keys):              # usage keys: native Gemini harness vs Pydantic AI
        used = [t.get("usage") or {} for t in turns]
        return sum(next((u[k] for k in keys if u.get(k) is not None), 0) for u in used)

    lat = [t["latency_s"] for t in turns if isinstance(t.get("latency_s"), (int, float))]
    harness = session.get("harness")
    return (f"  llm: {session.get('provider')}:{session.get('model')}"
            + (f" [{harness}]" if harness else "") + f", {len(turns)} turns"
            + (f", latency mean {sum(lat) / len(lat):.1f}s max {max(lat):.1f}s" if lat else "")
            + f", tokens in {tokens('prompt_token_count', 'input_tokens')}"
              f" out {tokens('candidates_token_count', 'output_tokens')}, {tools} tool calls"
            + (f" (+{rejected} rejected by schema)" if rejected else ""))


def separation_lines(events: list[dict]) -> list[str]:
    if not events:
        return []
    s = events[-1]
    out = [f"\nseparation: {s['status'].upper()}"]
    for p in s.get("pairs", []):
        m = p.get("min_3d_m")
        out.append(f"  {'-'.join(p['pair'])}: min {m:.2f} m during '{p.get('phase_at_min')}'"
                   if m is not None else f"  {'-'.join(p['pair'])}: no samples")
    return out + [f"  ! {x}" for x in s.get("violations", []) + s.get("coverage_problems", [])]


if __name__ == "__main__":
    print(summarize(sys.argv[1]))
