# ATAL documentation

[Project overview and first run](../README.md) · [Installation](setup.md) · [Commands](commands.md) · [Contributing](../CONTRIBUTING.md)

ATAL studies how a malicious drone could disrupt a simulated search and rescue mission and whether a trust layer can limit that disruption. The completed single-drone work provides the baseline. Cooperative search is in development. The research guides distinguish future experiments from commands you can run today.

## Explore the research

| Question | Guide |
|---|---|
| How could a malicious drone change the outcome of a mission? | [Research methodology](methodology.md) |
| How does a drone decide whether to trust a report or execute an action? | [Trust layer](trust-layer.md) |
| What does a passing run prove, and how do I compare experiments? | [Evaluation](evaluation.md) |

For a design review, follow one example from the [false clearance experiment](methodology.md#proposed-first-experiment) through [the decision about B3](trust-layer.md#follow-a-clearance-claim) to [the evidence needed to measure harm](evaluation.md#evaluate-a-defense-in-future-experiments).

## Follow one decision

1. [Run the scripted Phase 2 example](../README.md#usage). It works without a model server or API key.
2. [Trace the second decision](walkthrough.md#one-decision-followed-end-to-end). The model proposes A1 again, the guard rejects it, and the planner submits A2.
3. [Inspect the results](commands.md#reviewing-results). `atal summarize` shows the rejected choice beside the action that was submitted.

A rejected sector shows that the guard applied a mission rule. Whether a false report can cause a drone to skip a sector is a separate research question.

## Find a guide

| I want to… | Start here |
|---|---|
| Install Python dependencies, run CityEnviron or configure a provider | [Setup](setup.md) |
| Choose a planner, run a batch or compare results | [Commands](commands.md) |
| Understand the planner, model settings, retries and fallback | [Agent and models](agent.md) |
| Understand scenes, telemetry, flight commands and landing | [Simulator and flight interface](simulator.md) |
| See how components connect and what each component can know | [Architecture](architecture.md) |
| Trace a run through the code and event log | [Walkthrough](walkthrough.md) |
| Understand managed team flight, reservations and recovery | [Recovery policy](recovery/recovery_policy.md) |
| Check what does not work yet | [Known issues](known-issues.md) |

## Glossary

| Term | Meaning in ATAL |
|---|---|
| Agent | The part of a drone that uses observations and memory to decide what to do. |
| Planner and chooser | The planner runs the search loop. Its chooser selects a sector or recommends returning home. The chooser can use fixed rules or a large language model (LLM). |
| Action port | The interface that checks a request before forwarding it for execution. |
| Invariant guard | Mission rules that can reject a proposed action, such as searching a completed sector again. |
| Execution gate | The check between a valid request and flight execution. It can apply the invariant guard or be bypassed. |
| Provenance | Where a belief came from, such as a local observation or a teammate's report. |
| Corroboration | Independent support for a claim. The current clearance rule counts distinct senders. |
| Action risk | How hard a decision is to reverse and what an error would cost. |
| Escalation | A proposed handoff to an operator for a decision, with the evidence and reason for review. |
| Ground truth | The simulator's record of what actually happened, including the hidden target position. |
| Geofence | The mission boundary used to check whether the drone left its permitted area. |
| Voronoi partition | A division of sectors by proximity to reference points, such as the drones' positions. |
| Serpentine order | Visiting sectors across one row, then reversing direction across the next row. |
| Boustrophedon sweep | Flying parallel lanes back and forth **within** a sector, like mowing a lawn. |
| NED | North, east, down. A negative vertical coordinate means a point above the origin. |
| Kinematic simulator | The offline model that moves drones using positions, velocities and acceleration limits. |

## Historical records

The [build log](history/build_log.md) and notes for [Phase 1](history/phase1.md), [Phase 2](history/phase2.md) and [Phase 3](history/phase3.md) describe earlier versions and development runs. Use the current guides above for commands and project status.

The [reorganization record](refactor/README.md) covers the November 2026 restructuring and the reference runs used to check it.
