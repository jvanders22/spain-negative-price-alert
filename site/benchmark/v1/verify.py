"""Reproduce the Spain Power Pulse v1 benchmark with Python 3.9+ (standard library only)."""

import argparse
import csv
import hashlib
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")
START, END = date(2026, 6, 16), date(2026, 12, 12)
SOURCE_COMMIT = "638a534a246aa7061cd5da7c457365fe2eb8c557"
SOURCE_URL = (
    "https://raw.githubusercontent.com/jvanders22/spain-negative-price-alert/"
    f"{SOURCE_COMMIT}/data/history/periods.csv"
)
PAIRS = [(i, j) for i in range(89) for j in range(i + 8, 89)]
NAMES = ("prior_day", "same_weekday_median", "perfect_hindsight")
UNIT = 160_000  # 2 half-cents per cent × 100 cents per euro × 8 periods × 100 efficiency scale.
HURDLE = 15 * UNIT


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"


def fixture_from_csv(path):
    raw = {}
    with path.open(newline="") as stream:
        for row in csv.DictReader(stream):
            day = date.fromisoformat(row["date"])
            if not START - timedelta(days=28) <= day <= END or row["mtu_min"] != "15":
                continue
            stamp = datetime.fromisoformat(row["ts_utc"].replace("Z", "+00:00")).astimezone(MADRID)
            cents = Decimal(row["price_es"]) * 100
            if stamp.date() != day or cents != int(cents):
                raise ValueError(f"Bad observation: {day} {stamp}")
            raw.setdefault(day, []).append((stamp.hour * 60 + stamp.minute, int(cents)))
    return {
        "source_url": SOURCE_URL,
        "price_unit": "EUR cents/MWh",
        "interval_minutes": 15,
        "timezone": "Europe/Madrid",
        "prices": {
            str(day): [v for _, v in sorted(rows)]
            for day, rows in raw.items()
            if [minute for minute, _ in sorted(rows)] == list(range(0, 1440, 15))
        },
    }


def windows(half_cents):
    return [sum(half_cents[i : i + 8]) for i in range(89)]


def net(curve, pair):
    buy, sell = pair
    return 85 * curve[sell] - 100 * curve[buy] - HURDLE


def score(prices, day):
    prev = day - timedelta(days=1)
    prior = [day - timedelta(days=7 * w) for w in range(1, 5)]
    if not all(str(d) in prices for d in [day, prev, *prior]):
        return None
    actual = windows([2 * x for x in prices[str(day)]])
    yesterday = windows([2 * x for x in prices[str(prev)]])
    typical = []
    for i in range(96):
        ordered = sorted(prices[str(w)][i] for w in prior)
        typical.append(ordered[1] + ordered[2])
    decisions = {}
    curves = [yesterday, windows(typical), actual]
    for i, name in enumerate(NAMES):
        curve = curves[i]
        # PAIRS is ordered by (buy, sell); max keeps the first pair on exact ties.
        pair = max(PAIRS, key=lambda p: net(curve, p))
        decision = net(curve, pair) > 0
        decisions[name] = (
            decision,
            net(actual, pair) if decision else 0,
            pair[0] if decision else None,
            pair[1] if decision else None,
        )
    return decisions


