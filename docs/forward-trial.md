# Power Pulse: pre-auction trial v0

**User:** a Spanish standalone battery operator or market analyst, or a read-only agent briefing them.
**Use:** before the next-day auction, flag when doing the usual two-hour cycle is a bad idea or a different
two-hour pair is worth reviewing. This is a second opinion, not a market-access or trading product.
The incumbent is the same-weekday median baseline from the public 174-day replay. Only forecast-informed
decisions on unseen dates can establish incremental skill.

## Contract and evaluation

- One Spanish bidding zone, one delivery date, one optional charge-then-discharge cycle, two hours per leg,
  85% round-trip efficiency and an illustrative €15/MWh charged hurdle. Use only 96-slot days for v0.
- Before the first decision day, publicly register a 90-calendar-date window and a SHA-256 digest of the
  candidate implementation and configuration in a locked, immutable GitHub release tagged
  `power-pulse-forward-v0`. Its `trial.json` contains `first_delivery`, `last_delivery`, and `policy_sha256`.
  Publish the deterministic policy bundle separately and supply its hash in that registration; do not
  publish REE forecast payloads or credentials. Observed generation is not a forecast input.
- Aim to publish at 11:30 Madrid; hard trial cutoff 11:50 on the day before delivery, ahead of the noon auction.
  Publish one decision receipt (schedule or explicit abstention, registered policy hash, input hash) in an
  immutable GitHub prerelease tagged `power-pulse-forward-v0-YYYY-MM-DD` (delivery date). The verifier requires
  both the asset and its enclosing release to be public by the cutoff, matching the bytes to the host's digest.
  An early upload followed by a late publication fails. The uploader and running ledger are not deployed.
- Report every calendar date: scored (including explicit abstention), missing/late receipt, missing market data,
  or clock-change exclusion. Only clock-change target dates are excluded from the coverage denominator;
  missing receipts or prices cannot turn into successful abstentions or exclusions. The canonical daily tag
  and exactly one matching asset prevent choosing between alternative receipts in the same release.
- After the auction, independently reconstruct the baseline from the four most recent regular matching weekdays.
  Skip only known Madrid clock-change dates, not ordinary days with missing data. This is the forward-trial
  comparator; the frozen historical v1 replay is unchanged. Score both frozen decisions on the realised target
  curve using the v1 assumptions. Report paired lift per MWh of daily charging allowance, dates that missed
  the cost hurdle, and coverage.
- First checkpoint: 30 consecutive eligible dates as a smoke test outside the registered window, not proof. For a prespecified 90-date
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
python3 scripts/verify_forward_receipt.py --receipt receipt.json --market-csv periods.csv
```

The command requires the canonical public registration and daily release; neither exists yet. Use market
history checked against OMIE. The receipt is JSON with `schema_version`, `delivery_date`, `policy_sha256`,
`input_sha256`, and `schedule` (two zero-based quarter-hour starts or null). The scorer emits signed
integers with a scale of 160,000 units per EUR/MWh charged. This matches the frozen v1 replay.

References: [OMIE's day-ahead session](https://www.omie.es/en/mercado-de-electricidad) and
[GitHub asset digest and timestamps](https://docs.github.com/en/rest/releases/assets), and
[GitHub release metadata](https://docs.github.com/en/rest/releases/releases).
