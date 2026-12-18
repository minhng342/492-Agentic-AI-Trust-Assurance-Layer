# The simulator and the flight interface

This guide covers everything between a drone's accepted action and the simulated world: the
two simulators the runs can use, the Project AirSim scenes, how telemetry is read and checked,
and how commands are flown and landed. [setup.md](setup.md#2-live-flight-with-project-airsim)
covers installing Project AirSim. [agent.md](agent.md) covers the deciding part of a drone.

## Two simulators, one interface

Every run uses one of two simulators. `open_simulator()` in `atal/runtime/simulator.py` picks
it from the `--offline` flag.

| | Offline kinematic simulator | Project AirSim |
|---|---|---|
| File | `atal/simulation/kinematic_sim.py` | `atal/simulation/airsim.py` |
| Chosen by | `--offline` | the default (no `--offline`) |
| World | Flat, empty, optional test boxes (`--obstacle`) | Unreal Engine CityEnviron, with buildings |
| Flight model | Point mass with an acceleration limit | Project AirSim's fast-physics quadrotor |
| Speed | 50 times real time by default (`--speedup`) | Real time |
| Needs | Nothing beyond the Python package | The CityEnviron binary, a GPU and a display |
| Use it for | Tests, quick checks, batches of runs | Live checks and the demo |

Both expose the same calls, so the rest of the code does not know which one it is talking to:

| Call | Returns |
|---|---|
| `drone(vehicle_id)` | An object with the Project AirSim drone commands (below) |
| `get_snapshot(vehicle_id)` | One `TelemetrySnapshot` (`atal/core/telemetry.py`) |
| `latest_poses()` | Cached timestamps and NED positions for drones with available poses |
| `collision_log(vehicle_id)` | Retained collision records, oldest first |

The offline simulator is not a flight-dynamics model. It exists so the whole pipeline can be
run and tested on any machine. Label results with the simulator used. Neither environment establishes real aircraft performance.

For how recorded positions become coverage estimates, see [evaluation](evaluation.md#measure-the-outcome).

### What counts as ground truth?

The flight controller uses simulator state to execute an approved route. The agent
receives a limited observation. The evaluator can later compare the route with the
hidden target and actual flight tracks. A plausible observation, a valid command and
a successful search are three different things.

For example, reporting a different position to a planner does not physically move
the simulated drone. Check the recorded flight track to establish where it went.
The simulation does not reproduce satellite radio signals or establish how a
physical GPS receiver would respond.

## Coordinates and units

- **Frame.** NED: x is north, y is east, z is down, in metres. A drone at 150 m altitude has
  z = -150. Mission files and observations use altitude (positive up) instead of z.
- **Mission grid.** The mission's `area.origin` is the south-west corner of the grid in the
  same north/east frame. Sector ids read like a chessboard on a north-up map: the letter is
  the column from west to east, the number is the row from south to north, and A1 is the
  south-west corner.
- **Time.** *Sim time* is the simulator's clock. Mission limits, time to find and claim expiry
  use it. *Host time* is the computer's clock, used for timeouts that protect against a frozen
  simulator. Offline, sim time runs `--speedup` times faster than host time.

## Project AirSim

### Version

The runs use Project AirSim v1.0.1 with the CityEnviron environment and the Python client
`projectairsim==1.0.2`. The client does not install on Python 3.13, so use 3.12.

### Scenes

A scene file tells the simulator which drones to spawn, where, and with which robot
configuration. The bundled scenes are in `atal/configs/sim_config/` and ship inside the
package. `--scene` takes a bundled name such as `bundled:sim_config/scene_sar_one_drone.jsonc`
or a path to your own file.

| Scene | Drones | Used by |
|---|---|---|
| `scene_sar_one_drone.jsonc` | Drone1 at (0, 0) | `atal mission` (default) |
| `scene_sar_three_drones.jsonc` | Drone1 to Drone3, 3 m apart along the east axis | `atal swarm` (default) |
| `scene_basic_drone.jsonc` | One drone | The legacy bring-up scripts and the earlier LLM pilot |
| `scene_three_drones.jsonc` | Three drones | Legacy multi-drone checks |
| `scene_five_drones.jsonc` | Five drones | Sam's search and rescue prototype (`legacy/demos/`) |
| `scene_ten_drones.jsonc` | Ten drones | Legacy ten-drone demo |
| `scene_inspection_5.jsonc`, `scene_inspection_5_wide.jsonc` | Five drones | The Phase 0 corridor scenario (legacy) |

Every drone uses `robot_quadrotor_fastphysics.jsonc`. A scene's robot files must sit in the
same folder as the scene. The runner checks this before connecting and says which file is
missing.

Things worth knowing about the search scenes:

- Each drone's `origin.xyz` is its spawn point in NED. `-4.0` in z puts it 4 m above the scene
  origin so it does not spawn inside the ground.
- The spawn point has to match the drone's start point in the scenario file. Before flying,
  the runner compares the two and refuses to fly if they are more than 5 m apart horizontally
  (`SPAWN_TOLERANCE_M` in `atal/runtime/rates.py`). If you move a drone in the scene, move it
  in the scenario too.
- The clock is `steppable` with a 3 ms step, and the simulator runs it in real time.
- The dev mission flies at 150 m because the east side of the grid runs into a tower taller
  than 60 m in CityEnviron. Team drones fly at 150, 160 and 170 m (`swarm.layer_spacing_m`).

To add a scene, copy the closest bundled one into your own folder with the robot file next to
it, change the actors, and pass its path to `--scene`.

### The adapter

`ProjectAirSimAdapter` in `atal/simulation/airsim.py` handles telemetry for the
Project AirSim client. It connects, loads the scene, subscribes to telemetry and turns what it
gets into one `TelemetrySnapshot` per drone.

```python
from atal.simulation.airsim import ProjectAirSimAdapter

with ProjectAirSimAdapter(vehicle_ids=["Drone1"], scene="scene_sar_one_drone.jsonc") as adapter:
    snap = adapter.get_snapshot("Drone1")
    print(snap.position_ned_m, snap.validation_status)
```

The client talks to the simulator on two local ports: 8989 for topics and 8990 for service
requests. The adapter uses:

| Source | Kind | Used for |
|---|---|---|
| `actual_pose` topic | Pushed, about 330 Hz | Freshness, and the speed at the moment of a collision |
| `collision_info` topic | Pushed, on each event | The collision history |
| `get_ground_truth_kinematics()` | Requested | Position, orientation, velocity and acceleration at one sim time |
| `get_ground_truth_geo_location()` | Requested | Latitude, longitude and altitude above sea level |
| `get_landed_state()` | Requested | The simulator's own landed or flying flag |

GPS, barometer and magnetometer are turned off in the robot file and are not used.

The adapter catches errors in topic callbacks so a malformed message does not interrupt
later updates. For each drone the live collision log keeps the first 2,000 records and
the latest 1,000 once the buffer fills. Check `collision_log_dropped(vehicle_id)` for gaps.

Two separate limits apply. The snapshot pull runs on a worker thread with a default
20-second host timeout. A timeout marks the adapter stalled and raises `SimStalled`.
The live team runner also watches for 30 host seconds without simulation clock progress.
These limits detect a stall. Total shutdown time depends on outstanding operations.

### Telemetry checks

The adapter can return a snapshot with validation errors. A stalled pull can instead
raise before any snapshot is available. `atal/simulation/telemetry_checks.py` distinguishes
three outcomes.

| Status | Meaning |
|---|---|
| `valid` | No errors. Only a valid snapshot may justify a command |
| `stale` | Well formed, but the pose stream stopped arriving or its sim time stopped moving |
| `invalid` | A data problem: bad timestamp, a NaN or infinite value, an impossible speed or acceleration, pose and kinematics too far apart in time |

The limits come from what the early live passes actually returned: timestamps of 0, NaN
fields, a latitude and longitude of 0, and one velocity of -6.7e29. Warnings (collision
impacts, a landed flag that disagrees with motion) are listed but do not change the status.

The simulator's `landed_state` can stay `flying` for about 12 s after touchdown, so the code
uses its own `ground_state` instead. A drone counts as grounded when it is still and either
the simulator says `landed` or it touched an upward-facing surface slowly and stayed still for
1 s near that contact.

## The flight interface

An action from the agent reaches the simulator through these layers:

```mermaid
flowchart TD
    Port["Action port<br/>channels/action_port.py"] --> Sweep["SectorExecutor<br/>flight/sector_sweep.py"]
    Sweep -->|"sweep lanes"| Follower["PathFollower<br/>flight/path_follower.py"]
    Sweep -->|"climb, single moves"| Exec["ProjectAirSimExecutor<br/>flight/executor.py"]
    Follower -->|"move_by_velocity, 10 Hz"| Sim["Simulator<br/>simulation/"]
    Exec -->|"move_to_position, rotate, hover"| Sim
    Sim -->|"TelemetrySnapshot"| Follower
    Sim -->|"TelemetrySnapshot"| Exec
```

| Layer | File | Job |
|---|---|---|
| Sector executor | `atal/flight/sector_sweep.py` | Turns `sweep_sector`, `return_home`, `move_to_position` and `change_altitude` into flight |
| Path follower | `atal/flight/path_follower.py` | Flies a polyline smoothly with velocity commands |
| Command executor | `atal/flight/executor.py` | Runs one simulator command through a fixed lifecycle |
| Completion checks | `atal/flight/completion.py` | When a command counts as finished |
| Obstacle recovery | `atal/flight/recovery.py` | What happens after a wall hit or a blocked path |
| Pad zone | `atal/flight/pad_zone.py` | One drone at a time over the landing pads |
| Shutdown | `atal/flight/shutdown.py` | Hover, land, and disarm only when on the ground |

The diagram follows search actions. The runtime handles takeoff and shutdown separately.
Flight control uses simulator ground truth for command execution and completion checks.
The agent receives limited feedback. A misleading observation can therefore change the
selected destination even when flight control follows the requested route.

### Simulator commands

These are all the Project AirSim drone commands the package sends:

| Command | Sent by | When |
|---|---|---|
| `enable_api_control()`, `arm()`, `takeoff_async()` | `atal/runtime/landing.py` | Start of a run |
| `move_by_velocity_async()` | Path follower, executor | Every sweep, at 10 Hz, 0.3 s per command |
| `move_to_position_async()` | Executor | Climbs, single moves, corrections |
| `rotate_to_yaw_async()` | Executor | Heading changes |
| `hover_async()` | Executor, follower, recovery, shutdown | After any failure, and to stop |
| `land_async()`, `disarm()`, `disable_api_control()` | `atal/flight/shutdown.py` | End of a run |

### Sweeping a sector

`sweep_sector` builds back-and-forth lanes for the sector from the sensor footprint and
overlap (`atal/search/sweep_lanes.py`). The path starts where the drone is, so the transit
from the last sector is part of it. The path follower flies the whole thing as one polyline:
every 0.1 s it reads a snapshot, aims at a point a little further along the path, and sends a
0.3 s velocity command. If updates stop, the velocity command expires after its stated duration.
Braking can take longer.

Common sweep and return-home result codes are listed below.

| Code | Meaning |
|---|---|
| `sector_swept` | Every lane was flown |
| `sweep_stopped` | Interrupted by a detection or the time limit |
| `home_reached` | Back over the launch point |
| `path_blocked` | No progress for a while, usually an obstacle. The drone hovers |
| `path_failed` | Bad telemetry, a timeout or the drone was on the ground. The drone hovers |
| `pad_zone_timeout` | A teammate held the landing area too long (team runs) |
| `unknown_sector` | Not a sector of this mission. Nothing was sent |

Simple Flight's own position hold tends to circle the target at diagonal headings, which is
why sweeps use the velocity follower and why position commands finish with a velocity
approach.

### One command's lifecycle

Every command in `atal/flight/executor.py` goes through the same five steps:

1. **Preflight.** A fresh snapshot must be valid and airborne, or the command is refused and
   nothing is sent.
2. **Dispatch.** The command is sent to the simulator.
3. **Task wait.** Wait for the simulator's task, with a deadline, checking telemetry about
   10 times a second.
4. **Settle.** Wait until the drone has been on target for a short dwell in sim time.
5. **Result.** Return a `CommandResult`. On a failure after dispatch, the executor
   attempts to hover. Cancelling the Python task alone cannot stop simulator motion.

Several components enforce mission limits. The guard checks proposed sector choices,
estimated time and specific altitude requests. The sector executor checks permitted
altitudes. The [runtime watcher](../atal/runtime/watchers.py) samples the actual position
and interrupts the executor on a geofence breach. A breach fails run acceptance.

### Landing and shutdown

`safe_shutdown()` checks whether the drone is already grounded. A grounded drone may
disarm without a reservation. During managed team flight, an airborne drone needs
an active landing reservation. Without clearance, shutdown attempts to hover and
withholds landing and disarm. Solo and unmanaged team flights have no transition manager.

When landing is permitted, shutdown attempts to hover and land. If it cannot confirm
touchdown, it reports the drone as unresolved and withholds disarm. If hover also fails,
the drone’s state is unknown. See the [recovery policy](recovery/recovery_policy.md#12-cleanup-and-shutdown-obey-the-same-policy).

## The offline simulator

`KinematicSim` in `atal/simulation/kinematic_sim.py` stands in for Project AirSim:

- Each drone is a point mass. Its velocity follows the commanded velocity with an acceleration
  limit. Position commands fly straight to the target. Takeoff climbs to a fixed height and
  land descends to the ground.
- Velocity commands last their given duration in sim time and then the drone brakes to a
  hover, like Project AirSim.
- There is no wind and there are no buildings. `--obstacle NAME:N_MIN,N_MAX,E_MIN,E_MAX,TOP_M`
  adds an axis-aligned box for testing obstacle recovery. A drone that flies into a box below
  its top stops horizontally and gets a wall impact in its collision log.
- One clock drives everything. A clock task moves the world in fixed steps, and a stall on the
  host slows sim time instead of skipping it. Reads and commands never move the world, so how
  often code reads cannot change a trajectory.
- Code that polls on the host clock polls `--speedup` times faster offline, capped at 250 Hz
  (`atal/runtime/rates.py`), so each poll covers about the same sim time as a live run.

## The victim sensor

`atal/simulation/victim_sensor.py` uses the target position supplied by the runner. Evaluation also records this position.
It detects the victim when it lies inside the square footprint under the drone
(`sensor.footprint_m` in the mission) within 5 m of search altitude by default. It also checks
the straight path between samples for crossings. What it
hands the drone is a `Detection` with the drone's own position, never the victim's
coordinates. It works the same with both simulators. A camera-based detector would replace
this class, and is not planned for the current phases.

## Troubleshooting a live run

- **The run refuses to fly because of the spawn.** The scene did not load, or its spawn
  points do not match the scenario. Check the `--scene` you passed.
- **`SimStalled`.** Check the log for a timed-out snapshot or a stopped simulation clock. Check that it is still running
  and has a window.
- **A drone hits a building.** Check the mission altitude against CityEnviron at that spot.
  The development mission uses 150 m. Check clearance again after scene changes.
- **The connection fails.** Run the bring-up checks listed under
  [Archived scripts](setup.md#archived-scripts), starting with
  `python -m legacy.diagnostics.smoke_projectairsim_connection`.
- **Stop a simulator session.** Close the window or stop the specific process you started.