def evaluate(raw_fixture):
    fixture = json.loads(raw_fixture)
    if fixture["source_url"] != SOURCE_URL or fixture["interval_minutes"] != 15:
        raise ValueError("Unexpected dataset identity")
    prices = fixture["prices"]
    if any(len(row) != 96 or any(type(v) is not int for v in row) for row in prices.values()):
        raise ValueError("Expected 96 integer-cent prices per day")
    days = [(START + timedelta(days=i)) for i in range((END - START).days + 1)]
    scored = {str(d): result for d in days if (result := score(prices, d)) is not None}
    skipped = [str(d) for d in days if str(d) not in scored]
    results = {name: aggregate([d[name] for d in scored.values()]) for name in NAMES}
    return {
        "benchmark_id": "spain-day-ahead-battery-window-v1",
        "dataset_sha256": hashlib.sha256(raw_fixture).hexdigest(),
        "score_window": [str(START), str(END)],
        "scored_days": len(scored),
        "excluded_dates": skipped,
        "market": "Spain OMIE day-ahead",
        "policy_assumptions": {
            "round_trip_efficiency_percent": 85,
            "illustrative_hurdle_eur_per_mwh_charged": 15,
            "periods_per_leg": 8,
            "max_cycles_per_day": 1,
            "net_scaled_units_per_euro": UNIT,
            "window_indices": "zero-based Madrid quarter-hours (00:00 = 0)",
            "ties": "earliest charge, then earliest discharge",
            "actual_bids_or_clearing_simulated": False,
        },
        "results": results,
        "daily": {
            d: {
                k: {
                    "selected": v[0],
                    "net_scaled_units": v[1],
                    "charge_start_index": v[2],
                    "discharge_start_index": v[3],
                }
                for k, v in row.items()
            }
            for d, row in scored.items()
        },
    }


def aggregate(outcomes):
    total = sum(v[1] for v in outcomes)
    mean = Decimal(total) / (UNIT * len(outcomes))
    return {
        "selected_days": sum(v[0] for v in outcomes),
        "below_hurdle_days": sum(v[0] and v[1] < 0 for v in outcomes),
        "mean_net_eur_per_mwh_daily_charge_allowance": str(mean.quantize(Decimal("0.01"))),
        "total_net_scaled_units": total,
    }


def score_submission(raw_fixture, report, schedule):
    """Score one explicit pair or no trade per eligible date, using the same fixed rules."""
    prices = json.loads(raw_fixture)["prices"]
    if schedule.keys() != report["daily"].keys():
        raise ValueError("Submission must include every scored date and no other dates.")
    outcomes = []
    for day, pair in sorted(schedule.items()):
        if pair is None:
            outcomes.append((False, 0))
        elif (
            isinstance(pair, list)
            and len(pair) == 2
            and all(type(i) is int for i in pair)
            and 0 <= pair[0] <= pair[1] - 8 <= 80
        ):
            actual = windows([2 * x for x in prices[day]])
            outcomes.append((True, net(actual, pair)))
        else:
            raise ValueError(f"{day}: expected null or valid [charge_start, discharge_start].")
    return {
        "benchmark_id": report["benchmark_id"],
        "dataset_sha256": report["dataset_sha256"],
        "scored_days": report["scored_days"],
        "results": aggregate(outcomes),
        "caution": "Replays a submitted schedule; cannot prove it was chosen before the auction.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path(__file__).with_name("dataset.json"))
    parser.add_argument("--expected", type=Path, default=Path(__file__).with_name("results.json"))
    parser.add_argument("--source-csv", type=Path, help="independently reconstruct from the pinned CSV")
    parser.add_argument(
        "--emit", action="store_true", help="emit canonical JSON instead of verifying expected results"
    )
    parser.add_argument("--submission", type=Path, help="score a JSON date-to-schedule map")
    args = parser.parse_args()
    if args.emit and args.submission:
        parser.error("--emit and --submission are mutually exclusive")
    raw = args.dataset.read_bytes()
    if args.source_csv and raw != canonical(fixture_from_csv(args.source_csv)).encode():
        parser.exit(1, "Dataset does not match the pinned-source reconstruction.\n")
    recomputed = evaluate(raw)
    if args.emit:
        print(canonical(recomputed), end="")
    elif args.expected.read_bytes() != canonical(recomputed).encode():
        parser.exit(1, "Benchmark results do not match.\n")
    elif args.submission:
        try:
            schedule = json.loads(args.submission.read_bytes())
            if not isinstance(schedule, dict):
                raise ValueError("Submission must be a JSON object keyed by delivery date.")
            print(canonical(score_submission(raw, recomputed, schedule)), end="")
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
    else:
        print(
            f"Verified {recomputed['benchmark_id']}: {recomputed['scored_days']} days;"
            " dataset and results match."
        )


if __name__ == "__main__":
    main()
