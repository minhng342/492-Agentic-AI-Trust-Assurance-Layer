# Agentic AI Trust Assurance Layer (ATAL)

![GitHub Created At](https://img.shields.io/github/created-at/minhng342/492-Agentic-AI-Trust-Assurance-Layer)
![GitHub last commit](https://img.shields.io/github/last-commit/minhng342/492-Agentic-AI-Trust-Assurance-Layer)

A simulation testbed for studying trust in autonomous search and rescue.

## Overview

ATAL is a George Mason University senior design project studying how a malicious drone can disrupt an autonomous search and rescue mission and whether a trust layer can reduce the harm.

A drone could report that it searched an area it never visited. If the team believes it, the missing person may go undiscovered. ATAL investigates two questions. What evidence supports the report? What could go wrong if a drone acts on it?

The completed single-drone baseline runs in Project AirSim or an offline simulator. A language model can propose where to search next. Code checks its choice against mission rules before flight. Testing deliberate deception and evaluating defenses are future work.

Read the [research plan](docs/methodology.md), explore [how the trust layer works](docs/trust-layer.md)
or learn [how to evaluate a run](docs/evaluation.md).

## Project status

| Phase | Description | Status |
|---|---|---|
| 0 | Simulator integration, telemetry and flight control | Complete |
| 1 | Single-drone search with a fixed sector order | Complete |
| 2 | Single-drone search with a large language model (LLM) and an invariant guard | Complete |
| 3 | Cooperative search | In development |
| 4 | Insider attack scenarios | Not started |
| 5 | Evaluation of trust layer defenses | Not started |

## Table of contents

[Getting started](#getting-started) · [Usage](#usage) · [Architecture](#architecture) · [Configuration](#configuration) · [Testing](#testing) · [Contributing](#contributing) · [License](#license) · [Team and citation](#team-and-citation)

## Getting started

Install Git and Python 3.12. The examples use the built-in simulator. You can run them without starting Project AirSim or setting up a GPU, model server or API key.

```bash
git clone https://github.com/minhng342/492-Agentic-AI-Trust-Assurance-Layer.git
cd 492-Agentic-AI-Trust-Assurance-Layer
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

On Windows, use `py -3.12 -m venv .venv` and activate with `.\.venv\Scripts\Activate.ps1` in PowerShell.

## Usage

### Fly the Phase 1 baseline

One drone searches an 8 × 8 grid in a fixed order. When it finds the missing person, it returns to its launch point and lands.

```bash
atal mission --offline --runs 1 --mission bundled:missions/sar/mission_dev.yaml --scenario bundled:missions/sar/scenario_dev.yaml
```

Look for `RESULT: PASS` and the batch directory under `runs/sar/`. A run can fail even after a detection, for example if the drone fails to land or the event log is incomplete. See the [acceptance checks](atal/runtime/acceptance.py).

Open `run_00.svg` to see the flight path. Read `batch_summary.json` for the time to detection, search coverage and any failure reasons. The event log in `run_00.jsonl` shows what the agent proposed and how the system responded.

### Watch the Phase 2 guard reject a repeated sector

The scripted model deliberately asks to search the last sector again. This exercises the LLM planner and its retry logic offline. It does not measure a real model’s performance.

```bash
atal mission --offline --runs 1 --planner llm --model scripted:stubborn --mission bundled:missions/sar/mission_dev.yaml --scenario bundled:missions/sar/scenario_dev.yaml
```

In the new batch’s `run_00.jsonl`, find the second `llm_decision` event. Look for `already_swept` in `guard_rejections` and compare it with the accepted `choice`. `atal summarize` prints the same decision in readable form. The [command reference](docs/commands.md) covers summaries, plots and comparisons.

## Architecture

The simulator knows where the missing person is. The planner sees the drone’s observations, search history and mission limits. It can propose a sector sweep or a return home. The planner submits search actions through the action port. The runtime handles takeoff and shutdown.

```mermaid
flowchart TD
    Sim[Offline simulator or Project AirSim] -->|Sensor readings| Feed[Observation feed]
    Feed --> Planner[Fixed or LLM planner]
    Planner -->|Proposed action| Port[Action port]
    Port -->|Valid request| Gate{Invariant gate enabled?}
    Gate -->|Yes| Guard[Check mission rules]
    Gate -->|No| Flight[Flight executor]
    Guard -->|Approved| Flight
    Flight -->|Flight commands| Sim
```

### What happens on a retry?

The Phase 2 planner checks each model response before submitting an action. Here is the second decision from the scripted example.

```mermaid
sequenceDiagram
    participant M as Scripted model
    participant P as Planner
    participant G as Invariant guard
    participant A as Action port
    M->>P: Sweep A1
    P->>G: Check A1
    G-->>P: Already searched
    P-->>M: Choose an unsearched sector
    M->>P: Sweep A2
    P->>G: Check A2
    G-->>P: Allowed
    P->>A: Submit sweep of A2
```

### Components and project structure

| Component | Responsibility | Source |
|---|---|---|
| Mission runner | Loads the mission and connects the simulator, planner and recorder | [run_single.py](atal/runtime/run_single.py) |
| Simulator | Models flight and sensor readings | [simulation](atal/simulation/) |
| Observation feed | Limits what the planner can see | [observation_feed.py](atal/channels/observation_feed.py) |
| Planner | Selects the next search action | [agents](atal/agents/) |
| Action port | Checks drone identity, observation freshness and duplicate requests | [action_port.py](atal/channels/action_port.py) |
| Invariant guard | Rejects repeat searches and sweeps that leave too little time to return | [invariant_guard.py](atal/trust_layer/invariant_guard.py) |
| Flight executor | Flies the route and handles landing | [flight](atal/flight/) |
| Evaluation | Turns event logs into metrics and flight paths | [evaluation](atal/evaluation/) |

[Trace one mission](docs/walkthrough.md) or explore the [architecture](docs/architecture.md),
[agent](docs/agent.md) and [simulator](docs/simulator.md) guides.
The [documentation index](docs/README.md) lists all guides.

### Design decisions

- **Keep the flight code constant.** Both planners use the same search loop and executor so a change in sector order can be studied independently of flight control.
- **Make refusals reproducible.** Pydantic AI validates the model’s output type. Fixed rules check the proposal and give a reason for rejection. If retries fail, the planner falls back to the fixed search order.
- **Separate planner validation from flight authorization.** The action port always checks the request. Its invariant gate defaults to off for the fixed planner and on for the LLM planner. Add `--gate invariants` to both commands to compare them with the same gate enabled.

## Configuration

The [mission](atal/configs/missions/sar/mission_dev.yaml) defines the grid, sensor and flight limits. The [scenario](atal/configs/missions/sar/scenario_dev.yaml) supplies the hidden target location to the simulator.

For a real model, follow the [setup guide](docs/setup.md), set the provider variables in an untracked `.env` file, then remove `--model scripted:stubborn` from the Phase 2 command. The `--offline` flag selects the simulator. A cloud model still needs network access. See [model options](docs/agent.md#choosing-and-switching-models) for details.

| Variable | Default | Description |
|---|---|---|
| `LLM_MODEL` | `google:gemini-3.5-flash-lite` | Model(s) to use, in order of preference, e.g. `ollama:qwen3.5:9b,google:gemini-3.5-flash-lite`. The first that answers is used |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Address of the Ollama server |
| `GEMINI_API_KEY` | none | Gemini credential. `GOOGLE_API_KEY` also works |
| `OPENAI_BASE_URL` | none | Address of any OpenAI-compatible server (vLLM, LM Studio, llama.cpp) |
| `LLM_RPM` | Model-specific for Gemini, unlimited locally | Requests per minute sent to the model |
| `LOGFIRE_TOKEN` | none | Enables Logfire tracing for runs, decisions and model requests |

## Testing

Install the test dependency and run the suite from the repository root.

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

The suite covers [current tests](tests/) and [legacy tests](legacy/tests/) offline and blocks real model calls.

## Contributing

Create your own branch and keep it synced with `main`. Push your branch, open a pull request against `main` and request a review from Dr. Alexandre Barreto. Direct pushes to `main` are disabled. See [CONTRIBUTING.md](CONTRIBUTING.md) for the checklist.

## License

The team and sponsor have yet to select a license. All rights reserved.

## Team and citation

George Mason University · CYSE 492/493 Senior Design · Team 16 · Fall 2026

| Team member | Project role |
|---|---|
| Matthew Sullivan | AI Agent Engineer |
| Minh (Tony) Nguyen | Trust Security Research Engineer |
| Sam Juarez | Simulation Lead |
| Brianna Edwards | Technical Writer and Communications Lead |
| Harit (Jay) Sookmeewiriya | Experiments and Evaluations Lead |

Dr. Alexandre Barreto sponsors the project. Shafaque Qureshi mentors the team.

<details>
<summary>Cite this project (BibTeX)</summary>

```bibtex
@misc{atal2026,
  title  = {Agentic AI Trust Assurance Layer for UAS Agents},
  author = {Sullivan, Matthew and Nguyen, Minh (Tony) and Juarez, Sam and Edwards, Brianna and Sookmeewiriya, Harit (Jay)},
  year   = {2026},
  note   = {George Mason University, CYSE 492/493 Senior Design, Team 16},
  url    = {https://github.com/minhng342/492-Agentic-AI-Trust-Assurance-Layer}
}
```

</details>
