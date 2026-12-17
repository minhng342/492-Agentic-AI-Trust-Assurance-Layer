# Agentic AI Trust Assurance Layer (ATAL)

A trust layer for AI-controlled drones: it checks every action an agent proposes and every claim a teammate sends before either can change what a drone does.

![GitHub Created At](https://img.shields.io/github/created-at/minhng342/492-Agentic-AI-Trust-Assurance-Layer)

![GitHub last commit](https://img.shields.io/github/last-commit/minhng342/492-Agentic-AI-Trust-Assurance-Layer)


## Overview
Drone agents searching for a missing person in Project AirSim, with a trust layer between what an agent proposes and what the drone does. Each drone's agent (a fixed search order or a language model) sees only its own observations and its teammates' radio messages. Deterministic checks refuse unsafe actions and decide which peer claims may change a drone's beliefs. The research question is how fast a team finds the victim, and what a dishonest teammate does to that.

Phases 0 to 2 are built: one drone without an LLM, and one LLM drone. Phase 3 (three cooperating honest drones) runs end to end but is still being validated, so its numbers are preliminary. Phases 4 (an insider attack) and 5 (defenses) are not started.

This is the GMU CYSE 492/493 senior design project of Team 16, sponsored by Dr. Alexandre Barreto.

**Key features**
- An LLM agent (any model through Pydantic AI: local Ollama models or Gemini) that plans a search one sector at a time
- An action port that checks every proposed action (right drone, known and fresh observation, no replay) before it can reach the flight code
- An invariant guard behind the port that refuses unsafe or invalid actions and falls back to a safe default. It is on by default for the LLM planner and the team, and off (`--gate none`) for the fixed one-drone baseline
- Typed drone-to-drone messages (sector claims, cleared sectors, finds) with rules for which ones a drone may accept
- Agents see only their own observations and their teammates' messages, never the simulator's ground truth
- An offline simulator, so every experiment and test runs without Project AirSim or a GPU
- A run log for every run, with metrics, plots and paired comparisons between conditions

**Project status**
| Phase | Description | Status |
|---|---|---|
| 0 | Simulator foundation: telemetry, flight executor, Remote ID channel | Done |
| 1 | One drone, no LLM: Voronoi search over the grid | Done |
| 2 | One drone controlled by an LLM, behind the invariant guard | Done |
| 3 | Three cooperating drones sharing the search | In progress |
| 4 | An insider attack: one teammate sends false information | Not started |
| 5 | Trust layer defenses against the insider | Not started |

## Table of Contents
- [Getting Started](#getting-started)
- [Usage](#usage)
- [Architecture](#architecture)
- [Configuration](#configuration)
- [Testing](#testing)
- [Contributing](#contributing)
- [License](#license)
- [Contact and Citation](#contact-and-citation)

## Getting Started
### Prerequisites
- Python 3.12 (the Project AirSim client does not install on 3.13)
- Git
- For live runs only:
  - Project AirSim v1.0.1 with the Blocks or CityEnviron environment
  - A GPU that can run Unreal Engine
  - [Ollama](https://ollama.com) for a local model, or a Gemini API key

Offline runs and the test suite need none of the live-run items.

### Installation
```bash
git clone https://github.com/minhng342/492-Agentic-AI-Trust-Assurance-Layer.git
cd 492-Agentic-AI-Trust-Assurance-Layer
python3.12 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
pip install -e .
```

`pip install -e .` installs the `atal` command and all dependencies. `pip install -r requirements.txt` also works if you only want to run the scripts from the checkout.

### Running
Start with an offline run. It uses the built-in simulator, so nothing else needs to be running:

```bash
atal mission --offline --runs 1 \
    --mission bundled:missions/sar/mission_dev.yaml \
    --scenario bundled:missions/sar/scenario_dev.yaml
```

The drone searches the grid until it finds the victim, returns home and lands. Results are written to `./runs/`.

For a live run, start Project AirSim first, then run the same command without `--offline`. [docs/setup.md](docs/setup.md) covers installing the simulator and the model server.

## Usage
**One drone with a fixed search order (Phase 1)**

```bash
python run_sar_mission.py --offline --runs 20
```

**One drone controlled by an LLM (Phase 2)**

```bash
# a scripted model, no model server needed
python run_sar_mission.py --offline --planner llm --model scripted

# a real model through Ollama
python run_sar_mission.py --planner llm --model ollama:qwen3.5:9b --thinking off --runs 1
```

**Three cooperating drones (Phase 3, in progress)**

```bash
python run_sar_swarm.py --offline --runs 1
```

**Look at the results**

```bash
python -m atal.evaluation.plot_tracks runs/sar/<batch>/run_00.jsonl    # top-down SVG of a run
python -m atal.evaluation.summarize_run runs/sar/<batch>/run_00.jsonl  # what each drone saw and did
python -m atal.evaluation.compare <reference batch> <batch>            # compare two conditions
```

Each run writes a `.jsonl` log, each drone's memory, a summary and an `.svg` plot. [docs/commands.md](docs/commands.md) lists every command and option.


## Architecture
Each drone has an agent that never controls the drone directly. It reads observations from a feed and sends proposals to an action port. The port asks the trust layer, and only an approved action reaches the flight executor. Messages from teammates arrive on a radio bus and pass the peer-claim rules before they can change what the drone believes.

```mermaid
flowchart LR
    subgraph Drone["One drone"]
        Feed[Observation feed] --> Agent[Agent<br/>fixed or LLM chooser]
        Agent -->|proposed action| Port[Action port]
        Port -->|check| Guard{{Invariant guard}}
        Port -->|approved| Exec[Flight executor]
        Exec -->|feedback| Agent
        RX[Peer receiver] --> Rules{{Peer-claim rules}}
        Rules --> Belief[(Local belief)]
        Belief --> Agent
    end
    Sim[Simulator<br/>Project AirSim or offline] --> Feed
    Exec --> Sim
    Exec <-->|climbs and descents| Air[Airspace manager]
    Bus((Radio bus)) --> RX
    Agent -->|own facts| Bus
    Exec -.->|run log| Eval[Evaluation]
```

The two shapes marked with double borders are the trust layer. Everything to their left is treated as untrusted.

| Component | Responsibility | Code |
|---|---|---|
| Observation feed | The only way an agent learns about the world; strips anything the agent should not see | `atal/channels/observation_feed.py` |
| Agent | Chooses the next sector to search, by a fixed order or an LLM | `atal/agents/` |
| Action port | The only way an action leaves an agent; checks ownership, freshness and replays | `atal/channels/action_port.py` |
| Invariant guard | Refuses invalid or unsafe actions; the agent gets a fixed reason code and a safe fallback | `atal/trust_layer/invariant_guard.py` |
| Peer-claim rules | Decide which teammate messages may change a drone's belief | `atal/trust_layer/peer_rules.py` |
| Flight executor | Flies an approved action and lands safely; plays the role of a reliable flight controller | `atal/flight/` |
| Airspace manager | Trusted service that keeps climbs, descents and landings apart | `atal/airspace/` |
| Radio bus | Carries Remote ID reports and typed peer messages within radio range | `atal/channels/radio.py`, `peer_link.py` |
| Simulator | Project AirSim adapter, or the offline kinematic simulator | `atal/simulation/` |
| Evaluation | Metrics, plots and comparisons from the run logs | `atal/evaluation/` |

### Project Structure
```
atal/
  runtime/       builds and runs a mission (start here: run_team.py)
  agents/        the search loop and its fixed and LLM choosers
  trust_layer/   invariant guard and peer-claim rules
  channels/      observation feed, action port, radio bus
  flight/        executor, path follower, recovery, landing
  airspace/      trusted manager for vertical moves and landings
  search/        Voronoi allocation and sweep lanes
  simulation/    Project AirSim adapter and offline simulator
  attacks/       hooks for tampering with messages (Phase 4)
  evaluation/    metrics, plots, comparisons
  core/          shared data types
  configs/       bundled missions, scenarios and simulator scenes
tests/           offline test suite, one folder per package folder
docs/            architecture, walkthrough, commands, setup, phase notes
legacy/          earlier corridor scenario and LLM pilot, kept for reference
tools/           reference checks and live-run reports
```

`tests/architecture/test_boundaries.py` enforces which folders may import which. For example, trust layer code can never import the simulator, so it cannot see ground truth.

### Design Decisions
- **The agent proposes, the trust layer decides.** No agent can reach the flight executor except through the action port. The port's own checks always run. The invariant guard behind it is what refuses unsafe actions, and a baseline run can turn it off with `--gate none`.
- **Deterministic checks, not another LLM.** The guard and the peer rules are plain code with fixed reason codes, so every refusal can be explained and tested.
- **Agents never see ground truth.** The victim's position, true peer positions and attack labels stay on the simulator side. An agent only knows what it observed or was told.
- **Beliefs keep their source.** Every belief records whether the drone saw it itself or a teammate reported it.
- **Project AirSim instead of BlueSky.** Approved by our sponsor for realistic multi-drone flight in a city environment.
- **Pydantic AI for the agent.** The model's answer must validate as a typed action (`SweepSector` or `ReturnHome`) or it is refused, and one setting (`LLM_MODEL`) switches between local Ollama models and Gemini.
- **Offline first.** Every experiment also runs on the offline simulator, so results can be repeated without the lab GPU server.

More detail: [docs/architecture.md](docs/architecture.md) (folders, dependency rules, who may see what) and [docs/walkthrough.md](docs/walkthrough.md) (one run followed through the code).

## Configuration
Settings are read from environment variables or a `.env` file in the project folder. Never commit `.env`.

| Variable | Default | Description |
|---|---|---|
| `LLM_MODEL` | `google:gemini-3.5-flash-lite` | Model(s) to use, in order of preference, e.g. `ollama:qwen3.5:9b,google:gemini-3.5-flash-lite`. The first that answers is used |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Address of the Ollama server |
| `GEMINI_API_KEY` | none | Needed only for `google:*` models |
| `OPENAI_BASE_URL` | none | Address of any OpenAI-compatible server (vLLM, LM Studio, llama.cpp) |
| `LLM_RPM` | free-tier limit for Gemini, none for local | Requests per minute sent to the model |
| `LOGFIRE_TOKEN` | none | Turns on Logfire tracing of every model and tool call |

Missions and scenarios are YAML files. The bundled ones are in `atal/configs/missions/sar/` and are named on the command line as `bundled:missions/sar/<file>`. Any other path is read as your own file.

## Testing
```bash
python -m pytest
```

The suite runs fully offline: it needs no simulator, no GPU and no model server, and it blocks real model calls. It covers the current code (`tests/`) and the archived code (`legacy/tests/`). Add `-n 2` with `pytest-xdist` installed to run it in parallel.

## Contributing
`main` is protected. Work on your own branch, keep it in sync with `main`, and open a pull request for review.

## License
License to be decided by the team and sponsor. Until a `LICENSE` file is added, all rights are reserved.

## Contact and Citation
GMU CYSE 492/493 Team 16, George Mason University, Fall 2026

| Name | Role |
|---|---|
| Matthew Sullivan | AI agent |
| Tony (Minh) Nguyen | Trust and security |
| Sam Juarez | Simulation |
| Brianna Edwards | Swarm communications |
| Jay Sookmeewiriya | Experiments and evaluation |

Sponsor: Dr. Alexandre Barreto. Mentor: Shafaque Qureshi.

To cite this project:

```bibtex
@misc{atal2026,
  title  = {Agentic AI Trust Assurance Layer for UAS Agents},
  author = {Sullivan, Matthew and Nguyen, Minh and Juarez, Sam and Edwards, Brianna and Sookmeewiriya, Jay},
  year   = {2026},
  note   = {George Mason University, CYSE 492/493 Senior Design, Team 16},
  url    = {https://github.com/minhng342/492-Agentic-AI-Trust-Assurance-Layer}
}
```
