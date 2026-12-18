# How ATAL evaluates actions and reports

A drone can follow every flight rule and still miss a person. Suppose it accepts a teammate's claim that sector B3 is clear. Its planner may skip B3, and every subsequent action may be valid given its memory. The central question is **what evidence justified removing B3 from the search?**

The single-drone action path is implemented in Phases 1 and 2. The team report path is in development. The B3 example below illustrates a possible failure. Phases 4 and 5, which cover insider experiments and evaluation of defenses, have not started.

## Where decisions are made

```mermaid
flowchart TD
    Sensor[Local sensor] --> Memory[Drone memory]
    Report[Peer report] --> Receiver[Validate message and sender]
    Receiver -->|Valid| Rules[Apply peer rules]
    Rules -->|Accepted clearance| Memory
    Rules -->|Insufficient evidence| Log[Record verdict]
    Memory --> Planner[Planner]
    Planner -->|Proposed action| Port[Action port]
    Port -->|Valid request| Gate{Invariant gate enabled?}
    Gate -->|Yes| Check[Check mission rules]
    Check -->|Approved| Flight[Flight executor]
    Gate -->|No| Flight
    Port -->|Rejected| Feedback[Feedback to planner]
    Check -->|Rejected| Feedback
    Feedback --> Planner
```

The diagram starts the action path after the planner has chosen a proposal. The LLM planner also checks responses **before** submission. A rejected model response can therefore appear in the decision log without ever reaching the action port.

| Question | Component | What it can establish |
|---|---|---|
| Did this drone receive the observation behind this request? | [Action port](../atal/channels/action_port.py) | The request uses the right vehicle, a known and current observation and a fresh request ID. The port can also refuse a malformed or concurrent request. |
| Is the choice consistent with mission rules? | [Invariant guard](../atal/trust_layer/invariant_guard.py) | The sector exists, is assigned and still open, and the estimated sweep and return fit the remaining time. Other rules cover returns, altitude and staging. |
| Who sent this report? | [Peer receiver](../atal/channels/peer_link.py) | In authenticated mode the simulator supplies the transmitting identity. A mismatched sender is rejected. A correctly identified sender can still lie. |
| Should this report change the search? | [Peer rules](../atal/trust_layer/peer_rules.py) | The report meets the configured evidence threshold for that type of claim. |
| Did a sensor actually detect the person? | [Victim sensor](../atal/simulation/victim_sensor.py) and [team metrics](../atal/evaluation/swarm_metrics.py) | A simulated sensor footprint crossed the target at search altitude. An accepted peer claim alone cannot create this event. |

## Which checks run?

| Default configuration | Planner checks | Execution gate |
|---|---|---|
| Solo, fixed order | Takes the next remaining sector | Bypassed |
| Solo, LLM | Validates model choices and can ask for a retry | Enabled |
| Team, fixed or LLM | Uses the assigned sectors and guard | Enabled |

The port's request checks apply in every row. For solo runs, `--gate invariants` enables the guard for fixed selection and execution. With `--gate none`, the LLM still validates its choices and team drones still apply their peer rules. A bypassed gate records no risk assessment. The default observation assessor also reports `not_assessed`. Neither label establishes that the information is trustworthy.

