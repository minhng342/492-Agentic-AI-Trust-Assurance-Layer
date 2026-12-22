# Known issues

Limitations that exist in the current code. Each one was checked against the code in December 2026. Fix one in its own change, with a test, and remove its entry in the same pull request. Planned work that has not started, such as the insider attacks, is in the [methodology](methodology.md) instead.

## Team search (Phase 3, in development)

### A blocked sector is skipped at every altitude

- **Impact:** A search can end with a reachable sector unsearched, so the person may be missed.
- **Where:** `atal/agents/team_coordinator.py`, in `SwarmCoordinator.on_message`
- **Now:** Drone1 at 150 m is stopped by a tower that tops out at 165 m and reports the sector blocked. Drone3 at 170 m could fly over it, but skips the sector too. The message carries the sender's altitude, but the coordinator only logs it.
- **Possible fix:** Compare the reported altitude with the receiver's own, and record "could not reach" separately from "searched and clear".

### A refused descent blocks the sector for the whole team

- **Impact:** The transition manager is meant to keep drones apart, but it can also change which sectors the planners are offered. That matters when interpreting a team result.
- **Where:** `atal/agents/search_loop.py`, in `SearchLoop._come_down_for`
- **Now:** If an obstacle blocks a drone's descent into a sector, the drone marks it blocked and tells its teammates, who then skip it.
- **Possible fix:** Send a separate cause for a blocked descent, so teammates can still try the sector.

### Team runs do not repeat for a given seed

- **Impact:** One run, or one pair of runs, cannot show that a change made the team faster or slower.
- **Where:** Task timing in the offline simulator and the search split in `atal/search/allocation.py`
- **Now:** The seed fixes the hidden target, not the order in which drones act. Four runs of the default team scenario with seed 42 found the person after 423, 558, 565 and 625 simulated seconds. A single drone repeats within about 2%.
- **Possible fix:** Compare batches, as the [evaluation guide](evaluation.md#compare-two-batches) describes. Making single runs repeat would need a simulator that schedules every drone's work itself.

### Model errors are missing from team logs

- **Impact:** A slow or failing model is harder to diagnose in a team run.
- **Where:** `atal/runtime/build_drone.py`, in `build_team_drone`
- **Now:** Only the one-drone runner records `llm_rate_wait` and `llm_error` events. A team log still shows each decision, its delay and any fallback.
- **Possible fix:** Attach the recorder to the shared model once per team run.

### `agents_deceived` is always zero

- **Impact:** The field could be mistaken for evidence that a defense worked.
- **Where:** `atal/evaluation/swarm_metrics.py`
- **Now:** The team summary writes a constant. Nothing measures deception yet.
- **Possible fix:** Compute it from the event log when the Phase 4 metrics are defined, or remove it until then.

## Flight and simulation

### Live drones can climb above their layer in turns

- **Impact:** A live team run can fail with `unauthorised_motion` although no drone chose to change altitude.
- **Where:** `atal/flight/path_follower.py` and the `--corner-slowdown` option
- **Now:** In the November 2026 lab runs, drones climbed up to about 2 m above their layer in lane turns, and once 3.1 m. `--corner-slowdown` slows the drone before corners to prevent this. It is off by default.
- **Possible fix:** Turn the option on by default after the remaining live checks.

### A drone that leaves the pads descends without permission

- **Impact:** A managed team run can fail with `unauthorised_motion`, and the drone descends through altitudes the transition manager has not cleared. Fix this before relying on obstacle experiments with managed airspace.
- **Where:** `atal/flight/sector_sweep.py`, in `SectorExecutor.leave_pad_zone`
- **Now:** After an obstacle recovery, a drone flies home at a higher transit level. If it then times out waiting for the landing pads, it flies out of the pad zone at its search altitude instead of staying at that level. The transition manager detects the descent, so the run fails. This happens occasionally in the test `test_an_obstacle_above_every_transit_level_ends_the_drone_lost_not_through_it`.
- **Possible fix:** Leave the pad zone at the altitude the drone currently holds, and test it with a forced pad timeout.

### The full mission flies too low for CityEnviron

- **Impact:** A live run of the full mission can hit buildings.
- **Where:** `atal/configs/missions/sar/mission.yaml`, the default for `atal mission`
- **Now:** It searches at 60 m, which does not clear the city scene. The dev mission searches at 150 m. Pass `mission_dev.yaml` and `scenario_dev.yaml` for live runs, as the [command reference](commands.md#running-with-project-airsim) does.
- **Possible fix:** Choose a safe altitude or a different scene, then check it live.

### Separation checks allow long gaps in fast offline runs

- **Impact:** Two drones could pass too close between position samples without failing the run.
- **Where:** `atal/evaluation/swarm_metrics.py`, in `separation`
- **Now:** The allowed gap is 2 seconds plus a quarter of the speedup, so 14.5 simulated seconds at the default 50 times speed. The allowance predates the clock fix that removed long gaps.
- **Possible fix:** Measure the gaps in current runs and tighten the allowance.

### The battery setting is not enforced

- **Impact:** Setting `min_battery_pct` does not bring a drone home.
- **Where:** `atal/core/mission.py`, in `Limits`
- **Now:** The value is validated and recorded, but nothing reads it during flight.
- **Possible fix:** Add a battery model and a guard rule, or remove the setting.

The [recovery policy](recovery/recovery_policy.md#16-limits) lists the limits of obstacle recovery, such as obstacles being known only by contact.

## Separation of truth and agents

### Agents hold the run recorder

- **Impact:** Keeping ground truth away from an agent depends partly on convention.
- **Where:** `atal/runtime/build_drone.py` and `atal/runtime/recorder.py`
- **Now:** Agents only call `record()`, but the object they hold also exposes the path of the run log, which contains the true positions.
- **Possible fix:** Give agents an object that can only write events.
