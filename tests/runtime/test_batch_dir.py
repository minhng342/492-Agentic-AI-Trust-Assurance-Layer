"""Two batches started in the same second get their own folders, so neither writes into
the other's evidence."""
import asyncio
from datetime import datetime, timezone

import pytest

from atal.core.paths import new_batch_dir
from atal.runtime import run_single, run_team


def test_a_taken_batch_name_gets_a_suffix(tmp_path):
    first = new_batch_dir(tmp_path, "20261217T120000Z-sar")
    second = new_batch_dir(tmp_path, "20261217T120000Z-sar")
    assert first.name == "20261217T120000Z-sar"
    assert second.name == "20261217T120000Z-sar-2"
    assert first.is_dir() and second.is_dir()


@pytest.mark.parametrize("runner", [run_single, run_team])
def test_same_second_batches_do_not_share_a_folder(monkeypatch, tmp_path, runner):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 17, 12, 0, tzinfo=timezone.utc)

    class StopBeforeFlight(Exception):
        pass

    seen = []

    async def record_folder(args, mission, scenario, i, out_dir, *rest, **kw):
        seen.append(out_dir)
        raise StopBeforeFlight

    monkeypatch.setattr(runner, "datetime", Clock)
    monkeypatch.setattr(runner, "run_one", record_folder)
    args = runner.parse_args(["--offline", "--runs", "1", "--out", str(tmp_path)])
    for _ in range(2):
        with pytest.raises(StopBeforeFlight):
            asyncio.run(runner.main(args))
    assert seen[0] != seen[1]
