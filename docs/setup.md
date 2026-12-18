# Setup

Install in this order: the Python package, then Project AirSim if you want live flight, then
a language model if you want the Phase 2 planner with a real model. The README examples need
only the first step.

## 1. Install the package

You need Git and Python 3.12. The Project AirSim client does not install on Python 3.13.

```bash
git clone https://github.com/minhng342/492-Agentic-AI-Trust-Assurance-Layer.git
cd 492-Agentic-AI-Trust-Assurance-Layer
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

On Windows (PowerShell), clone the repository and enter it the same way, then:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

This installs the dependencies and the `atal` command. Check it with the offline Phase 1 run
in the [README](../README.md#fly-the-phase-1-baseline). The bundled missions, scenarios and
scenes ship inside the package, so `atal` works from any folder.

## 2. Live flight with Project AirSim

The live runs use Project AirSim v1.0.1. Its release notes pair it with the Python client
`projectairsim==1.0.2`, which the install above already provides.

1. Download both parts of **CityEnviron** from the [Project AirSim v1.0.1 release](https://github.com/iamaisim/ProjectAirSim/releases/tag/v1.0.1).
   On Windows, save `CityEnviron-Windows-1.0.1.zip.001` and `CityEnviron-Windows-1.0.1.zip.002`
   together. Use a split-archive tool such as 7-Zip to extract the first part. It reads the
   second part automatically. The [Phase 2 live runs](history/phase2.md) used this environment.
2. In PowerShell, open the extracted folder and launch the simulator. Wait for its window to appear.
   ```powershell
   .\CityEnviron.exe -windowed -ResX=1280 -ResY=720
   ```
3. Run a [live mission](commands.md#running-with-project-airsim). The runner loads its
   scene from `atal/configs/sim_config/`, so you do not need a separate Project AirSim checkout.

### Shared lab environment

On the team's Linux lab server, CityEnviron runs on the GPU attached to the VNC
display. The Python client runs in the same Ubuntu Apptainer image as the simulator.
Ollama runs separately on the other GPU. The services communicate locally.

| Symptom | First check |
|---|---|
| No simulator window | Check the VNC display and the CityEnviron process. |
| Window visible, client cannot connect | Check the simulator's topic and service ports (8989 and 8990) from the client environment. |
| Fixed planner works, local model fails | Check that Ollama is listening on port 11434 and has the requested model. |
| Both work separately, but a run is slow | Check GPU assignments and concurrent lab jobs before changing mission settings. |

Ask the team for access to the lab runbook. It covers account setup, image locations and launcher commands.
A personal installation does not need the lab wrapper. Test one [fixed mission](commands.md#running-with-project-airsim)
before adding a real model so connection failures are easier to isolate.

## 3. Language models (optional)

The scripted model (`--model scripted:stubborn`) needs nothing. For a real model, put the
settings in a `.env` file in the repository root. Git ignores it. Never commit a key.

A local model with Ollama:

```
LLM_MODEL=ollama:qwen3.5:9b
# or another machine, e.g. http://192.168.1.50:11434/v1
OLLAMA_BASE_URL=http://localhost:11434/v1
```

A cloud model:

```
LLM_MODEL=google:gemini-3.5-flash-lite
GEMINI_API_KEY=...
```

`LLM_MODEL` can list several models separated by commas. Before anything flies, the runner
pings them in order and uses the first that answers. The README lists the other settings
(`OPENAI_BASE_URL`, `LLM_RPM`, `LOGFIRE_TOKEN`).

How the planner uses the model: each decision starts with the drone's latest observation,
search history and mission limits. Earlier decisions are not kept as a conversation. The
drone's search history is rebuilt into every prompt instead, so the prompt does not grow
during a search. If a proposal breaks a mission rule, the planner sends the reason back and
asks again, so one decision can take more than one model request. If the model has no valid
choice within the retry limit, times out or fails, the planner takes the next sector in the
fixed order and records the decision as a fallback. See `atal/agents/llm_chooser.py`.

Requests are paced per model and retried on overload, rate limits, server errors and lost
connections (`atal/agents/llm/model_config.py`).

To check that a model answers before a run:

```bash
python -m legacy.llm_pilot.check_llm --model ollama:qwen3.5:9b
python -m legacy.llm_pilot.check_llm --list-models
```

## Troubleshooting

- **`atal: command not found`.** The virtual environment is not active, or the package was
  installed with `pip install -r requirements.txt` instead of `python -m pip install -e .`.
- **`projectairsim` fails to install.** Check `python --version`. It must be 3.12.
- **A live run refuses to fly.** The runner stops if the drone spawns more than 5 m from the
  scenario's start point. Check that the simulator loaded the scene the runner asked for.
- **A local model loses track of the mission.** Ollama's default context window is small.
  Raise it on the server, for example `OLLAMA_CONTEXT_LENGTH=32768` before `ollama serve`.

## Archived scripts

These older checks still work and help when the simulator connection breaks. They are not
part of the search and rescue runs. Run them as modules from the repository root with the
simulator running.

| Command | What it checks |
|---|---|
| `python -m legacy.diagnostics.smoke_projectairsim_connection` | Connect and disconnect |
| `python -m legacy.diagnostics.test_drone_creation` | Scene load, drone creation, one telemetry read |
| `python -m legacy.diagnostics.test_navigation` | Takeoff, rotate, move along tracks, return, land |
| `python -m legacy.diagnostics.test_adapter_live [--fly]` | Telemetry snapshots at 2 Hz, optionally during a flight |
| `python -m legacy.diagnostics.test_executor_live` | Executor: takeoff, rotate 90°, climb 2 m, safe shutdown |
| `python -m legacy.diagnostics.test_multi_drone_live` | Three scripted drones through their own feeds and ports, at least 2 m apart |
| `python -m legacy.diagnostics.telemetry_explorer` | Dumps every non-camera topic to `telemetry_dump.json` |
| `python -m legacy.diagnostics.diag_path_follow [--speed 3]` | 50 m rectangle with the path follower: speed, cross-track error, stopping distance |
| `python -m legacy.diagnostics.diag_heading_settle` | Whether the drone settles after a move at each heading |
| `python -m legacy.llm_pilot.llm_pilot_live [--model SPEC]` | The earlier LLM pilot flying one drone |

Every script that arms a drone ends with `atal.flight.shutdown.safe_shutdown()`: hover, land,
and disarm only once the drone is confirmed on the ground. If landing cannot be confirmed, it
leaves the drone armed and hovering and reports it as unresolved, because disarming in the air
would drop it.
