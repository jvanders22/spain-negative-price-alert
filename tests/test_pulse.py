import datetime as dt
from itertools import product

import pandas as pd

from negprice import pulse


def rows_for(day: dt.date, step: int = 15) -> pd.DataFrame:
    start = pd.Timestamp(day, tz=pulse.TZ).tz_convert("UTC")
    end = pd.Timestamp(day + dt.timedelta(days=1), tz=pulse.TZ).tz_convert("UTC")
    times = pd.date_range(start, end, inclusive="left", freq=f"{step}min")
    return pd.DataFrame({"date": day.isoformat(), "ts_utc": times, "mtu_min": step, "price_es": 20.0})


def test_windows_match_brute_force_including_negative_prices_and_ties():
    for prices in product((-20, 0, 10), repeat=6):
        actual = pulse.windows(prices, 2)
        candidates = [
            (i, j, sum(prices[i : i + 2]), sum(prices[j : j + 2])) for j in range(2, 5) for i in range(j - 1)
        ]
        assert actual == max(candidates, key=lambda a: a[3] - a[2])


def test_spread_ignores_single_spike_in_favour_of_two_hour_average():
    day = dt.date(2026, 12, 9)
    rows = rows_for(day)
    rows.loc[14:21, "price_es"] = 10
    rows.loc[33, "price_es"] = 100
    rows.loc[79:86, "price_es"] = 40
    html = pulse.render({"date": day.isoformat(), "mtu_min": 15}, rows)
    assert "€90.00" in html and "Peak €100.00 at 08:15" in html
    assert "03:30–05:30" in html and "19:45–21:45" in html and "€30.00/MWh" in html
    assert "before losses and costs" in html


def test_clock_change_days_use_two_elapsed_hours_and_label_repeated_hour():
    spring = dt.date(2026, 3, 29)
    autumn = dt.date(2026, 10, 25)
    first = pulse.curve(rows_for(spring), spring, 15)
    second = pulse.curve(rows_for(autumn), autumn, 15)
    assert first and len(first.cents) == 92
    assert second and len(second.cents) == 100
    assert first.label(6) == "01:30" and first.label(14) == "04:30"
    assert second.label(8) == "02:00 CEST" and second.label(12) == "02:00 CET"
    assert second.label(100) == "24:00"
    assert pulse.curve(rows_for(autumn).drop(index=12), autumn, 15) is None


def test_baseline_only_includes_complete_matching_days_strictly_before_delivery():
    day = dt.date(2026, 12, 9)
    days = [rows_for(day - dt.timedelta(days=i)) for i in range(1, 15)]
    for rows in days:
        rows.loc[0, "price_es"] = 40
    older = rows_for(day - dt.timedelta(days=31))
    tomorrow = rows_for(day + dt.timedelta(days=1))
    for rows in (older, tomorrow):
        rows.loc[0, "price_es"] = 200
    mismatch = rows_for(day - dt.timedelta(days=15), 60)
    partial = rows_for(day - dt.timedelta(days=16)).iloc[1:]
    peers = pd.concat([older, tomorrow, mismatch, partial], ignore_index=True)
    assert pulse.baseline(pd.concat([peers, *days]), day, 15) == (20, 14)
    assert pulse.baseline(pd.concat([peers, *days[:13]]), day, 15) is None


def test_flat_day_does_not_show_a_buy_and_sell_opportunity():
    day = dt.date(2026, 12, 9)
    html = pulse.render({"date": day.isoformat(), "mtu_min": 15}, rows_for(day))
    assert "No positive spread" in html
    assert "Cheaper two hours" not in html
