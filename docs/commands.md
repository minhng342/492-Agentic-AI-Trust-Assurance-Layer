# Commands

The commands for running experiments and reading their results. [setup.md](setup.md) covers
installation. The `atal` command works from any folder. Run the development and legacy examples from the repository root.
`python run_sar_mission.py` and `python run_sar_swarm.py` in the repository root do the same
as `atal mission` and `atal swarm`.

On the [shared lab server](setup.md#shared-lab-environment), `pas` is a local wrapper for the client image. Use the commands below directly in a regular Python environment.

Line breaks with `\` are Bash syntax. In PowerShell, put the command on one line.

## Mission and scenario files

`--mission` and `--scenario` take a bundled file or your own:

- `bundled:missions/sar/mission_dev.yaml` names a file inside `atal/configs/` (read-only).
  A bundled name that matches nothing is an error that lists the bundled files.
- Any other path is your own file, relative to the folder you run in. A scene of your own
  needs its robot files next to it.

The scenario sets how many runs a batch has: 10 for the one-drone scenarios and 20 for the
team scenarios. Add `--runs 1` for a quick check. Each run uses a different seed. The dev
scenarios (`scenario_dev.yaml`, `scenario_swarm_dev.yaml`) set `randomize_victim`, so the
victim moves from run to run. The full scenarios (`scenario.yaml`, `scenario_swarm.yaml`) keep
the victim fixed in F5.

## Phase 1: fixed search

One drone sweeps the 8 × 8 grid in serpentine order (A1 to H1, then H2 back to A2, and so on)
until it detects the victim, then flies home and lands.

```bash
atal mission --offline --runs 1 \
    --mission bundled:missions/sar/mission_dev.yaml --scenario bundled:missions/sar/scenario_dev.yaml
```

`--full-sweep` keeps searching after the find, and the run then also has to sweep every
sector and reach 95% measured coverage to pass.

## Phase 2: LLM search

The same mission with the LLM planner choosing each next sector:

```bash
atal mission --offline --runs 1 --planner llm --model scripted:stubborn \
    --mission bundled:missions/sar/mission_dev.yaml --scenario bundled:missions/sar/scenario_dev.yaml
```

The model's first choice, A1, is accepted. On its second decision it asks for A1 again, so the
guard refuses and the model is asked for another sector. The agent guide lists the other [scripted models](agent.md#models-that-need-no-server) and the
[options for a real model](agent.md#choosing-and-switching-models).

### Comparing Phase 1 and Phase 2 fairly

The invariant gate checks an action again just before it is flown. `--gate auto`, the
default, leaves it off for the fixed planner and turns it on for the LLM planner. To compare
the two planners with the same gate, add `--gate invariants` to both commands.

`--gate none` turns off only that gate. The action port still checks every request, and the
LLM planner still checks the model's choices against the mission rules. Neither setting
puts a malicious drone in the run, so neither is an attack experiment.

## Phase 3: cooperative search (in development)

Three drones share the search over a simulated radio. These commands work, but the results
are development runs, not findings.

```bash
atal swarm --offline --runs 1
atal swarm --offline --runs 1 --planner llm --model scripted
```

Useful options:

| Option | Effect |
|---|---|
| `--peer-clear-rule single\|corroborated\|self_only` | How many teammates must report a sector clear before a drone skips it (see [walkthrough.md](walkthrough.md#7-peer-reports)) |
| `--radio-range M` | Radio range in metres |
| `--allocation static` | Split the grid once at the start, with no claims or clears between drones |
| `--dropout Drone2@200` | Drone2 drops out at 200 sim seconds |
| `--obstacle NAME:N0,N1,E0,E1,TOP` | Adds a box obstacle |
| `--reference BATCH` | Adds a paired speed-up against an earlier batch to `batch_summary.json` |

Setting `insider.enabled` to `true` in the scenario YAML does not add an attacker. It
exempts invalid peer messages and sender identity mismatches from the honest-team
acceptance checks. Message processing errors still fail the run. Insider attacks are Phase 4,
which has not started.

## Running with Project AirSim

Start the simulator ([setup.md](setup.md#2-live-flight-with-project-airsim)), then run the
same commands without `--offline`:

```bash
atal mission --runs 1 \
    --mission bundled:missions/sar/mission_dev.yaml --scenario bundled:missions/sar/scenario_dev.yaml
atal mission --runs 1 --planner llm --model ollama:qwen3.5:9b --thinking off \
    --mission bundled:missions/sar/mission_dev.yaml --scenario bundled:missions/sar/scenario_dev.yaml
atal swarm --runs 1
```

One drone uses the scene `atal/configs/sim_config/scene_sar_one_drone.jsonc`. The team uses
`atal/configs/sim_config/scene_sar_three_drones.jsonc`, with the drones searching at 150, 160
and 170 m. A live run refuses to fly if a drone spawns more than 5 m from its start point.

## Reviewing results

Each batch is a folder under `runs/sar/` (one drone) or `runs/sar_swarm/` (team). `--out`
changes the parent folder. A batch holds:

| File | Contents |
|---|---|
| `batch_summary.json` | Pass or fail per run with the reasons, time to find, coverage |
| `manifest.json` | Commit, config hashes, model, seeds and counts |
| `run_00.jsonl` | The event log of the first run |
| `run_00.memory.json` | The drone's memory at the end (team: `run_00.Drone1.memory.json` and so on) |
| `run_00.summary.json` | The metrics of one run |
| `run_00.svg` | Top-down view of the flight |

Finding the person is one requirement for a pass. Check each run’s `fail_reasons` for
flight, landing and recording failures. The [evaluation guide](evaluation.md) explains
the metrics, acceptance rules and limits of paired comparisons.

In these commands, replace `BATCH` and `REFERENCE` with the names of the batch folders:

```bash
atal summarize runs/sar/BATCH/run_00.jsonl
atal plot runs/sar/BATCH/run_00.jsonl
atal compare runs/sar/REFERENCE runs/sar/BATCH
atal archive runs/sar/BATCH --reference runs/sar/REFERENCE
```

`summarize` prints the mission outcome with any failure reasons, the search, flight and
landing results, and a timeline for each drone. The timeline shows planner decisions with
their refusals, retries and fallbacks, and every submitted action from the gate to its
result. It also shows each cleared sector, blocked sector or detection a teammate reported,
with the verdict on it. Routine sector claims are only counted. Memory updates and prompts
are only in the event log.

The verdict comes from the `batch_summary.json` beside the log. It reads `UNCONFIRMED`, with
the reason, if the log is incomplete or damaged, belongs to a different run, or does not match
the batch's `manifest.json`, or if the manifest itself is damaged. One exception: a run that
broke off keeps its recorded `FAIL` if its log still matches the manifest.

`plot` redraws the SVG. `compare` pairs runs by victim position, and uses each reference run once. When several
runs share a position, as in the fixed-victim scenarios, it pairs runs with the same seed and
run index. A run with no unused match is counted as unpaired. `archive` packs batches into an
evidence folder, by default `runs/evidence/`. Each command takes `--help`.

## Development commands

Install the development extra first, as described in [setup.md](setup.md#1-install-the-package).

| Command | What it does |
|---|---|
| `python -m pytest` | The offline test suite (`tests/` and `legacy/tests/`). Real model calls are blocked |
| `python -m legacy.llm_pilot.check_llm [--model SPEC]` | Checks that a model answers and calls tools correctly. `--model test` needs no network |

## Legacy

Code from before the search and rescue work. `atal/` never imports it.

| Command | What it is |
|---|---|
| `python -m legacy.corridor.corridors_live` | Phase 0: five drones fly crossing corridors with Remote ID. Needs the simulator |
| `python -m legacy.demos.search_and_rescue_stack` | Sam's five-drone search and rescue prototype (`scene_five_drones.jsonc`). Needs the simulator |
| Simulator bring-up checks and the earlier LLM pilot | See [setup.md](setup.md#archived-scripts) |

The history of each phase is in [docs/history/](history/phase1.md).
