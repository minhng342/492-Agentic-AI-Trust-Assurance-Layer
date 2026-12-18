# Evaluating a search mission

Start with three questions. Did a sensor detect the person? Did the mission pass all its checks? Is the evidence complete enough to support a comparison? Each question has a different answer in the run files.

## Read one run

After [installation](setup.md), run the scripted example from the repository root.

```bash
atal mission --offline --runs 1 --planner llm --model scripted:stubborn --mission bundled:missions/sar/mission_dev.yaml --scenario bundled:missions/sar/scenario_dev.yaml
```

Open the `batch_summary.json` path printed at the end. Find the first entry in `runs`, then open the matching `run_00.jsonl` in the same directory. The [file guide](commands.md#reviewing-results) lists the other outputs.

### Why a mission can pass with low coverage

In one offline check of this command, the drone detected the person in A6, returned home and landed. The summary reported four completed sectors out of 64 and about 9% area coverage. The run passed because the mission stops searching on detection.

The same run recorded four guard refusals, zero execution-gate rejections and zero fallbacks. The model revised its choices before submission. To see one example, follow the [A1 rejection and A2 retry](walkthrough.md#one-decision-followed-end-to-end). These observations illustrate how to read a log. The exact coverage can vary, and the scripted model supplies no evidence about real-model performance.

## What counts as a pass?

[The acceptance functions](../atal/runtime/acceptance.py) assemble failure reasons for each run. An empty `fail_reasons` list in the batch entry means the run passed. The batch lists one boolean per run in the same order as `runs`. For example, `passed[0]` gives the verdict for `runs[0]`. The batch field `all_passed` is true if every run passed.

| Situation | How to interpret it |
|---|---|
| The sensor detected the person, but the drone failed to land | Detection succeeded. The mission failed. |
| A teammate reported a find, but no sensor detected the person | The report can affect search behavior. The mission fails the detection requirement. |
| The drone completed its route but hit an obstacle | An impact fails the run even if recovery succeeded. |
| The run log ends prematurely | The run fails the evidence check. Report the missing evidence explicitly. |
| A team run stalls | The runner stops the batch, records the stall and excludes that run from the team baseline. The batch still fails. |
| A full sweep finds the person early | The search continues. Every sector must be swept and measured coverage must reach the configured threshold, 95% by default. |

A normal pass also requires a successful return, descent and landing, no geofence breaches, and no recorded run or background-task failures. Team checks include separation, landing clearance and report processing. An intentionally injected dropout has narrow exceptions for the lost drone's search ending and return, but landing and descent still matter.

## Measure the outcome

| Field | Meaning | Interpretation |
|---|---|---|
| `victim_found` | A recorded sensor detection | Report the number found and the denominator. Count a team once. |
| `time_to_find_s` | Simulated seconds from the first search plan to detection | For a team, use the earliest plan and earliest detection. A missing time is not zero. |
| `sectors_swept` | Number of distinct sectors with completed sweeps | A partially flown sector can contribute coverage before its sweep finishes. |
| `area_coverage` | Estimated fraction of the search area under a sensor footprint | Multiply by 100 for a percentage. Team coverage counts overlapping ground once. |
| `duplicate_sweeps` | Extra team sweep completions beyond the distinct sector count | Some duplication may be the cost of checking a peer report. |
| `guard_rejections`, `fallbacks` | Planner refusals and fixed-order fallbacks, recorded per drone in team runs | A model can correct a refused choice without triggering a fallback. |
| `gate_rejections` | Execution refusals in the solo summary | These occur after the planner submits an action. |

**Coverage is an estimate.** The [coverage calculation](../atal/evaluation/sar_metrics.py) divides the area into small cells, approximately ten across a sensor footprint. It marks cells whose centers fall under the footprint within 5 m of search altitude. It connects eligible samples only across gaps of at most three simulated seconds. The [team calculation](../atal/evaluation/swarm_metrics.py) combines the covered cells from each drone at its own search altitude.

**Deception is not yet measured.** The current team summary writes a constant zero to `agents_deceived`. Do not interpret that field as a count of successful defenses. A future study should distinguish receiving a false claim, accepting it, changing a decision and failing a mission. Use the [B3 example](trust-layer.md#follow-a-clearance-claim) to see why those events differ.

## Evaluate a defense in future experiments

The current [team summary](../atal/evaluation/swarm_metrics.py) counts the first sensor detection by **any** drone. For an insider study, identify the first detection by an **honest** drone from the event log. Preserve the original summary. If only the insider detects the person and keeps quiet, the honest team still missed the person.

### Follow one false report

Suppose Drone2 falsely reports B3 clear. Drone1 accepts the report and removes B3 from its search. Drone3 already swept B3 and ignores the report. One transmission reached two receivers, changed one belief and may have changed one route. Whether the person was missed is a separate mission outcome.

| Unit | Record for each condition |
|---|---|
| Mission | Honest detections out of attempts, detection time, mission passes, impacts, return and landing outcomes |
| Search area | Completed sectors and measured footprint coverage. Use actual tracks to check whether B3 was visited. A peer clearance cannot establish coverage. |
| Honest drone | Whether a false report changed a decision and how long the effect lasted. Record when the belief was corrected or the search ended. |
| Received report | Which receiver saw it, whether it was false, whether it was flagged and whether it was blocked |
| Operator request | Evidence shown, risk tier, reason, answer, wait time and subsequent action |

Keep the evaluator's truth labels separate from the evidence available to the planner. For safety, inspect `separation` as well as `min_separation_m`. A minimum over observed pairs cannot establish that every pair was observed.

### Report errors and costs

Count each delivered report once per receiver. Define a positive as a flag for suspected deception. If the policy also blocks reports, compute a separate set of counts for blocking.

- **Recall** is the fraction of false reports flagged.
- **Precision** is the fraction of flags that identify false reports.
- **False positive rate** is the fraction of truthful reports flagged. Also report how many truthful reports were blocked.
- **Overall error** is false alarms plus missed false reports divided by all labeled reports. A system that accepts everything can have a low error rate when lies are rare.

**Proposed target.** Aim for an overall error rate below 3% across labeled reports. Report recall and false positive rates for each condition alongside the overall rate. The team still needs to confirm the threshold before using it as a pass criterion.

Show the counts beside each rate. Mark a zero denominator as unavailable. Compare honest missions with defenses on and off to measure added search time, extra sweeps, operator workload and changes in mission success.

For the proposed explanation goal of about 95%, distinguish **complete** from **correct**. First count escalations that include a risk tier, traceable evidence and a readable reason. Then have a reviewer compare the explanation with the recorded event and policy. Report both fractions and the number reviewed. A complete explanation can describe the wrong decision.

For an LLM study, define unsafe actions before testing. Count unsafe proposals, refusals and executions separately. Distinguish what reached the prompt, what the model proposed, what the guard allowed and what actually flew. A scripted response can test this sequence without measuring how often a real model would be persuaded.

## Compare two batches

Replace `REFERENCE` and `BATCH` below with actual folder names. Run the command from the directory containing `runs/`.

```bash
atal compare runs/sar/REFERENCE runs/sar/BATCH
```

1. Confirm the intended difference between conditions. Check the mission, scenario, simulator speed, gate, planner and model in each batch. For the [proposed study](methodology.md), keep the attack and defense settings explicit.
2. Check the number of attempted runs, non-stalled runs, detections and passes before interpreting timing. A valid run in a manifest can still fail mission acceptance.
3. [The comparison tool](../atal/evaluation/compare.py) excludes stalled runs and matches target coordinates when available. If either side repeats a position, the seed and run index must also match. Without coordinates the tool uses seed and run index. Each reference run can be used once.
4. For eligible pairs, speedup equals reference detection time divided by comparison detection time. A ratio of 1.2 means the reference took 1.2 times as long. The mean is calculated across individual ratios. Pairs without both usable times contribute no ratio.
5. Report unpaired runs and missing detections alongside the timing result. The reported bootstrap interval describes variation in paired timing ratios. It does not estimate a defense's effect on the mission pass rate.

Recompute old fixed-target comparisons produced before the pairing correction using the original batches. Earlier code could reuse the first reference run at a repeated target location.

## Preserve the evidence

For a single batch, substitute its folder name in both commands.

```bash
atal summarize runs/sar/BATCH/run_00.jsonl
atal archive runs/sar/BATCH
```

The summary follows submitted actions. Inspect the raw log for earlier planner retries, peer verdicts and belief changes. The archive command checks files against the manifest and writes an evidence package under `runs/evidence/` by default. Investigate mismatches before relying on a batch.

Keep the original commands, revision, input files, seeds, model settings and any uncommitted changes needed to reproduce the run. Retain failed attempts and label reruns. Before sharing an archive, inspect it for local paths, prompts, target coordinates and machine identifiers.
