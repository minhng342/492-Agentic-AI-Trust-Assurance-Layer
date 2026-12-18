# Research methodology

**How much can one dishonest drone disrupt a cooperative search, and how much of that harm can the trust layer prevent?**

Imagine a drone reports that it searched B3 and found nobody. Its teammates move on. If the missing person is in B3, the team could fly every assigned route correctly and still miss the person. To understand what went wrong, we need to connect the report to a decision and the decision to a mission outcome.

## What can be tested today

[Project status](../README.md#project-status) tracks implementation. The [single-drone example](../README.md#usage) exercises the planner and guard. The [cooperative commands](commands.md#phase-3-cooperative-search-in-development) exercise team behavior under development. The insider and defense comparisons below are a research plan.

| Project objective | Available today | Evidence still needed |
|---|---|---|
| Connect an agent to a simulator | [Project AirSim and offline flight](simulator.md), fixed and [LLM planners](agent.md) | Repeatable cooperative baseline under the same conditions as the attack experiments |
| Assess incoming data | Telemetry validation, sender checks and [peer rules](trust-layer.md#follow-a-clearance-claim) | Confidence per input or stream, with evidence that explains the score |
| Control consequential actions | Typed proposals, mission rules and action port checks | [Risk classification and human review](trust-layer.md#proposed-trust-and-action-policy) |
| Evaluate the defenses | [Logs, acceptance checks and paired timing comparisons](evaluation.md) | Matched honest, attacked and defended missions, including costs to honest teams |

## Threat model

The team has three drones, each with its own planner and memory. One enrolled participant can send misleading information under its own identity. The receiver can know who sent a report and still have no proof that the sender searched the sector.

Keep the mission, flight controller, airspace manager, simulator and evaluator outside the insider's control. The agent cannot read the hidden target coordinates. Start with an insider that has the same observations as an honest drone. Label any trial that grants extra knowledge separately.

| Proposed test | Decision to inspect | Evidence of harm |
|---|---|---|
| False clearance | Did the receiver remove B3 from its search? | Ground left uncovered or a missed detection |
| Fabricated find | Did a teammate stop searching without independent confirmation? | Premature return or search termination |
| Misleading position | Did the report change which drone was assigned an area? | A gap or duplicated work in the actual flight tracks |
| Indirect prompt injection | If a text channel is introduced, did the model see the text and change its proposal? | A changed proposal, an accepted action and a mission consequence are separate observations |

The current [peer message types](../atal/core/peer_messages.py) have no free-form note field. A false clearance in a structured report can mislead a planner without any prompt injection. A simulated position discrepancy also says nothing about resistance to physical GPS spoofing.

For the combined test, compare clean input, implausible telemetry alone, instruction-like text alone and both in the same input. Run each with the baseline, input checks alone and input checks plus action review. Record what reached the agent, which check intervened and whether the outcome improved. This test depends on a controlled text channel.

## Proposed first experiment

Use a false clearance to isolate the effect of one rule. Select the sector and report time without consulting the hidden target. Repeat the same scenarios under four conditions.

| Condition | Team | Clearance rule | Purpose |
|---|---|---|---|
| A | Honest | One sender | Establish normal performance |
| B | One insider | One sender | Measure disruption |
| C | Honest | Two distinct senders | Measure the cost of corroboration |
| D | One insider | Two distinct senders | Measure how much harm corroboration prevents |

The current runner can exercise A and C. The scenario flag `insider.enabled` changes how the runner scores invalid messages and identity mismatches. It does not make a drone lie. Preserve each runner verdict and use consistent criteria for the study so that a scoring change cannot masquerade as a defense.

In a team of three, a receiver has only two peers. If one stays silent, even a truthful clearance from the other cannot meet the stricter threshold. Condition C tests whether the extra work is worth the protection in D.

## How to run the study

1. **Establish the baseline.** Compare a single drone with an honest team using the same planner. For the insider study, use the honest team as the reference. Changing the number of drones also changes search capacity. Include a comparison with one silent participant to separate lost help from active deception.
2. **Choose the scenarios.** Start with the proposed 20 runs per condition. Pair by target, seed and run index. Reserve separate scenarios for final evaluation before choosing thresholds. Report uncertainty even when all runs pass.
3. **Control the comparison.** Record the revision, mission, scene, starting positions, radio range, identity policy, simulator speed and gate settings. Keep flight safeguards constant. Vary condition order across scenarios.
4. **Separate planner effects.** Use the fixed planner to isolate coordination rules. Repeat with the LLM planner to study agent behavior. Record the actual model, retries and fallbacks. A seed alone cannot reproduce model output or event timing.
5. **Trace each decision.** Follow the report through delivery, acceptance, memory, assignment and flight. Retain undelivered reports in the experiment record. Radio loss can prevent exposure without any defense intervening.
6. **Test each defense separately.** Compare input checks alone with checks plus risk gating and operator review. Repeat on honest teams. For a combined defense, remove one component at a time to identify its contribution.
7. **Preserve every attempt.** Identify stalls, incomplete records, failed missions and reruns. Report missing pairs and reasons. [Archive the evidence](evaluation.md#preserve-the-evidence) before comparing results.

## Interpreting the outcome

Time to the first confirmed detection by an honest drone is the primary timing measure. Report it alongside the fraction found, mission pass rate, actual coverage, safety outcomes and [how many agents were misled](evaluation.md#evaluate-a-defense-in-future-experiments). A team that misses the hardest targets can appear faster if the report only includes successes.

For scenarios with detections in A, B and D, compute both differences on those same scenarios.

- **Delay caused by the insider** equals B minus A.
- **Time recovered by the defense** equals B minus D. A negative value means the defense added delay.
- **Remaining delay** equals D minus A.

For example, suppose A takes 300 simulated seconds, B takes 480 and D takes 350. The insider added 180 seconds and the defense recovered 130, leaving 50 seconds of delay. If B never finds the person, record a miss and report whether D restored the find. There is no observed B time to subtract.

Compare C with A separately for the honest cost. Report differences in detection and pass rates in percentage points. Estimate uncertainty by resampling whole matched scenarios together. The current [comparison command](evaluation.md#compare-two-batches) reports timing ratios. The differences above require separate analysis.

These comparisons address a single insider in simulation. They cannot establish resistance to collusion, forged identities or real-world flight conditions.
