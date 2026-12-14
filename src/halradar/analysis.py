"""Seasonality, week-over-week change and anomaly detection on the weekly panel.

Turkish food prices carry strong general inflation, so seasonality is measured
on the log price minus a centred 52-week rolling mean (the trend). The seasonal
index for a month is exp(mean detrended log price in that month), e.g. 1.25 =
typically 25% above the yearly trend.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

MIN_WEEKS_SEASONAL = 104
MAD_SCALE = 1.4826


def detrended(weekly: pd.DataFrame) -> pd.DataFrame:
    def _one(g: pd.DataFrame) -> pd.DataFrame:
        g = g.sort_values("week").set_index("week")
        full = g["log_price"].asfreq("W-MON")
        trend = full.interpolate(limit=8).rolling(52, center=True, min_periods=40).mean()
        g["trend"] = trend.reindex(g.index)
        g["detrended"] = g["log_price"] - g["trend"]
        return g.reset_index()

    return weekly.groupby("canonical", group_keys=False)[weekly.columns].apply(_one)


def seasonality(weekly: pd.DataFrame, years: int = 8) -> pd.DataFrame:
    """Monthly seasonal index per product from the last `years` years."""
    d = detrended(weekly)
    d = d[d["week"] >= d["week"].max() - pd.DateOffset(years=years)].dropna(subset=["detrended"])
    counts = d.groupby("canonical")["week"].nunique()
    keep = counts[counts >= MIN_WEEKS_SEASONAL].index
    d = d[d["canonical"].isin(keep)]
    d["month"] = d["week"].dt.month
    s = d.groupby(["canonical", "month"])["detrended"].agg(["mean", "count"]).reset_index()
    # products sold only part of the year get no index for missing months
    s = s[s["count"] >= 6]
    s["index"] = np.exp(s["mean"]).round(3)
    return s[["canonical", "month", "index", "count"]]


def weekly_changes(weekly: pd.DataFrame, as_of: pd.Timestamp | None = None) -> pd.DataFrame:
    """Latest complete week vs the previous week, per product.

    Only products with a price in both weeks are compared; the latest week must
    have at least 3 trading days so a Monday-only week does not drive movers.
    """
    w = weekly.copy()
    if as_of is None:
        as_of = latest_complete_week(w)
    cur = w[w["week"] == as_of].set_index("canonical")
    prev = w[w["week"] == as_of - pd.Timedelta(weeks=1)].set_index("canonical")
    yoy = w[w["week"] == as_of - pd.Timedelta(weeks=52)].set_index("canonical")
    common = cur.index.intersection(prev.index)
    out = pd.DataFrame(
        {
            "category": cur.loc[common, "category"],
            "unit": cur.loc[common, "unit"],
            "price": cur.loc[common, "price"].round(2),
            "prev_price": prev.loc[common, "price"].round(2),
        }
    )
    cur_p = cur.loc[common, "price"]
    out["wow_pct"] = ((cur_p / prev.loc[common, "price"] - 1) * 100).round(1)
    out["yoy_pct"] = ((cur_p / yoy["price"].reindex(common) - 1) * 100).round(1)
    out["week"] = as_of
    return out.reset_index().sort_values("wow_pct", ascending=False)


def latest_complete_week(weekly: pd.DataFrame, min_days: int = 3) -> pd.Timestamp:
    """Most recent week that has at least `min_days` trading days for most products."""
    per_week = weekly.groupby("week")["days"].median().sort_index()
    ok = per_week[per_week >= min_days]
    return ok.index.max()


def anomalies(weekly: pd.DataFrame, window: int = 52, threshold: float = 3.5, lookback_weeks: int = 12) -> pd.DataFrame:
    """Flag weekly log-returns that are extreme relative to the product's own
    recent history (robust z-score with median/MAD over the previous `window`
    weeks). Returns flagged weeks within the last `lookback_weeks`."""
    rows = []
    last_week = weekly["week"].max()
    for name, g in weekly.groupby("canonical"):
        g = g.sort_values("week").set_index("week")
        s = g["log_price"].asfreq("W-MON")
        r = s.diff()
        med = r.shift(1).rolling(window, min_periods=26).median()
        mad = (r - med).abs().shift(1).rolling(window, min_periods=26).median() * MAD_SCALE
        mad = mad.clip(lower=0.02)  # floor: a 2% weekly move is never "anomalous" on its own
        z = (r - med) / mad
        recent = z[z.index > last_week - pd.Timedelta(weeks=lookback_weeks)]
        for week, val in recent.items():
            if pd.notna(val) and abs(val) >= threshold:
                rows.append(
                    {
                        "canonical": name,
                        "category": g["category"].iloc[0],
                        "week": week,
                        "price": round(float(np.exp(s.loc[week])), 2),
                        "change_pct": round(float((np.exp(r.loc[week]) - 1) * 100), 1),
                        "z": round(float(val), 1),
                        "direction": "up" if val > 0 else "down",
                    }
                )
    out = pd.DataFrame(rows, columns=["canonical", "category", "week", "price", "change_pct", "z", "direction"])
    return out.sort_values(["week", "z"], ascending=[False, False], key=lambda c: c if c.name == "week" else c.abs())


def active_products(weekly: pd.DataFrame, min_recent_weeks: int = 6, min_history_weeks: int = 104) -> list[str]:
    """Products traded in most of the last 8 weeks and with >= 2 years history."""
    last = weekly["week"].max()
    recent = weekly[weekly["week"] > last - pd.Timedelta(weeks=8)].groupby("canonical")["week"].nunique()
    hist = weekly.groupby("canonical")["week"].nunique()
    ok = recent[recent >= min_recent_weeks].index.intersection(hist[hist >= min_history_weeks].index)
    return sorted(ok)
