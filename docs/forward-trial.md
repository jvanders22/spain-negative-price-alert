# Power Pulse: pre-auction trial v0

**User:** a Spanish standalone battery operator or market analyst, or a read-only agent briefing them.
**Use:** before the next-day auction, flag when doing the usual two-hour cycle is a bad idea or a different
two-hour pair is worth reviewing. This is a second opinion, not a market-access or trading product.
The incumbent is the same-weekday median baseline from the public 174-day replay. Only forecast-informed
decisions on unseen dates can establish incremental skill.

## Contract and evaluation

- One Spanish bidding zone, one delivery date, one optional charge-then-discharge cycle, two hours per leg,
  85% round-trip efficiency and an illustrative €15/MWh charged hurdle. Use only 96-slot days for v0.
- Freeze a policy/configuration hash before collection. Each day publish one receipt per policy and date with
  the candidate schedule or explicit abstention, version, and hashes of the inputs known at decision time.
  Do not publish REE forecast payloads or credentials. Start with timestamped demand and wind-plus-solar
  predictions and prior OMIE curves. Observed generation is not a forecast input.
- Aim to witness at 11:30 Madrid; hard trial cutoff 11:50 on the day before delivery, ahead of the noon auction.
  The planned witness is a public GitHub release asset. Use the host’s upload metadata, stable asset ID, and
  SHA-256 digest of the bytes. A timestamp typed into the JSON or in a Git commit is not evidence.
  v0 can check public asset metadata, but the uploader and running ledger are not deployed.
- Report all dates: eligible scored, documented abstention, missing/late receipt, missing market data or
  clock-change exclusion. Never pass a missing receipt off as a valid no-cycle decision. Duplicate receipts
  have no valid candidate outcome. Publish coverage as well as scores.
- After the auction, independently reconstruct the baseline from the prior four matching weekday OMIE
  curves; score both frozen decisions on the realised target curve using the v1 assumptions.
  Report paired lift per MWh of daily charging allowance, dates that missed the cost hurdle, and coverage.
- First checkpoint: 30 consecutive eligible dates as a smoke test, not proof. For a prespecified 90-date
  shadow trial, advance only if coverage is ≥95%, paired average lift is positive with a weekly block-bootstrap
  95% interval above zero, and the candidate does not produce more below-hurdle cycles. Otherwise report the
  result and keep the baseline. Do not select or retune the candidate using the scored interval.

Out of scope: live orders, fill assumptions, asset-specific profitability, intraday and balancing markets,
city-level price maps, and a new site. A future geographic view needs real geographic explanatory data.

The verifier checks a call's content, before-cutoff receipt and settlement arithmetic; it does not prove that
private inputs were available before cutoff, that no late data was used, that the published ledger is complete,
or that a simulated schedule would clear.

## Run the prototype

```sh
python3 scripts/verify_forward_receipt.py --receipt receipt.json --asset-id 123 --market-csv periods.csv
```

The example asset ID is a placeholder, not a live receipt. Use the actual numeric asset ID and source market
history checked against OMIE. The receipt is JSON with `schema_version`, `delivery_date`, `policy_sha256`,
`input_sha256`, and `schedule` (two zero-based quarter-hour starts or null). The scorer emits signed
integers with a scale of 160,000 units per EUR/MWh charged. This matches the frozen v1 replay.

References: [OMIE's day-ahead session](https://www.omie.es/en/mercado-de-electricidad) and
[GitHub asset digest and timestamps](https://docs.github.com/en/rest/releases/assets).
