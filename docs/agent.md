# The drone agent and its models

This guide covers the part of a drone that decides where to search next: the search loop,
the two choosers (fixed and LLM), the invariant guard, and how the language model is chosen,
paced and checked. [setup.md](setup.md#3-language-models-optional) covers installing a model.
[walkthrough.md](walkthrough.md) follows one real decision through the code.

Phases 1 and 2 are complete. Team behaviour (Phase 3) is in development, so the team parts
below describe how the code works today, not measured results.

See [how ATAL evaluates reports](trust-layer.md) for the distinction between a valid
action and reliable information.

## How the agent chooses an action

Each drone runs a search loop. At each decision, the loop asks a chooser which sector
to sweep next or whether to return home. Both choosers share the same flight code.

| Part | File | Job |
|---|---|---|
| Search loop | `atal/agents/search_loop.py` | Observe, ask the chooser, submit the action, update memory, repeat |
| Fixed chooser | `atal/agents/fixed_chooser.py` | Phase 1. The next sector in the fixed serpentine order |
| LLM chooser | `atal/agents/llm_chooser.py` | Phase 2. A language model picks the next sector |
| Invariant guard | `atal/trust_layer/invariant_guard.py` | Checks mission rules when the planner or execution gate invokes it |
| Model setup | `atal/agents/llm/model_config.py` | Reads `LLM_MODEL`, wraps the model with pacing and retries, pings it before a run |
| Request pacing | `atal/agents/llm/rate_limit.py` | Spaces requests evenly for APIs with a per-minute quota |
| Scripted models | `atal/agents/llm/scripted_model.py` | Offline stand-ins for a real model, used in tests and demos |
| Team role | `atal/agents/team_coordinator.py` | Phase 3 (in development). Which sectors are this drone's, and what it tells teammates |
| Runtime wiring | `atal/runtime/llm_setup.py` | Picks and pings the model before anything connects to the simulator |

For a comparison, use the same mission, scenario, run index and simulator settings.
Set `--gate invariants` on both runs. The default execution gate differs between planners.
Record model delays, retries and fallbacks when interpreting time to detection.

A flight can satisfy every action rule and still miss a sector because a drone trusted
a false report. Testing whether the trust layer can prevent that outcome is a future
experiment. The scripted example below demonstrates rejection of a repeated sector.

## The decision cycle

```mermaid
sequenceDiagram
    participant L as Search loop
    participant C as LLM chooser
    participant M as Model
    participant G as Invariant guard
    participant P as Action port
    L->>C: choose(remaining sectors)
    C->>C: build the situation from the observation and memory
    C->>M: system prompt + situation + memory map
    M-->>C: SweepSector or ReturnHome
    C->>G: check the choice
    loop While refused and retries remain
        G-->>C: Rejection code and explanation
        C->>M: Request a revised choice
        M-->>C: Revised action
        C->>G: Check again
    end
    C-->>L: Valid choice or fallback
    L->>L: Obtain a fresh observation before submission
    L->>P: Submit action and observation ID
    P->>P: Validate request and apply gate if enabled

    P-->>L: ActionFeedback
    L->>L: update memory, then choose again
```

When the chooser consults the model, it starts a fresh Pydantic AI run. The model has no flight controls.

1. **Observe.** The loop takes the drone's latest observation from its observation feed.
2. **Check that anything fits.** If no unsearched sector can be swept and still leave time
   to fly home, the chooser returns home without asking the model. This is logged as a
   skipped decision.
3. **Build the prompt** from the observation, the drone's memory and the mission (see below).
4. **Ask the model** for a typed answer, either `SweepSector(sector_id, reason)` or
   `ReturnHome(reason)` (both in `atal/core/action.py`).
5. **Check the answer with the guard.** A refused answer goes back to the model with the
   rule's code and message, and the model tries again. The default is 2 retries.
6. **Fall back if needed.** The model call has a 60-second timeout by default.
   On timeout, a handled model error or exhausted retries, the chooser uses a fixed-order
   fallback. It looks for the first allowed sector and defaults to the first remaining
   sector if it cannot verify one.
7. **Submit.** The loop obtains a fresh observation. The port checks the request,
   including drone identity, observation freshness and replay. An enabled gate checks
   mission rules before the executor receives the action.

## What the model sees, and what it never sees

Each prompt describes the current observation, mission and memory. Its length varies with
the available sectors and team state. Earlier conversations are discarded between decisions.

The **system prompt** (`system_prompt()` in `atal/agents/llm_chooser.py`) explains the grid,
how sector ids work (letter = column west to east, number = row south to north, A1 in the
south-west corner), the two actions, and a few search habits: never pick a swept sector,
prefer nearby sectors, avoid leaving single gaps, and use the prior if there is one. Team
drones get an extra paragraph saying that teammates' reports are claims, not their own
observations.

The **situation** is a small JSON object:

| Field | What it holds |
|---|---|
| `you` | Own position (north, east, altitude) and the sector below |
| `time` | Mission time used, left, and the limit |
| `memory` | How many sectors are swept, unsearched, and in total |
| `last_sector` | The sector chosen last time |
| `nearest_unsearched` | Up to 8 nearest open sectors, with distance and estimated time |
| `blocked_sectors` | Sectors this drone could not get through earlier (obstacles) |
| `prior_likely_unsearched` | Up to 8 most likely open sectors, if the mission has a prior |
| `team` | Teammates, what each is sweeping, and this drone's assigned sectors (team runs only) |

After the JSON comes a **memory map** of the grid, north at the top: `.` unsearched, `#`
swept, `~` partial or in progress, `p` cleared by a teammate.

The model does not receive the scenario’s hidden target coordinates. The drone’s own
sensor generates local detections. In a team run, a peer report accepted by the
peer-claim rules can also end the search. The [dependency rules](architecture.md#dependency-rules)
keep the simulator and scenario modules outside the agent’s imports.

## The invariant guard

The guard (`SarGuard` in `atal/trust_layer/invariant_guard.py`) is a list of mission rules.
It uses only the drone's own observation, its own memory and the mission file. It is a
validity check, not a trust check: it does not decide whether a teammate's report is true.

| Code | The proposal is refused when |
|---|---|
| `unknown_sector` | The sector id is not in the mission grid |
| `not_assigned` | The sector is outside this drone's assigned sectors |
| `already_swept` | The drone's memory already marks the sector done |
| `search_over` | The victim has been detected and the mission stops on detection |
| `not_enough_time` | Flying there, sweeping it and flying home would run past the mission time limit |
| `premature_return` | The model asks to go home while sectors are still open and at least one still fits in the time left |
| `blocked_by_obstacle` | The drone was blocked flying to that sector earlier |
| `wrong_altitude` | An altitude other than the mission altitude (or the climb set for an obstacle recovery) |
| `not_allowed` | An unsupported action or a move outside the permitted staging point |

The time check is an estimate: the straight transit, plus the sector's sweep lanes, plus the
straight flight home, divided by the flight speed, times a factor of 2, plus a 30 s reserve.
The factor covers acceleration and turns. Live sweeps in CityEnviron took about twice the
straight-line time.

The LLM chooser uses `SarGuard` to validate responses and give the model a reason to retry.
The fixed chooser also consults the guard when one is configured. At execution time,
`SarInvariantGate` can check the submitted action again. It skips the premature-return
rule but still checks any explicit return altitude.

`--gate auto` (the default for one drone) turns the second check on for the LLM planner and
off for the fixed planner. Use `--gate invariants` on both to compare them with the same
gate. `--gate none` turns off only the second check. The port's own checks and the
LLM chooser's validator still run.

## Choosing and switching models

The model is one setting. Put it in `.env` in the repository root, or pass `--model` on the
command line (the command line wins).

```
LLM_MODEL=ollama:qwen3.5:9b
```

| Value | Backend | Also needs |
|---|---|---|
| `ollama:<model>` | A local Ollama server | `OLLAMA_BASE_URL` if it is not `http://localhost:11434/v1` |
| `google:<model>` | Gemini | `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) |
| `openai-chat:<model>` | Any OpenAI-compatible server (vLLM, LM Studio, llama.cpp) | `OPENAI_BASE_URL` |
| `a,b,c` | A preference list | The first one that answers is used |

Real providers need the appropriate dependency, credentials and support for structured
responses. The default is `google:gemini-3.5-flash-lite`.

Try the scripted model first.

```bash
atal mission --offline --runs 1 --planner llm --model scripted:stubborn --mission bundled:missions/sar/mission_dev.yaml --scenario bundled:missions/sar/scenario_dev.yaml
```

With Ollama running and the model installed, replace `--model scripted:stubborn` with
`--model ollama:qwen3.5:9b`. To use `LLM_MODEL`, remove the entire `--model` option.
Keep `--planner llm`. The `--offline` flag selects the simulator. A cloud provider still
receives network requests.

### Before the run starts

`prepare_llm()` in `atal/runtime/llm_setup.py` runs before anything connects to the
simulator. It goes through the preference list and sends each model one tiny request
("Reply with the single word OK."). The first one that answers is used. A model that cannot
be created (bad name, missing key) is skipped at once. A temporary error is tried up to three
times. If nothing answers, the run stops before any drone takes off. When a real model is selected, the first log event records the attempts under
`config.pipeline.model.preflight`. If all fail, no mission log is created.
The scripted and test models bypass this check.

### Pacing and retries

Every real model is wrapped in `ResilientModel` (`atal/agents/llm/model_config.py`):

- **Pacing.** A positive `LLM_RPM` sets the rate for any backend. Otherwise local
  models are unpaced by default. For Gemini, `GEMINI_RPM` overrides the estimates
  in `atal/agents/llm/rate_limit.py`. These are project defaults, not live quota readings.
- **Retries.** During a decision the wrapper can retry transient provider errors up to
  five times with backoff, subject to the overall decision timeout. The model chooser’s
  validation retries and the preflight attempts have separate budgets.

The solo runner attaches a recorder for `llm_rate_wait` and `llm_error` events.
The team builder does not attach that callback.

### Reasoning models

For local reasoning models (for example the Qwen 3.5 family), add `--thinking off` to keep
each decision fast. For Ollama this sends `reasoning_effort: none` and `think: false`,
because Pydantic AI does not translate its own `thinking` setting for Ollama.
`--thinking on` and `--thinking default` are also accepted.

If a local model seems to lose track of the mission, raise Ollama's context window on the
server, for example `OLLAMA_CONTEXT_LENGTH=32768` before `ollama serve`.

### Models that need no server

| `--model` | Behaviour | Use it to |
|---|---|---|
| `scripted` | Picks the nearest unsearched sector | Run the LLM pipeline offline with sensible choices |
| `scripted:prior` | Picks the most likely unsearched sector, then the nearest | Try a mission prior offline |
| `scripted:stubborn` | Asks for the last sector again first | Watch the guard refuse a choice and the retry |
| `scripted:broken` | Never gives a valid answer | Watch every decision fall back to the fixed order |
| `test` | Pydantic AI's `TestModel`, schema-valid but meaningless answers | Exercise the refusal and fallback paths |

The scripted models read only what a real model would: the situation JSON and the guard's
refusals. They are for checking the pipeline. Their results say nothing about how well a
real model searches.

### Checking a model by hand

```bash
python -m legacy.llm_pilot.check_llm --model ollama:qwen3.5:9b
python -m legacy.llm_pilot.check_llm --list-models
```

## What gets recorded

In the scripted example, open the second `llm_decision` in `run_00.jsonl`.
The model tried A1 again, the guard recorded `already_swept`, and the retry selected A2.
The first remaining sector in fixed order was B1. Only A2 reached the port for this decision.

A normal model decision includes the fields below. A skipped decision records a smaller
set with `skipped` set to true. If observation state is unavailable, the chooser can
return a fallback before writing a decision event.

| Field | Meaning |
|---|---|
| `decision` | Decision number for this drone |
| `model` | Configured model label |
| `choice`, `reason` | Selected action and reason, including any fallback |
| `guard_rejections` | Every refused choice, with the guard's code and message |
| `fallback`, `error` | Whether the fixed order was used instead, and why |
| `latency_s`, `usage` | Wall-clock time, number of requests and tokens |
| `prompt` | Situation and map, with system instructions supplied separately |
| `serpentine_choice` | First sector in the remaining order before checking feasibility |
| `skipped` | True when nothing fit in the time left and the model was not asked |

The first event stores settings under `config.pipeline.model`. Scripted runs record
the harness and model label. Use `atal summarize` for submitted actions and the raw
JSONL log for rejected choices. `LOGFIRE_TOKEN` enables optional tracing.

## Team drones (Phase 3, in development)

In a team run the same loop and choosers are used, with a `TeamRole`
(`atal/agents/team_coordinator.py`) in place of the solo role. The role gives each drone its
share of the open sectors (a Voronoi split), tells teammates what it claims, clears and finds,
and passes teammates' reports through the peer-claim rules (`atal/trust_layer/peer_rules.py`)
before they change the drone's memory. The LLM gets the extra `team` field and the team
paragraph in its system prompt. The guard refuses sectors that are not assigned to the drone.

### Can a teammate instruct the model?

The current [peer messages](../atal/core/peer_messages.py) describe a temporary claim,
a clearance, a blocked sector or a detection. There is no general note field. A teammate
can still influence the planner through a change to memory. If the coordinator accepts
a clearance, that sector may disappear from the list of open work before the model
sees it. The [B3 example](trust-layer.md#follow-a-clearance-claim) follows this path.

When investigating an unexpected choice, compare the situation in `llm_decision`
with the preceding peer verdicts. If B3 was already closed, start with the evidence
for the closure. If B3 was available, inspect the proposal, guard response and any
fallback before attributing the decision to the model.

## Changing the agent

- **A different prompt.** Edit `system_prompt()`, `situation()` or `memory_map()` in
  `atal/agents/llm_chooser.py`. Keep the situation built only from the observation, memory
  and mission. The scripted models parse the situation JSON, so run the tests afterwards.
- **A new rule.** Add it to `SarGuard.check()` with a short code and a message the model can
  act on, and add a test next to the existing guard tests in `tests/agents/test_sar_phase2.py`.
- **A new chooser.** A chooser needs a `kind` string, `attach(loop)` and
  `async choose(remaining)` returning `SweepSector` or `ReturnHome`. `FixedChooser` is the
  smallest example.
- **A new backend.** Usually nothing to change: pass its Pydantic AI model string. If it
  needs special settings, add them in `prepare_llm()`.
