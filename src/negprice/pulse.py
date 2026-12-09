"""The public market briefing: a complete delivery day's native price curve and sustained spread."""

import datetime as dt
import math
from dataclasses import dataclass
from statistics import median

import pandas as pd

from .summary import TZ


@dataclass(frozen=True)
class Curve:
    start: pd.Timestamp
    step: int
    cents: tuple[int, ...]

    def at(self, i: int) -> pd.Timestamp:
        return (self.start + pd.Timedelta(minutes=i * self.step)).tz_convert(TZ)

    def label(self, i: int) -> str:
        value = self.at(i)
        if i == len(self.cents):
            return "24:00"
        # Mark both occurrences of an ambiguous time on an autumn clock-change day.
        other = (value.tz_convert("UTC") + pd.Timedelta(hours=1 if value.fold == 0 else -1)).tz_convert(TZ)
        return value.strftime("%H:%M %Z" if value.hour == other.hour else "%H:%M")


def curve(rows: pd.DataFrame, day: dt.date, step: int) -> Curve | None:
    if step not in (15, 60) or rows.empty:
        return None
    a = pd.Timestamp(day, tz=TZ).tz_convert("UTC")
    b = pd.Timestamp(day + dt.timedelta(days=1), tz=TZ).tz_convert("UTC")
    times = pd.date_range(a, b, inclusive="left", freq=f"{step}min")
    rows = rows.sort_values("ts_utc")
    if not rows.mtu_min.eq(step).all() or not times.equals(pd.DatetimeIndex(rows.ts_utc)):
        return None
    if not all(math.isfinite(v) for v in rows.price_es):
        return None
    return Curve(a, step, tuple(round(v * 100) for v in rows.price_es))


def windows(values: tuple[int, ...], width: int) -> tuple[int, int, int, int]:
    """Maximise the gross average spread with two contiguous, non-overlapping windows, buy first."""
    sums = [sum(values[i : i + width]) for i in range(len(values) - width + 1)]
    buy = 0
    best = (0, width, sums[0], sums[width])
    for sell in range(width, len(sums)):
        candidate = sell - width
        if sums[candidate] < sums[buy]:
            buy = candidate
        if sums[sell] - sums[buy] > best[3] - best[2]:
            best = (buy, sell, sums[buy], sums[sell])
    return best


def baseline(periods: pd.DataFrame, day: dt.date, step: int) -> tuple[float, int] | None:
    floor = (day - dt.timedelta(days=30)).isoformat()
    recent = periods[periods.date.between(floor, day.isoformat(), inclusive="left")]
    spans = []
    for date, rows in recent.groupby("date"):
        series = curve(rows, dt.date.fromisoformat(date), step)
        if series:
            spans.append((max(series.cents) - min(series.cents)) / 100)
    return (median(spans), len(spans)) if len(spans) >= 14 else None


def _chart(series: Curve, pair: tuple[int, int] | None) -> str:
    values = series.cents
    low, high = min(values) / 100, max(values) / 100
    raw = max(10, (high - low) / 3)
    scale = 10 ** math.floor(math.log10(raw))
    tick = next(x * scale for x in (1, 2, 2.5, 5, 10) if x * scale >= raw)
    bottom = math.floor(low / tick) * tick
    top = math.ceil(high / tick) * tick
    # Keep peaks and troughs just inside the plotted area.
    if high == top:
        top += tick / 4
    if low == bottom:
        bottom -= tick / 4

    def x(i: int) -> float:
        return i / len(values)

    def y(v: float) -> float:
        return (top - v) / (top - bottom)

    ticks = range(math.ceil(bottom / tick), math.floor(top / tick) + 1)
    guides = "".join(
        f'<span class="y-tick" style="--at:{y(t * tick):.4%}">{t * tick:g}</span>' for t in ticks
    )
    grid = "".join(
        f'<path class="grid{" zero" if t == 0 else ""}" d="M0 {100 * y(t * tick):.2f}H100"/>' for t in ticks
    )
    bands = ""
    if pair:
        width = 120 // series.step
        bands = "".join(
            f'<rect class="{kind}-band" x="{100 * x(i):.2f}" width="{100 * x(width):.2f}" height="100"/>'
            for kind, i in zip(("cheap", "dear"), pair, strict=True)
        )
    trace = (
        f"M0 {100 * y(values[0] / 100):.3f}"
        + "".join(f"H{100 * x(i):.3f}V{100 * y(v / 100):.3f}" for i, v in enumerate(values[1:], 1))
        + "H100"
    )
    peak = values.index(max(values))
    times = [(0, "00:00"), (len(values), "24:00")]
    times += [
        (i, f"{series.at(i):%H}:00")
        for i in range(1, len(values))
        if series.at(i).hour in (6, 12, 18) and series.at(i).minute == 0
    ]
    axis = "".join(f'<span style="--at:{x(i):.4%}">{label}</span>' for i, label in sorted(times))
    return f"""<div class="chart-units">€/MWh</div>
<div class="plot" aria-hidden="true">
  {guides}
  <svg viewBox="0 0 100 100" preserveAspectRatio="none" focusable="false">
    {bands}{grid}<path class="price-line" d="{trace}"/>
  </svg>
  <span class="peak" style="--x:{x(peak):.4%};--y:{y(max(values) / 100):.4%}"></span>
  <div class="time-axis">{axis}</div>
</div>"""