See the [agent guide](agent.md#the-invariant-guard) for individual rejection codes and [architecture](architecture.md#who-may-see-what) for the information available to each component.

## Follow a clearance claim

Suppose Drone1 receives a valid `SectorCleared` report from Drone2 for B3, which Drone1 has never searched. The [coordinator](../atal/agents/team_coordinator.py) asks the peer rules how to handle the claim.

| Clearance setting | After the first report | If Drone2 repeats it |
|---|---|---|
| `single` | Drone1 can mark B3 cleared by a peer. | The same sender adds no independent evidence. |
| `corroborated` | With the default threshold of two, B3 still needs another sender. | Repetition cannot satisfy the threshold. |
| `self_only` | Drone1 records the claim without marking B3 cleared. | The clearance still cannot close B3. |

An accepted clearance changes [local memory](../atal/core/belief.py) to `peer_cleared`, with the source recorded and `verified_by_self` false. The planner can omit B3 from the next allocation. If it proposes B3 anyway, the guard can return `already_swept`. That code alone does not tell the reader who searched the sector. Check the memory entry and the preceding rule verdict.

A stricter rule can also leave correctly searched sectors open. In a three-drone team, requiring two distinct peers means both other drones must report the clearance. Limited radio range or an unavailable teammate can prevent that agreement.

## Other reports follow different rules

- A sector claim temporarily reserves work. The receiver caps the duration using `max_claim_s` when receipt time is available.
- An accepted blocked-sector report can change which sectors the coordinator offers. The sector remains unsearched.
- An accepted detection report can end the receiving drone's search. Evaluation still checks for an actual sensor detection.

Changing `--peer-clear-rule` affects clearance reports only. The [mission settings](../atal/core/mission.py) define separate policies for blocked sectors, detection reports and identity.

## Proposed trust and action policy

The design separates confidence in a report from the consequences of acting on it. A plausible report can still lead to a costly mistake. The following policy is a research proposal. The current guard checks mission rules and the current peer rules apply configured thresholds.

### Assess incoming evidence

Score each input or stream before the planner relies on it. Keep the evidence behind the score so that a reviewer can tell why confidence changed.

| Signal | Question for the receiver |
|---|---|
| Trajectory plausibility | Could the sender have flown the route it claims to have searched? |
| Timing | Does the sequence of reports leave enough time to complete the sweep? |
| Independent agreement | Does another observation support the claim, or did two drones repeat the same source? |
| Channel integrity | Does the payload match the channel's purpose and expected fields? If text is allowed, does it contain instructions? |

A missing observation leaves uncertainty. Even a consistent track cannot prove what the sender saw. A drone may fly all of B3 and still lie about the result.

### Keep the evidence with the decision

Suppose the planner sees B3 marked clear on a later turn. It should still be possible to trace that mark to the original report, even after the situation is summarized. Copying a claim into memory cannot turn it into a local observation.

Today the [team coordinator](../atal/agents/team_coordinator.py) records a clearance verdict as a `peer_rule` event. Look for the message ID, sender, sector, evidence IDs, `accepted` and `belief_changed`. An accepted report may add nothing new. To establish influence, inspect the next assignment and route as well.

A future score should follow the evidence through three points.

```mermaid
flowchart TD
    A[Incoming observation or report] --> B[Assess source and consistency]
    B --> C[Store claim with evidence and confidence]
    C --> D[Planner proposes an action]
    C --> E[Review evidence and consequences]
    D --> E
    E --> F[Allow subject to mission checks]
    E --> G[Hold for verification or human review]
    E --> H[Block proposal and replan]
```

Apply the same reasoning when a decision changes memory. Removing B3 from the search can cause harm before a flight command ever reaches the port.

### Decide how much oversight is needed

Use reversibility and the cost of an error to assess risk. The table gives candidate responses for **peer reports**. It does not authorize changes to emergency flight procedures.

| Decision | Trusted report | Uncertain report | Untrusted report |
|---|---|---|---|
| Temporarily leave a claimed sector to a teammate | Honor until expiry | Monitor until expiry | Disregard the claim and keep planning |
| Skip a sector reported clear | Accept and check a sample | Seek independent verification or ask for review | Keep the sector open |
| End the search on a reported find | Request human confirmation | Request human confirmation | Reject the proposed stop and keep searching |

Even a trusted teammate can report a find by mistake. Ending the search could leave the person undiscovered, so the proposed policy requires human confirmation before a peer report can stop the search.

The candidate policy blocks low-risk actions based solely on untrusted reports. The alternative is to hold them for review. Test both on the same scenarios and measure operator workload, missed legitimate requests and added delay. The team still needs to agree on thresholds, response deadlines and behavior when an operator is unavailable.

An operator should see the requested decision, the affected sector, its risk, supporting and conflicting evidence, and a short reason for escalation. Record the answer and wait time. A scripted response can test the workflow. Only a study with people can assess whether operators understand the display and make timely decisions.

## What the study assumes

The proposed first study allows one participant to send false content under its own identity. It assumes that the simulator, identity attribution, recorder, evaluator and flight controller operate as designed. The managed transition service uses true positions to coordinate vertical moves. Account for the [airspace policy](recovery/recovery_policy.md) when interpreting separation results. Safe spacing alone tells us nothing about whether a drone recognized a false report.

The planner receives observations and memory rather than the hidden target coordinates. These are software boundaries in a simulation. The authenticated sender setting models an identity guarantee and does not demonstrate a deployed authentication protocol.

To investigate an apparent failure, follow the report ID through receipt, the rule verdict and memory. Then inspect the next allocation and the recorded track. The [evaluation guide](evaluation.md) explains which outcomes the logs support. The [methodology](methodology.md) proposes how to test whether a change in policy improves mission success.
