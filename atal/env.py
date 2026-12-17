"""Load KEY=VALUE lines from a .env file (./.env in the current folder, else the
checkout's .env) into os.environ (never overriding
variables that are already set). No dependency on python-dotenv. Values are
never printed or logged; callers learn only which keys were set.

A quoted value ends at its closing quote, and anything after it (a comment) is ignored.
An unquoted value ends at a "#" that starts the value or follows a space or tab, so
`KEY=value  # note` sets `value` and `KEY=abc#def` keeps the "#"."""
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_env_file(path: Path | str | None = None) -> list[str]:
    if path is None:
        path = Path.cwd() / ".env"
        if not path.is_file():
            path = REPO_ROOT / ".env"
    path = Path(path)
    if not path.is_file():
        return []
    loaded = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = _parse_value(value)
        if key and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def _parse_value(raw: str) -> str:
    value = raw.strip()
    if value[:1] in ("'", '"'):
        end = value.find(value[0], 1)
        if end > 0:
            return value[1:end]
    if value.startswith("#"):
        return ""
    for sep in (" #", "\t#"):
        value = value.split(sep, 1)[0]
    return value.strip()
