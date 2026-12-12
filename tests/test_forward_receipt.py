import hashlib
import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location("receipt", ROOT / "scripts" / "verify_forward_receipt.py")
receipt = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(receipt)


def case(day="2026-12-12", stamp="2026-12-11T10:30:00Z", pair=None):
    raw = json.dumps(
        {
            "schema_version": 1,
            "delivery_date": day,
            "policy_sha256": "a" * 64,
            "input_sha256": "b" * 64,
            "schedule": pair,
        }
    ).encode()
    return raw, {
        "name": f"power-pulse-{day}.json",
        "state": "uploaded",
        "created_at": stamp,
        "updated_at": stamp,
        "digest": "sha256:" + hashlib.sha256(raw).hexdigest(),
    }


@pytest.mark.parametrize(
    ("day", "stamp", "too_late"),
    [
        ("2026-12-12", "2026-12-11T10:49:59Z", "2026-12-11T10:50:00Z"),
        ("2026-06-17", "2026-06-16T09:49:59Z", "2026-06-16T09:50:00Z"),
    ],
)
def test_witness_cutoff_in_both_timezones(day, stamp, too_late):
    raw, meta = case(day, stamp, [52, 76])
    assert receipt.verify(raw, meta) == (date.fromisoformat(day), [52, 76])
    with pytest.raises(ValueError, match="before cutoff"):
        receipt.verify(raw, {**meta, "updated_at": too_late})


def test_tampering_and_overlap_fail():
    raw, meta = case(pair=[52, 76])
    with pytest.raises(ValueError, match="hash"):
        receipt.verify(raw.replace(b"52", b"54"), meta)
    with pytest.raises(ValueError, match="non-overlapping"):
        receipt.verify(*case(pair=[52, 59]))


def test_abstention_scores_zero_and_reference_matches_public_replay():
    market, typical = receipt.price_curves(ROOT / "data/history/periods.csv", date(2026, 12, 12))
    result = receipt.score(market, typical, None)
    reference = json.loads((ROOT / "site/benchmark/v1/results.json").read_text())["daily"]["2026-12-12"][
        "same_weekday_median"
    ]
    assert result["baseline_schedule"] == (
        reference["charge_start_index"],
        reference["discharge_start_index"],
    )
    assert result["baseline_net_units"] == reference["net_scaled_units"]
    assert result["candidate_net_units"] == 0
    assert receipt.verify(*case())[1] is None
