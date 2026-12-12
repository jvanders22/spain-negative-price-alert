"""Verify one public, pre-auction Power Pulse receipt and score it against OMIE history."""

import argparse
import csv
import hashlib
import json
import re
from datetime import datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")
REPO = "jvanders22/spain-negative-price-alert"
UNIT = 160_000  # Internal margin units per EUR/MWh charged.
HURDLE = 15 * UNIT
PAIRS = [(i, j) for i in range(89) for j in range(i + 8, 89)]


def timestamp(raw):
    result = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if result.utcoffset() is None:
        raise ValueError("Witness time must have a UTC offset")
    return result


def verify(raw, metadata):
    receipt = json.loads(raw)
    if type(receipt.get("schema_version")) is not int or receipt["schema_version"] != 1:
        raise ValueError("Unsupported receipt schema")
    day = datetime.strptime(receipt["delivery_date"], "%Y-%m-%d").date()
    if receipt["delivery_date"] != day.isoformat():
        raise ValueError("Non-canonical delivery date")
    name = f"power-pulse-{day}.json"
    cutoff = datetime.combine(day - timedelta(days=1), time(11, 50), MADRID)
    digest = f"sha256:{hashlib.sha256(raw).hexdigest()}"
    if (
        metadata.get("state") != "uploaded"
        or metadata.get("name") != name
        or metadata.get("digest") != digest
    ):
        raise ValueError("Wrong upload name, state or hash")
    start, updated = (timestamp(metadata[key]) for key in ("created_at", "updated_at"))
    if start.astimezone(MADRID).date() != cutoff.date() or not start <= updated < cutoff:
        raise ValueError("Asset was not uploaded on the decision day before cutoff")
    for key in ("policy_sha256", "input_sha256"):
        if not re.fullmatch(r"[a-f0-9]{64}", receipt.get(key, "")):
            raise ValueError(f"{key} must be a SHA-256 hex digest")
    pair = receipt["schedule"]
    if pair is not None and (
        not isinstance(pair, list)
        or len(pair) != 2
        or not all(type(q) is int for q in pair)
        or not 0 <= pair[0] <= pair[1] - 8 <= 80
    ):
        raise ValueError("Schedule must be null or two ordered, non-overlapping in-day starts")
    return day, pair


def price_curves(path, day):
    wanted = {day, *(day - timedelta(days=7 * w) for w in range(1, 5))}
    curves = {d.isoformat(): [] for d in wanted}
    with path.open(newline="") as stream:
        for row in csv.DictReader(stream):
            if row["date"] not in curves or row["mtu_min"] != "15":
                continue
            t = timestamp(row["ts_utc"]).astimezone(MADRID)
            cents = Decimal(row["price_es"]) * 100
            if t.date().isoformat() != row["date"] or cents != int(cents):
                raise ValueError("Malformed market observation")
            curves[row["date"]].append((t.hour * 60 + t.minute, int(cents)))
    for date, rows in curves.items():
        rows.sort()
        if [t for t, _ in rows] != list(range(0, 1440, 15)):
            raise ValueError(f"{date}: missing or ineligible 96-slot curve")
    actual = [v for _, v in curves.pop(str(day))]
    prior = list(curves.values())
    median = []
    for i in range(96):
        cents = sorted(row[i][1] for row in prior)
        median.append(cents[1] + cents[2])
    return [2 * cents for cents in actual], median


def score(market, typical, candidate):
    def windows(curve):
        return [sum(curve[i : i + 8]) for i in range(89)]

    def margin(curve, pair):
        return 0 if pair is None else 85 * curve[pair[1]] - 100 * curve[pair[0]] - HURDLE

    actual, baseline = windows(market), windows(typical)
    proposal = max(PAIRS, key=lambda p: margin(baseline, p))
    reference = proposal if margin(baseline, proposal) > 0 else None
    got, ref = margin(actual, candidate), margin(actual, reference)
    return {
        "baseline_schedule": reference,
        "candidate_schedule": candidate,
        "baseline_net_units": ref,
        "candidate_net_units": got,
        "paired_uplift_units": got - ref,
        "scaled_units_per_euro": UNIT,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--asset-id", type=int, required=True)
    parser.add_argument("--market-csv", type=Path, required=True)
    args = parser.parse_args()
    with urlopen(
        f"https://api.github.com/repos/{REPO}/releases/assets/{args.asset_id}", timeout=15
    ) as stream:
        metadata = json.load(stream)
    day, schedule = verify(args.receipt.read_bytes(), metadata)
    scored = score(*price_curves(args.market_csv, day), schedule)
    print(json.dumps({"delivery_date": str(day), "witness_asset_id": args.asset_id, **scored}, indent=2))


if __name__ == "__main__":
    main()