def render(s: dict, periods: pd.DataFrame) -> str:
    day = dt.date.fromisoformat(s["date"])
    step = s["mtu_min"]
    series = curve(periods[periods.date == s["date"]], day, step)
    if series is None:
        return """<h1>Spain’s power prices</h1>
<p class="lede">A complete set of prices is needed to show the daily swing and two-hour windows.</p>
<p><a href="charts/latest.png">View the archive chart</a></p>"""

    values = series.cents
    width = 120 // step
    buy, sell, buy_sum, sell_sum = windows(values, width)
    gap = (sell_sum - buy_sum) / width / 100
    swing = (max(values) - min(values)) / 100
    norm = baseline(periods, day, step)
    comparison = ""
    baseline_note = "Typical swing is shown once at least 14 comparable days are available."
    if norm:
        typical, count = norm
        baseline_note = (
            f"Typical swing: median of {count} complete days in the prior 30 days (€{typical:,.2f}/MWh)."
        )
        if typical > 0:
            change = round((swing / typical - 1) * 100)
            comparison = (
                "about the same as usual"
                if abs(change) < 5
                else f"{abs(change)}% {'wider' if change > 0 else 'narrower'} than usual"
            )
    peak = values.index(max(values))
    trough = values.index(min(values))
    pair = (buy, sell) if gap > 0 else None
    windows_html = '<p class="no-spread">No positive spread between a two-hour window and a later one.</p>'
    if pair:
        items = []
        for cls, label, i, total in (
            ("cheap", "Cheaper two hours", buy, buy_sum),
            ("dear", "Dearer two hours", sell, sell_sum),
        ):
            items.append(
                f'<div class="window {cls}"><span>{label}</span>'
                f"<strong>{series.label(i)}–{series.label(i + width)}</strong>"
                f"<small>€{total / width / 100:,.2f}/MWh average</small></div>"
            )
        windows_html = (
            '<div class="windows">' + "".join(items) + "</div>"
            f'<p class="gross"><strong>€{gap:,.2f}/MWh</strong> between those windows, '
            "before losses and costs.</p>"
        )
    badge = f'<span class="comparison">{comparison}</span>' if comparison else ""
    peak_time = series.label(peak)
    if pair and not sell <= peak < sell + width:
        explanation = (
            f"The price peaked at {peak_time}, but the best two-hour selling window started "
            f"at {series.label(sell)}."
        )
    elif pair:
        explanation = "The highest price fell inside the best two-hour selling window."
    else:
        explanation = "The daily swing measures the difference between the lowest and highest prices."
    return f"""
<h1>Prices swung <span>€{swing:,.2f}<small>/MWh</small></span></h1>
<div class="hero-caption">{badge}<p class="lede">{explanation}</p></div>
<figure class="brief-chart" aria-labelledby="curve-title" aria-describedby="range-description">
  <div class="chart-head"><h2 id="curve-title">How prices moved</h2><span>Madrid time</span></div>
  {_chart(series, pair)}
  <figcaption id="range-description">
    Low €{min(values) / 100:,.2f} at {series.label(trough)}
    <span aria-hidden="true">·</span> Peak €{max(values) / 100:,.2f} at {peak_time}
  </figcaption>
  {windows_html}
</figure>
<p class="baseline">{baseline_note}</p>"""
