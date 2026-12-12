import importlib.util
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

BENCHMARK = Path(__file__).parents[1] / "site" / "benchmark" / "v1"
SPEC = importlib.util.spec_from_file_location("public_benchmark", BENCHMARK / "verify.py")
benchmark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(benchmark)


def test_reference_policies_do_not_see_delivery_prices():
    dataset = json.loads((BENCHMARK / "dataset.json").read_text())["prices"]
    day = date(2026, 12, 12)
    before = benchmark.score(dataset, day)
    dataset[str(day)] = [5_000] * 96
    after = benchmark.score(dataset, day)
    for rule in ("prior_day", "same_weekday_median"):
        assert before[rule][0] == after[rule][0]
        assert before[rule][2:] == after[rule][2:]
        assert before[rule][1] != after[rule][1]
    assert before["perfect_hindsight"][0] and not after["perfect_hindsight"][0]


def test_frozen_verification_rejects_altered_expected_results(tmp_path):
    changed = tmp_path / "edited-results.json"
    changed.write_bytes((BENCHMARK / "results.json").read_bytes().replace(b"110.01", b"111.01"))
    result = subprocess.run(
        [sys.executable, str(BENCHMARK / "verify.py"), "--expected", str(changed)],
        check=False,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 1
    assert "results do not match" in result.stderr


def test_an_external_schedule_matches_reference_and_cannot_cherry_pick():
    raw = (BENCHMARK / "dataset.json").read_bytes()
    report = json.loads((BENCHMARK / "results.json").read_text())
    schedule = {}
    for d, row in report["daily"].items():
        rule = row["same_weekday_median"]
        schedule[d] = (
            [rule["charge_start_index"], rule["discharge_start_index"]] if rule["selected"] else None
        )
    assert (
        benchmark.score_submission(raw, report, schedule)["results"]
        == report["results"]["same_weekday_median"]
    )
    schedule.pop(next(iter(schedule)))
    import pytest

    with pytest.raises(ValueError, match="every scored date"):
        benchmark.score_submission(raw, report, schedule)
