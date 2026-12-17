"""Paired comparison uses each reference run at most once, even when several runs share
one victim position (a scenario with a fixed victim)."""
from atal.evaluation.compare import paired_comparison


def run(index, seconds, x=430, y=560):
    return dict(run_index=index, seed=42 + index, victim={"x_m": x, "y_m": y},
                time_to_find_s=seconds)


def test_runs_at_the_same_position_pair_with_their_own_reference():
    ref = [run(0, 10), run(1, 30)]
    result = paired_comparison(ref, [run(0, 10), run(1, 30)], n_boot=100)
    assert [p["reference_s"] for p in result["per_run"]] == [10, 30]
    assert result["speedup"]["mean"] == 1


def test_reordered_rows_still_pair_by_seed_and_run_index():
    ref = [run(1, 30), run(0, 10)]
    result = paired_comparison(ref, [run(0, 5), run(1, 15)], n_boot=100)
    assert [p["reference_s"] for p in result["per_run"]] == [10, 30]


def test_a_reference_run_is_never_used_twice():
    ref = [run(0, 10)]
    result = paired_comparison(ref, [run(0, 10), run(1, 20)], n_boot=100)
    assert result["matched"] == 1 and result["unpaired"] == 1


def test_different_positions_still_pair_by_position():
    ref = [run(0, 10, x=1, y=1), run(1, 20, x=2, y=2)]
    result = paired_comparison(ref, [run(5, 20, x=2, y=2)], n_boot=100)
    assert [p["reference_s"] for p in result["per_run"]] == [20]


def test_summarize_answers_help():
    import pytest

    from atal.evaluation import summarize_run
    with pytest.raises(SystemExit) as stop:
        summarize_run.main(["--help"])
    assert stop.value.code == 0


def test_unmatched_run_cannot_take_a_later_exact_match():
    reference = [run(1, 30)]
    for batch in ([run(0, 10), run(1, 30)], [run(1, 30), run(0, 10)]):
        result = paired_comparison(reference, batch, n_boot=100)
        assert result["unpaired"] == 1
        assert [p["run_index"] for p in result["per_run"]] == [1]
        assert result["speedup"]["mean"] == 1
