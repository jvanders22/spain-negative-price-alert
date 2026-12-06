import pandas as pd

from negprice.outputs import price_benchmark

TODAY = {"date": "2026-12-07", "mtu_min": 15, "cheapest_3h": {"mean": 198.12}}


def test_price_benchmark_uses_only_same_weekday_prior_eight_weeks_and_same_resolution():
    daily = pd.DataFrame(
        [
            ("2026-12-14", 15, -1000),
            ("2026-12-07", 15, 198.12),
            ("2026-12-06", 15, -1000),
            ("2026-11-30", 15, -10),
            ("2026-11-23", 15, 57.27),
            ("2026-11-16", 15, 99.26),
            ("2026-11-09", 15, 200),
            ("2026-11-02", 60, -1000),
            ("2026-10-26", 15, None),
            ("2026-10-05", 15, -1000),
        ],
        columns=["date", "mtu_min", "cheapest_3h_mean"],
    )
    text = price_benchmark(TODAY, daily)
    assert "198.12 €/MWh vs a median of 78.27 €/MWh" in text
    assert "4 comparable days" in text


def test_price_benchmark_omits_small_samples():
    daily = pd.DataFrame([("2026-11-30", 15, -10)], columns=["date", "mtu_min", "cheapest_3h_mean"])
    assert price_benchmark(TODAY, daily) == ""
