# Package reorganization, November 2026

A record of how the code was reorganized into `atal/` and `legacy/`, and what is needed to read results from that time. It is not a guide to the current code. Start with the [architecture](../architecture.md) for that, and see [known issues](../known-issues.md) for open problems.

The work happened in an earlier repository, so its commits do not exist here. The detailed file-by-file list and check outputs were removed in December 2026. They remain in this repository's history:

```bash
git show 9729b8f:docs/refactor/moved.md
git show 9729b8f:docs/refactor/reference_checks.md
git show 9729b8f:docs/refactor/baseline.md
```

## What changed

Files were moved without changing behavior. Defects were fixed separately, each with its own test.

| Old location | Current location |
|---|---|
| `models/` | `atal/core/` |
| `agent/` | `atal/agents/`, with the first LLM pilot in `legacy/llm_pilot/` |
| `gate/` | `atal/trust_layer/` |
| `channel/` | `atal/channels/`, with the tampering hooks in `atal/attacks/` |
| `executor/` | `atal/flight/` |
| `evaluation/` | `atal/evaluation/`, with the log writer in `atal/runtime/recorder.py` |
| `utils/separation.py` | `legacy/separation.py`. Team runs use the check in `atal/evaluation/swarm_metrics.py` |
| `conflict/` | `legacy/corridor/` |
| `archive/` | `legacy/diagnostics/` and `legacy/llm_pilot/` |

The two runners were split into the files in `atal/runtime/`. Three planner classes became one search loop with a chooser and a role.

## Reading older run logs

- `run_sar_mission.py` and `run_sar_swarm.py` are still recorded as the script name, whichever command started the run.
- `pipeline.planner` still uses the old class names: `FixedSectorPlanner`, `LLMSectorPlanner`, `SwarmFixedPlanner` and `SwarmLLMPlanner`. The table `PLANNER_NAMES` in `atal/agents/search_loop.py` maps them.
- Old logs and evidence archives were never rewritten.

## Reference runs

`tools/reference_cases.py` runs eight offline cases three times each and compares them with a recorded baseline:

```bash
python tools/reference_cases.py --check docs/refactor/reference_baseline_clock.json
```

There are two baselines because the offline simulator's clock changed between them.

| File | Recorded | Use it to |
|---|---|---|
| [reference_baseline.json](reference_baseline.json) | Before any code moved | Trace the original behavior |
| [reference_baseline_clock.json](reference_baseline_clock.json) | After the offline clock was fixed | Check current code |

Before the fix, a brief stall of the computer could skip about 10 simulated seconds and look like a blocked path. The [investigation](investigations/path_blocked_without_obstacle.md) explains the cause and the fix.

Time to find in simulated seconds, for seeds 42, 43 and 44. Every run found the person.

| Case | Original | After the clock fix | Time compared |
|---|---|---|---|
| `one_fixed`: one drone, fixed order | 726, 202, 624 | 723, 201, 627 | Yes |
| `one_llm`: one drone, scripted model | 194, 1029, 799 | 192, 1035, 799 | Yes |
| `team_fixed`: three drones cooperating | 361, 151, 328 | 384, 155, 338 | No |
| `team_llm`: three drones, scripted model | 337, 482, 199 | 338, 466, 194 | No |
| `team_dropout`: one drone fails at 200 s | 521, 155, 437 | 509, 155, 391 | No |
| `team_static`: fixed split, no claims | 364, 150, 260 | 361, 148, 257 | Yes |
| `team_obstacle`: a tower in the grid | 425, 156, 311 | 436, 155, 340 | No |
| `team_self_only`: peer clears not accepted | 758, 156, 589 | 690, 154, 537 | No |

Every run passed except in `team_obstacle`, where two of three failed in the original and one of three after the clock fix. A drone touching the obstacle fails a run by design, so the checker allows that one reason in that case.

### How to interpret a check

- **`team_static` is expected to differ.** Since team flights began reserving their climbs, the drones take off one after another. Its first and third runs now take about 591 and 377 seconds, against 361 and 257. That is the managed takeoff, not a slower search. The baselines were left unchanged.
- **A match is a smoke test.** It means finds, passes, landings and log health agree in 24 runs. It cannot show a small change in a failure rate.
- **Team times are recorded, not compared.** [Team runs do not repeat](../known-issues.md#team-runs-do-not-repeat-for-a-given-seed) for a given seed.

### What the checks found along the way

Twelve checks were recorded during the work, including the failures.

| Checks | Code | Result |
|---|---|---|
| 1, 2 | Files moved | Same. The first checker missed some failures and was replaced |
| 3 | Runners split | Two runs broke the separation floor. The same fault was in the code before the split, and led to the [recovery policy](../recovery/recovery_policy.md) |
| 4 | One search loop | Same |
| 5, 6 | Clock fixed | Same as the original, then recorded as the second baseline |
| 7, 8 | First managed airspace | 43 differences. Drones gave up waiting to land and stayed airborne |
| 9, 10 | Landing queue added | 30 differences. A landing paused a teammate inside its own column and waited for it |
| 11, 12 | Both faults fixed | Only the two expected `team_static` times |
