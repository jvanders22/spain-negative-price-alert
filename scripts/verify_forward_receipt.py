"""Verify one public, pre-auction Power Pulse receipt and score it against OMIE history."""

import argparse
import csv
import hashlib
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")
REPO = "jvanders22/spain-negative-price-alert"
TRIAL_TAG = "power-pulse-forward-v0"
UNIT = 160_000  # Internal margin units per EUR/MWh charged.
HURDLE = 15 * UNIT
PAIRS = [(i, j) for i in range(89) for j in range(i + 8, 89)]


def timestamp(raw):
    result = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if result.utcoffset() is None:
        raise ValueError("Witness time must have a UTC offset")
    return result


def delivery_date(raw):
    day = date.fromisoformat(raw)
    if raw != day.isoformat():
        raise ValueError("Non-canonical delivery date")
    return day


def decision_cutoff(day):
    return datetime.combine(day - timedelta(days=1), time(11, 50), MADRID)


def regular_day(day):
    start = datetime.combine(day, time(), MADRID).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time(), MADRID).astimezone(UTC)
    return end - start == timedelta(hours=24)


def reference_days(day):
    if not regular_day(day):
        raise ValueError(f"{day}: clock-change exclusion")
    prior = []
    while len(prior) < 4:
        day -= timedelta(days=7)
        if regular_day(day):
            prior.append(day)
    return prior


def public_asset(release, tag, name, cutoff):
    if (
        release.get("tag_name") != tag
        or release.get("draft") is not False
        or release.get("immutable") is not True
        or not release.get("published_at")
    ):
        raise ValueError("Witness must be the named public immutable GitHub release")
    published = timestamp(release["published_at"])
    if published >= cutoff:
        raise ValueError("Release was not public before cutoff")
    assets = [asset for asset in release["assets"] if asset.get("name") == name]
    if len(assets) != 1 or assets[0].get("state") != "uploaded":
        raise ValueError("Release must contain exactly one matching uploaded asset")
    asset = assets[0]
    start, updated = (timestamp(asset[key]) for key in ("created_at", "updated_at"))
    if not start <= updated < cutoff:
        raise ValueError("Asset was not uploaded before cutoff")
    return asset, start, published


def verify_registration(raw, release, day):
    registration = json.loads(raw)
    first, last = (delivery_date(registration[k]) for k in ("first_delivery", "last_delivery"))
    if not first <= day <= last or (last - first).days != 89:
        raise ValueError("Receipt is outside the registered 90-date window")
    policy_hash = registration["policy_sha256"]
    if not re.fullmatch(r"[a-f0-9]{64}", policy_hash):
        raise ValueError("Registration must contain a SHA-256 policy digest")
    before_trial = datetime.combine(first - timedelta(days=1), time(), MADRID)
    asset, _, _ = public_asset(release, TRIAL_TAG, "trial.json", before_trial)
    if asset.get("digest") != f"sha256:{hashlib.sha256(raw).hexdigest()}":
        raise ValueError("Registration hash does not match the public asset")
    return policy_hash


def verify(raw, release, registration_raw, registration_release):
    receipt = json.loads(raw)
    if type(receipt.get("schema_version")) is not int or receipt["schema_version"] != 1:
        raise ValueError("Unsupported receipt schema")
    day = delivery_date(receipt["delivery_date"])
    reference_days(day)  # Reject clock-change targets even if they have a receipt.
    cutoff = decision_cutoff(day)
    asset, started, published = public_asset(release, f"{TRIAL_TAG}-{day}", f"power-pulse-{day}.json", cutoff)
    if any(t.astimezone(MADRID).date() != cutoff.date() for t in (started, published)):
        raise ValueError("Asset and release must be witnessed on the decision day")
    if asset.get("digest") != f"sha256:{hashlib.sha256(raw).hexdigest()}":
        raise ValueError("Receipt hash does not match the public asset")
    registered_hash = verify_registration(registration_raw, registration_release, day)
    if receipt.get("policy_sha256") != registered_hash:
        raise ValueError("Receipt does not match the registered policy")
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
    return day, pair, asset["id"]


def price_curves(path, day):
    wanted = [day, *reference_days(day)]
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
    for iso_day, rows in curves.items():
        rows.sort()
        if [t for t, _ in rows] != list(range(0, 1440, 15)):
            raise ValueError(f"{iso_day}: missing or ineligible 96-slot curve")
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


def github_release(tag):
    with urlopen(f"https://api.github.com/repos/{REPO}/releases/tags/{tag}", timeout=15) as stream:
        return json.load(stream)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--market-csv", type=Path, required=True)
    args = parser.parse_args()
    raw = args.receipt.read_bytes()
    target = delivery_date(json.loads(raw)["delivery_date"])
    registration = github_release(TRIAL_TAG)
    with urlopen(f"https://github.com/{REPO}/releases/download/{TRIAL_TAG}/trial.json", timeout=15) as stream:
        registration_raw = stream.read()
    day, schedule, asset_id = verify(
        raw, github_release(f"{TRIAL_TAG}-{target}"), registration_raw, registration
    )
    scored = score(*price_curves(args.market_csv, day), schedule)
    print(json.dumps({"delivery_date": str(day), "witness_asset_id": asset_id, **scored}, indent=2))


if __name__ == "__main__":
    main()
