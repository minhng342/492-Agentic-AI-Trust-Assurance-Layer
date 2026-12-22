# Contributing to ATAL

Start with the [setup guide](docs/setup.md) and [documentation index](docs/README.md). Run the commands below from the repository root with your Python 3.12 environment active. Install the package with its test dependency first.

```bash
python -m pip install -e ".[dev]"
```

## Make a change

Start from an up-to-date main branch with a clean working tree. Replace the example branch name with a short name for your change.

```bash
git switch main
git pull --ff-only origin main
git switch -c docs/agent-guide
```

Edit the files, inspect the changes with `git diff`, then stage the files you intend to include. For example, for an edit to the agent guide, run `git add docs/agent.md`.

```bash
git diff --cached
git diff --cached --check
git commit -m "Explain how the planner retries a rejected sector"
```

Use a short present-tense summary that describes your change. Keep keys, tokens, local environment files and generated run logs out of commits.

## Check the change

- Add a regression test for a behavior change. Tests follow the package layout, so flight tests belong in [tests/flight/](tests/flight/).
- Follow the [dependency rules](docs/architecture.md#dependency-rules). Keep the scenario’s hidden target coordinates out of agent and trust-layer inputs.
- List new package modules in the [architecture index](docs/architecture.md#every-file). Update the relevant guide when a command, setting or output changes.
- If you fix a [known issue](docs/known-issues.md), remove its entry in the same pull request.
- For documentation edits, check links, render diagrams and try the examples you changed. Say which examples require a lab machine or a real model.

## Submit for review

Keep your branch synced with main. Resolve any conflicts before running the offline tests and pushing your branch.

```bash
git fetch origin
git merge origin/main
python -m pytest
git push -u origin HEAD
```

Open a pull request targeting `main` and request review from Dr. Alexandre Barreto. Explain the change, which checks passed and what remains unverified. Push follow-up commits to the same branch. Do not push directly to `main`.
