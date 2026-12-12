import hashlib
import importlib.util
import json
from datetime import date, timedelta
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
    return raw, release(f"{receipt.TRIAL_TAG}-{day}", f"power-pulse-{day}.json", raw, stamp)


def release(tag, name, raw, stamp):
    return {
        "tag_name": tag,
        "draft": False,
        "immutable": True,
        "published_at": stamp,
        "assets": [
            {
                "id": 123,
                "name": name,
                "state": "uploaded",
                "created_at": stamp,
                "updated_at": stamp,
                "digest": "sha256:" + hashlib.sha256(raw).hexdigest(),
            }
        ],
    }


def registration(day):
    last = date.fromisoformat(day)
    first = last - timedelta(days=89)
    stamp = str(first - timedelta(days=2)) + "T10:00:00Z"
    raw = json.dumps({"first_delivery": str(first), "last_delivery": day, "policy_sha256": "a" * 64}).encode()
    return raw, release(receipt.TRIAL_TAG, "trial.json", raw, stamp)


def verify(raw, pub):
    return receipt.verify(raw, pub, *registration(json.loads(raw)["delivery_date"]))


@pytest.mark.parametrize(
    ("day", "stamp", "too_late"),
    [
        ("2026-12-12", "2026-12-11T10:49:59Z", "2026-12-11T10:50:00Z"),
        ("2026-06-17", "2026-06-16T09:49:59Z", "2026-06-16T09:50:00Z"),
    ],
)
def test_witness_cutoff_in_both_timezones(day, stamp, too_late):
    raw, meta = case(day, stamp, [52, 76])
    assert verify(raw, meta) == (date.fromisoformat(day), [52, 76], 123)
    with pytest.raises(ValueError, match="before cutoff"):
        verify(raw, {**meta, "published_at": too_late})
    meta["assets"][0]["updated_at"] = too_late
    with pytest.raises(ValueError, match="before cutoff"):
        verify(raw, meta)


def test_tampering_and_overlap_fail():
    raw, meta = case(pair=[52, 76])
    with pytest.raises(ValueError, match="hash"):
        verify(raw.replace(b"52", b"54"), meta)
    with pytest.raises(ValueError, match="non-overlapping"):
        verify(*case(pair=[52, 59]))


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
    assert verify(*case())[1] is None


@pytest.mark.parametrize(
    "override",
    [
        {"draft": True},
        {"immutable": False},
        {"published_at": None},
        {"tag_name": "another-release"},
    ],
)
def test_untrusted_release_is_rejected(override):
    raw, pub = case()
    with pytest.raises(ValueError, match="immutable GitHub release"):
        verify(raw, {**pub, **override})


def test_policy_is_bound_to_registration_and_it_must_predate_trial():
    raw, pub = case()
    reg, reg_pub = registration("2026-12-12")
    late = {**reg_pub, "published_at": "2026-12-11T00:00:00Z"}
    with pytest.raises(ValueError, match="public before cutoff"):
        receipt.verify(raw, pub, reg, late)
    reg = reg.replace(b"a" * 64, b"c" * 64)
    with pytest.raises(ValueError, match="Registration hash"):
        receipt.verify(raw, pub, reg, reg_pub)
    reg_pub["assets"][0]["digest"] = "sha256:" + hashlib.sha256(reg).hexdigest()
    with pytest.raises(ValueError, match="registered policy"):
        receipt.verify(raw, pub, reg, reg_pub)


def test_four_sundays_after_both_clock_changes_stay_eligible():
    for transition in [date(2026, 3, 29), date(2026, 10, 25)]:
        with pytest.raises(ValueError, match="clock-change"):
            receipt.reference_days(transition)
        for weeks_after in range(1, 5):
            prior = receipt.reference_days(transition + timedelta(weeks=weeks_after))
            assert len(prior) == 4 and transition not in prior
            assert all(day.weekday() == 6 and receipt.regular_day(day) for day in prior)


def test_missing_normal_reference_day_is_not_skipped(tmp_path):
    day = date(2026, 11, 1)
    source = ROOT / "data/history/periods.csv"
    market, typical = receipt.price_curves(source, day)
    assert len(market) == len(typical) == 96
    missing = str(receipt.reference_days(day)[0])
    broken = tmp_path / "periods.csv"
    broken.write_text(
        "".join(
            line
            for line in source.read_text().splitlines(keepends=True)
            if not line.startswith(missing + ",")
        )
    )
    with pytest.raises(ValueError, match=missing):
        receipt.price_curves(broken, day)
