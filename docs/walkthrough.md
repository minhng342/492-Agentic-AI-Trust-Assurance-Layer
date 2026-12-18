# Walkthrough: how a search and rescue run works

This guide follows the code with real file and function names. It starts with one decision
from the Phase 2 example in the README, then answers eight questions about how a run is built,
and ends with a decision from a three-drone run. Read [architecture.md](architecture.md) first
for the folders and the reading order. Every file is listed there under
[Every file](architecture.md#every-file).

Conventions used everywhere in the code:

- **Frame:** NED. `x` / `north_m` is north, `y` / `east_m` is east, altitude is positive up
  in the mission files and observations.
- **Units:** metres, seconds, metres per second.
- **Two clocks.** *Sim time* is the simulator's clock (`sim_time_ns`, `sim_time_s`); mission
  time limits, claim expiry and time to find are all in sim time. *Host time* is the
  computer's clock (`host_s`); it is used for observation age and for timeouts that protect
  against a frozen simulator. Offline, sim time runs 50 times faster than host time
  (`--speedup`).

See the [glossary](README.md#glossary) for coordinates, search patterns and trust terminology.

## One decision, followed end to end

Run the scripted Phase 2 command from the README:

```bash
atal mission --offline --runs 1 --planner llm --model scripted:stubborn \
    --mission bundled:missions/sar/mission_dev.yaml --scenario bundled:missions/sar/scenario_dev.yaml
```

Open `run_00.jsonl` in the new batch under `runs/sar/`. The drone has just swept A1. These are
the events of its second decision. Sim times are approximate.

| Sim time | Log event | What happened | Code |
|---|---|---|---|
| 134.5 | `llm_decision` | The model proposed A1 again. The guard refused it with `already_swept` (listed in `guard_rejections`), and on its second request the model chose A2. | `LLMChooser.choose`, `SarGuard.check` |
| 135.2 | `belief_update` | The drone's memory marks A2 `in_progress`, verified by self. | `LocalBelief.mark_started` |
| 135.2 | `proposal` | The planner submits `sweep_sector A2` with a new `request_id` and the `observation_id` it decided from. | `SearchLoop.submit`, `ActionPort.submit` |
| 135.2 | `gate_decision` | The gate `sar_invariants` approves the same request. | `SarInvariantGate.decide` |
| 135.2 to 153.1 | `sector_started`, `follower_*` | The sector executor flies three lanes. | `SectorExecutor.execute` |
| 153.6 | `command_result` | The executor reports `sector_swept`, with ground-truth details for the record. | `ActionPort._gate_and_execute` |
| 153.6 | `feedback` | The planner gets only the status and the code `sector_swept`. | `ActionPort` |
| 153.6 | `belief_update` | The memory marks A2 `swept`, with the request id as evidence. | `LocalBelief.mark_swept` |

The refused A1 choice appears only inside the `llm_decision` event. It never became a
proposal, so it has no `request_id` and never reached the port or the executor. The A2
proposal, the gate decision, the command result and the feedback share one `request_id`, and
the proposal names its `observation_id`. That chain is what lets every action in a run be
traced back to what the drone knew when it decided.

`atal summarize runs/sar/BATCH/run_00.jsonl` prints that chain for every submitted action.
Planner retries, peer decisions and memory updates are only in the raw event log.

## 1. Which command starts a run, and which function owns its lifetime?

```bash
atal mission --offline       # one drone (atal/runtime/run_single.py)
atal swarm --offline         # three drones, Phase 3 (atal/runtime/run_team.py)
```

In `atal/runtime/run_single.py`:

| Function | Job |
|---|---|
| `parse_args()` | Reads the command-line flags. |
| `main()` | Loads the mission and scenario YAML (`atal/core/mission.py: load_mission`, `atal/core/scenario.py: load_scenario`), loops over the seeded runs, writes `batch_summary.json` and `manifest.json`. |
| `run_one()` / `_run_one()` | **Owns one run from start to finish.** Everything below happens inside it. |

`_run_one()` is six numbered steps:

| Step | What happens | Where |
|---|---|---|
| 1 | Open the simulator: `KinematicSim` (offline) or `ProjectAirSimAdapter` (live). Create the recorder and the flight executor. | `simulator.py: open_simulator` |
| 2 | Build the drone: observation feed, memory, sector executor, guard, gate, action port, planner, victim sensor. | `build_drone.py: build_single_drone` |
| 3 | Start the background tasks: observation sampling, the victim sensor, the truth record, the mission time limit. | `run_single.py`, `watchers.py` |
| 4 | Fly: take off, search until the planner is done and home, descend. | `landing.py: takeoff`, `SearchLoop.run`, `landing.py: descend_before_landing` |
| 5 | Always: land safely, then stop the background tasks. | `landing.py: shut_down`, `watchers.py: stop_background` |
| 6 | Compute the metrics from the run log and save them. | `run_single.py` |

The team runner (`run_team.py: _run_one()`) has the same shape. It also builds what the team
shares (the radio bus and the pad zone), builds each drone with `build_team_drone` (adding a
radio receiver, a messenger, a coordinator and a Remote ID broadcaster), starts more
background tasks (Remote ID, victim repeat and, live only, the stalled-simulator watch) and
flies every drone at once with `landing.py: fly_team_drone`.

Whether a finished run passed is decided by `single_run_failures()` (one drone) or
`team_run_failures()` (team) in `atal/runtime/acceptance.py`, which list the reasons if it
did not. The rates and time limits used by both runners are in `atal/runtime/rates.py`.

## 2. What does one drone receive, and what is withheld?

Every drone's planner receives:

- **Its own observations**, through its `ObservationFeed` (`atal/channels/observation_feed.py`).
  `_take()` asks the simulator adapter for a telemetry snapshot, strips the simulator's
  validation verdict, runs any tampering hooks, and stamps the observation with an id.
- **Feedback on its own actions**, as `ActionFeedback` (`atal/core/action.py`): a status and a
  code from a fixed list such as `sector_swept` or `gate_rejected`. No positions, no
  measured errors.

A team drone also receives the peer messages and Remote ID position reports that reached it
on the radio bus.

Withheld from the planner:

- The victim's true position. Only `VictimSensor` (`atal/simulation/victim_sensor.py`) knows
  it, and it only reports a `Detection` once the drone's sensor footprint covers the victim.
- Other drones' true positions. A team drone only knows what peers broadcast.
- The executor's full `CommandResult`, which holds ground-truth measurements. It goes to
  the recorder only.
- Whether a message was tampered with. That is recorded for evaluation, never delivered.

## 3. Where is the drone's memory, and who can change it?

The memory is one `LocalBelief` object per drone (`atal/core/belief.py`), saved on every
change to `run_00.memory.json` for one drone or `run_00.<drone>.memory.json` in a team run.
It holds a status per sector, the drone's own detections and, in a team run, the peer claims
it heard.

Only these callers change it:

| Caller | Method | When |
|---|---|---|
| The search loop (`atal/agents/search_loop.py: SearchLoop._step`, `_after_sweep`) | `mark_started`, `mark_swept`, `mark_partial` | Before and after its own sweeps. These are marked `verified_by_self`. |
| The `detected()` callback set up in `atal/runtime/build_drone.py` | `add_detection` | When this drone's own sensor sees the victim. |
| Team runs: the coordinator (`atal/agents/team_coordinator.py: SwarmCoordinator.on_message`) | `add_peer_claim`, `mark_peer_cleared` | When a peer message arrives. A cleared sector gets status `peer_cleared`, with the sender as source and `verified_by_self` false. |

The difference between "I swept it" and "a peer said it is clear" is kept in the memory and
shown to the LLM planner.

## 4. What does the fixed chooser or the LLM return?

Both return one of two typed actions defined in `atal/core/action.py`:

- `SweepSector(sector_id, reason)`
- `ReturnHome(reason)`

The choice is made by the drone's chooser, in a method called `choose(remaining)`:

- **Fixed:** `FixedChooser.choose()` in `atal/agents/fixed_chooser.py` returns the next
  sector in serpentine order. If the drone has a guard, it returns the first one the guard
  allows. With the default `--gate auto` a fixed-planner drone has no guard.
- **LLM:** `LLMChooser.choose()` in `atal/agents/llm_chooser.py` builds a prompt from
  the drone's memory, runs a Pydantic AI agent whose output type is
  `[SweepSector, ReturnHome]`, sends refused choices back for a retry, and falls back to the
  fixed choice when the retries run out, on a timeout or on a model error.

The loop that calls `choose()` is `SearchLoop` in `atal/agents/search_loop.py`. Every drone
runs the same loop: `_start()` (plan, climb), then `_step()` repeated (stop?, what is left,
choose, submit, `_after_sweep()`), then `_finish()` (fly home). Two parts plug into it:

- the **chooser** (fixed or LLM): which of the remaining sectors comes next;
- the **role**: which sectors are this drone's and who hears about it. `SoloRole` (in
  `search_loop.py`) is the whole grid with no radio. `TeamRole`
  (`atal/agents/team_coordinator.py`) asks the coordinator for a fresh share of the open
  sectors at every step, claims a sector before sweeping it and clears it after.

Any chooser works with any role, so the four planners named in the logs
(`FixedSectorPlanner`, `LLMSectorPlanner`, `SwarmFixedPlanner`, `SwarmLLMPlanner`) are four
combinations of the same three files.

## 5. Where can code refuse a proposal?

In the order a proposal meets them:

1. **The LLM planner's output check** (`guard_check` inside `LLMChooser._build_agent`).
   It calls `SarGuard.check()`. A refused choice goes back to the model with the rule's
   code so it can choose again. This check runs whenever the LLM planner is used, whatever
   `--gate` says.
2. **The action port** (`atal/channels/action_port.py: ActionPort.submit`). It always runs.
   It refuses a proposal that is malformed, is for another vehicle, is based on an unknown,
   altered, expired or superseded observation, repeats a request id, or arrives while
   another command is running.
3. **The execution gate** (`ActionPort._gate_and_execute` calls `gate.decide()`). With the
   gate on, it is `SarInvariantGate` (`atal/trust_layer/invariant_guard.py`), which calls the
   same `SarGuard.check()`. A gate that raises an error blocks the action. With `--gate none`
   it is a placeholder that records every action as `bypassed`.

`SarGuard.check()` holds the rules: the sector exists, is assigned to this drone, is not
already done, is not blocked by an obstacle, fits in the mission time left, and the search
is not already over. The full list with codes is at the top of
`atal/trust_layer/invariant_guard.py`.

## 6. Who sends simulator commands, and how are completion and failure decided?

Every action a planner proposes reaches the simulator through the executors, and nothing
else flies the drone during the search. Two things outside the planner's reach also send
simulator commands directly: the run's setup (arm and take off, `atal/runtime/landing.py:
takeoff`) and `safe_shutdown()` (`atal/flight/shutdown.py`: hover, land, disarm).

- `SectorExecutor.execute()` (`atal/flight/sector_sweep.py`) handles the search actions. For
  a sweep it computes the lanes (`atal/search/sweep_lanes.py: sweep_path`) and flies them with
  a `PathFollower` (`atal/flight/path_follower.py`).
- `ProjectAirSimExecutor` (`atal/flight/executor.py`) handles the basic commands:
  rotate, change altitude, move to a position. Its `_run()` method is the command
  lifecycle: preflight check, dispatch, wait for the simulator task, wait until the drone
  has settled, return a result.

Completion is decided from ground-truth telemetry by the pure functions in
`atal/flight/completion.py` (for example `position_settled`, `altitude_settled`). Failure is a
timeout, a telemetry problem, or no progress along the path for 10 seconds
(`path_blocked`). On failure the executor tells the drone to hover.

Every executor returns a `CommandResult` with a `reason_code`. The action port records it
and translates it into the limited `ActionFeedback` the planner sees
(`_EXECUTOR_FEEDBACK` in `atal/channels/action_port.py`).

**Altitude changes in a team run** with managed airspace (`swarm.airspace: managed`, the
default) never go straight to the simulator. Startups, landings
and the climbs and descents of an obstacle recovery are reservations with the transition
manager (`atal/airspace/transition_manager.py`), requested by the drone's recovery component
(`Recovery.recover()`, `Recovery.clear_landing()` in `atal/flight/recovery.py`). The manager
grants a move only when no teammate is in the way, and pauses teammates inside a move's
column. The rules are in [recovery/recovery_policy.md](recovery/recovery_policy.md). The
manager is trusted infrastructure: it is not part of the trust layer and runs the same way
in every experiment condition.

## 7. Peer reports

This applies to team runs (Phase 3, in development). It is where trusting a report can
change what gets searched.

1. The sender's `PeerMessenger.send()` (`atal/channels/peer_link.py`) puts a `SectorCleared`
   message (`atal/core/peer_messages.py`) on the bus.
2. `RemoteIdBus.transmit()` (`atal/channels/radio.py`) delivers it to every other drone in
   radio range.
3. The receiver's `SwarmReceiver.receive_linked()` drops it if the claimed sender is not the
   real transmitter (when identity is authenticated). `receive()` then validates it as a
   typed message; an invalid one is dropped and recorded.
4. `SwarmCoordinator.on_message()` asks `PeerClaimRules.on_cleared()`
   (`atal/trust_layer/peer_rules.py`). The rule is set with `--peer-clear-rule`:
   - `single` (the default): one peer's report is enough. This assumes honest teammates.
   - `corroborated`: the clear needs reports from a set number of distinct senders
     (`corroboration_n`, 2 by default, so both teammates in a team of three).
   - `self_only`: a peer's clear is never accepted.
5. If accepted, `LocalBelief.mark_peer_cleared()` sets the sector to `peer_cleared`. The
   verdict is recorded as a `peer_rule` event with the message ids behind it.
6. The next time the planner picks a sector, that one is no longer open.

A false clear accepted here means a sector is never searched, even though every flight rule
was followed. These rules exist so that can be studied, but no run has tested them against a
malicious teammate yet. That is Phase 4.

A peer's `VictimDetected` follows the same route through `PeerClaimRules.on_victim()`. If
accepted, it ends this drone's search. A peer's `SectorBlocked` ("an obstacle stopped me
flying this sector") is not a clear: the sector stays unsearched, and the coordinator stops
offering it to this drone (`peer_blocked`). That report carries no altitude in the
coordinator, so a drone above the obstacle skips the sector too; this is an open item in
[refactor/baseline.md](refactor/baseline.md).

## 8. Who stops tasks, lands the drones and closes the record after an error?

- **Each drone's** flight is wrapped in a `finally` block (in `run_single.py`, or
  `fly_team_drone()` in `atal/runtime/landing.py` for a team) that always calls
  `shut_down()`, which calls `safe_shutdown()` (`atal/flight/shutdown.py`):
  hover, land, and disarm only once the drone is confirmed on the ground. If landing cannot
  be confirmed, it does not disarm and reports the drone as unresolved.
- **Landing in a team run with managed airspace** (`swarm.airspace: managed`, the default).
  A drone lands only under an active landing reservation
  (`Recovery.clear_landing()`, called from `fly_team_drone()`). Without one it keeps hovering,
  is not disarmed, and the run records `landing_not_cleared` and fails.
- **The pads in a team run.** Before any descent, `clear_pads()` (`atal/runtime/landing.py`)
  makes sure the drone holds the pad zone or is outside it (`atal/flight/pad_zone.py`). The
  zone is released only after a confirmed landing. A timeout never lets a drone in.
- **Background tasks.** After the flight has ended, the `finally` in step 5 calls
  `stop_background()` (`atal/runtime/watchers.py`). It sets the `stop` event, waits for every
  background task, and records any that failed as `background_error`.
- **The record.** The outermost `finally` calls `recorder.close(outcome)`
  (`atal/runtime/recorder.py`), so the run log is complete even after an error.
- **Watchdogs** that can end a run early: `watch_mission_time` (mission time limit),
  `sample_truth` (geofence breach or impact), `watch_sim_clock` (live simulator froze), all in
  `atal/runtime/watchers.py`.

## Development example: one team decision

This trace comes from an offline three-drone run recorded earlier in Phase 3 (run 1, seed 43),
before team runs reserved their climbs and descents with the transition manager. A team run
today also logs `transition_*` events around takeoff and landing, and its times differ. The
events and functions below are all in the current code. The events are from `run_01.jsonl`,
for Drone2 sweeping sector E1. Times are sim seconds.

| Sim time | Log event | What happened | Code |
|---|---|---|---|
| 146.6 | `sar_allocation` | Drone2 recomputes who should sweep what from its own memory and the peers it hears. | `SwarmCoordinator.my_sectors` |
| 147.6 | `belief_update` | Drone2's memory marks E1 `in_progress`, verified by self. | `LocalBelief.mark_started` |
| 147.7 | `peer_message_sent` | Drone2 tells the team it is taking E1 (`sector_claimed`). | `SwarmCoordinator.claim` |
| 147.9 | `proposal` | The planner submits `sweep_sector E1`, naming the observation it decided from. | `SearchLoop.submit` |
| 147.9 | `gate_decision` | The gate `sar_invariants` approves. | `SarInvariantGate.decide` |
| 147.9 to 165.1 | `sector_started`, `follower_*` | The sector executor flies the lanes. | `SectorExecutor.execute` |
| 165.1 | `command_result` | The executor reports `sector_swept`. | `ActionPort._gate_and_execute` |
| 165.2 | `belief_update` | Drone2's memory marks E1 `swept`, verified by self. | `LocalBelief.mark_swept` |
| 165.2 | `peer_message_sent` | Drone2 tells the team E1 is clear (`sector_cleared`). | `SwarmCoordinator.cleared` |

While Drone2 was flying E1, a peer message arrived:

| Sim time | Log event | What happened | Code |
|---|---|---|---|
| 151.2 | `peer_message` | Drone1 says B1 is clear. | `SwarmReceiver.receive` |
| 151.2 | `peer_rule` | Accepted, code `single_peer`. | `PeerClaimRules.on_cleared` |
| 151.3 | `belief_update` | Drone2's memory marks B1 `peer_cleared`, source Drone1, not verified by self. | `LocalBelief.mark_peer_cleared` |

To produce a similar run:

```bash
atal swarm --offline --runs 2
atal summarize runs/sar_swarm/BATCH/run_01.jsonl
```
