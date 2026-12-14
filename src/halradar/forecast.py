"""Short-horizon (1-4 week) price forecasts and a rolling-origin backtest.

Models
------
* ``naive``: next weeks' price = this week's price (random walk). Hard to beat
  for prices and the honest baseline.
* ``seasonal_naive``: this week's price times the change seen over the same
  weeks last year.
* ``gbm``: one global gradient-boosting model over all products, trained on
  log-price changes. Features: recent returns, volatility, distance from the
  recent mean, last year's change over the same weeks, and a week-of-year
  seasonal profile estimated only from data available at the forecast origin.
  Quantile loss gives the median forecast and an 80% interval (q10-q90).

Everything is computed in log space; metrics are reported on prices (TL).
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

HORIZONS = (1, 2, 3, 4)
QUANTILES = (0.1, 0.5, 0.9)
FEATURES = [
    "h",
    "r1",
    "r2",
    "r4",
    "r8",
    "r13",
    "r26",
    "vol13",
    "dev13",
    "ly_change",
    "ly2_change",
    "seas_change",
    "seas_level",
    "cat",
]
TRAIN_YEARS = 8
MAX_GAP_WEEKS = 3


def regular_grid(weekly: pd.DataFrame, products: list[str]) -> pd.DataFrame:
    """Weekly grid per product; short gaps interpolated in log space, longer
    gaps left missing (the product is out of season)."""
    out = []
    for name, g in weekly[weekly["canonical"].isin(products)].groupby("canonical"):
        g = g.sort_values("week").set_index("week")
        lp = g["log_price"].asfreq("W-MON")
        observed = lp.notna()
        lp = lp.interpolate(limit=MAX_GAP_WEEKS, limit_area="inside")
        frame = pd.DataFrame({"log_price": lp, "observed": observed})
        frame["canonical"] = name
        frame["category"] = g["category"].iloc[0]
        frame["unit"] = g["unit"].iloc[0]
        out.append(frame.reset_index())
    return pd.concat(out, ignore_index=True)


def build_features(grid: pd.DataFrame) -> pd.DataFrame:
    """One row per (product, origin week, horizon) with features and target."""
    frames = []
    cat_codes = {c: i for i, c in enumerate(sorted(grid["category"].unique()))}
    for _, g in grid.groupby("canonical"):
        g = g.sort_values("week").reset_index(drop=True)
        lp = g["log_price"]
        base = pd.DataFrame(
            {"canonical": g["canonical"], "week": g["week"], "lp": lp, "cat": g["category"].map(cat_codes)}
        )
        for k in (1, 2, 4, 8, 13, 26):
            base[f"r{k}"] = lp - lp.shift(k)
        base["vol13"] = lp.diff().rolling(13, min_periods=8).std()
        base["dev13"] = lp - lp.rolling(13, min_periods=8).mean()
        # trailing detrended level for the seasonal profile (no look-ahead)
        base["detr"] = lp - lp.shift(1).rolling(52, min_periods=40).mean()
        base["woy"] = g["week"].dt.isocalendar().week.clip(upper=52).astype(int).values
        for h in HORIZONS:
            f = base.copy()
            f["h"] = h
            f["target_week"] = f["week"] + pd.Timedelta(weeks=h)
            f["y"] = lp.shift(-h) - lp
            f["ly_change"] = lp.shift(52 - h) - lp.shift(52)
            f["ly2_change"] = lp.shift(104 - h) - lp.shift(104)
            f["target_woy"] = f["target_week"].dt.isocalendar().week.clip(upper=52).astype(int).values
            frames.append(f)
    feats = pd.concat(frames, ignore_index=True)
    return feats[feats["lp"].notna()]


def seasonal_profile(feats: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    """Week-of-year mean of the detrended level per product, using rows up to
    `cutoff` only, circularly smoothed over +-2 weeks."""
    base = feats[(feats["h"] == 1) & (feats["week"] <= cutoff)].dropna(subset=["detr"])
    base = base[base["week"] > cutoff - pd.DateOffset(years=TRAIN_YEARS)]
    prof = base.groupby(["canonical", "woy"])["detr"].mean().unstack()
    prof = prof.reindex(columns=range(1, 53))
    arr = prof.to_numpy()
    stacked = np.stack([np.roll(arr, s, axis=1) for s in (-2, -1, 0, 1, 2)])
    with warnings.catch_warnings():  # weeks with no history for a product stay NaN
        warnings.simplefilter("ignore", RuntimeWarning)
        smooth = np.nanmean(stacked, axis=0)
        smooth = smooth - np.nanmean(smooth, axis=1, keepdims=True)
    return pd.DataFrame(smooth, index=prof.index, columns=prof.columns)


def add_seasonal(feats: pd.DataFrame, profile: pd.DataFrame) -> pd.DataFrame:
    long = profile.stack().rename("s").reset_index().rename(columns={"level_1": "woy"})
    long.columns = ["canonical", "woy", "s"]
    f = feats.merge(long, on=["canonical", "woy"], how="left")
    f = f.merge(long.rename(columns={"woy": "target_woy", "s": "s_target"}), on=["canonical", "target_woy"], how="left")
    f["seas_change"] = f["s_target"] - f["s"]
    f["seas_level"] = f["s"]
    return f.drop(columns=["s", "s_target"])


@dataclass
class GbmQuantiles:
    models: dict[float, HistGradientBoostingRegressor]

    @classmethod
    def fit(cls, train: pd.DataFrame, seed: int = 0) -> GbmQuantiles:
        train = train.dropna(subset=["y"])
        models = {}
        for q in QUANTILES:
            m = HistGradientBoostingRegressor(
                loss="quantile",
                quantile=q,
                max_iter=300,
                learning_rate=0.05,
                max_leaf_nodes=31,
                min_samples_leaf=40,
                l2_regularization=1.0,
                categorical_features=[FEATURES.index("cat")],
                random_state=seed,
            )
            m.fit(train[FEATURES], train["y"])
            models[q] = m
        return cls(models)

    def predict(self, x: pd.DataFrame) -> pd.DataFrame:
        preds = {f"q{int(q * 100)}": m.predict(x[FEATURES]) for q, m in self.models.items()}
        out = pd.DataFrame(preds, index=x.index)
        # enforce monotone quantiles
        out[["q10", "q50", "q90"]] = np.sort(out[["q10", "q50", "q90"]].to_numpy(), axis=1)
        return out


def _train_rows(feats: pd.DataFrame, origin: pd.Timestamp) -> pd.DataFrame:
    """Rows whose target was already observed at `origin`."""
    t = feats[(feats["target_week"] <= origin) & (feats["week"] > origin - pd.DateOffset(years=TRAIN_YEARS))]
    return t.dropna(subset=["y"])


def backtest(weekly: pd.DataFrame, products: list[str], n_origins: int = 26, step: int = 2) -> pd.DataFrame:
    """Rolling-origin evaluation. For each origin the model is refit on data
    available at that week and forecasts 1-4 weeks ahead for every product
    with an observed price at the origin and at the target week."""
    grid = regular_grid(weekly, products)
    obs = grid[["canonical", "week", "observed"]]
    feats = build_features(grid)
    last = grid["week"].max()
    origins = [last - pd.Timedelta(weeks=max(HORIZONS) + step * k) for k in range(n_origins)][::-1]
    results = []
    for origin in origins:
        profile = seasonal_profile(feats, origin)
        f = add_seasonal(feats, profile)
        model = GbmQuantiles.fit(_train_rows(f, origin))
        test = f[(f["week"] == origin)].dropna(subset=["y"])
        test = test.merge(obs.rename(columns={"week": "target_week"}), on=["canonical", "target_week"])
        test = test[test["observed"]]
        if test.empty:
            continue
        pred = model.predict(test)
        actual = np.exp(test["lp"] + test["y"])
        last_price = np.exp(test["lp"])
        sn = test["ly_change"].fillna(0.0)
        results.append(
            pd.DataFrame(
                {
                    "origin": origin,
                    "canonical": test["canonical"].values,
                    "h": test["h"].values,
                    "actual": actual.values,
                    "naive": last_price.values,
                    "seasonal_naive": (last_price * np.exp(sn)).values,
                    "gbm": (last_price * np.exp(pred["q50"])).values,
                    "gbm_lo": (last_price * np.exp(pred["q10"])).values,
                    "gbm_hi": (last_price * np.exp(pred["q90"])).values,
                }
            )
        )
    return pd.concat(results, ignore_index=True)


def score(bt: pd.DataFrame, models: tuple[str, ...] = ("naive", "seasonal_naive", "gbm")) -> pd.DataFrame:
    rows = []
    for h, g in bt.groupby("h"):
        for m in models:
            err = g[m] - g["actual"]
            rows.append(
                {
                    "h": int(h),
                    "model": m,
                    "n": len(g),
                    "mape": float((err.abs() / g["actual"]).mean() * 100),
                    "mae": float(err.abs().mean()),
                    "median_ape": float((err.abs() / g["actual"]).median() * 100),
                }
            )
        cov = ((g["actual"] >= g["gbm_lo"]) & (g["actual"] <= g["gbm_hi"])).mean()
        rows[-1]["coverage80"] = float(cov * 100)
    return pd.DataFrame(rows)


def forecast_latest(weekly: pd.DataFrame, products: list[str], origin: pd.Timestamp) -> pd.DataFrame:
    """Fit on all data up to `origin` and forecast 1-4 weeks ahead."""
    grid = regular_grid(weekly, products)
    grid = grid[grid["week"] <= origin]
    feats = add_seasonal(build_features(grid), seasonal_profile(build_features(grid), origin))
    model = GbmQuantiles.fit(_train_rows(feats, origin))
    x = feats[(feats["week"] == origin)]
    x = x[x["canonical"].isin(grid.loc[(grid["week"] == origin) & grid["observed"], "canonical"])]
    pred = model.predict(x)
    p0 = np.exp(x["lp"])
    return pd.DataFrame(
        {
            "canonical": x["canonical"].values,
            "origin": origin,
            "h": x["h"].values,
            "target_week": x["target_week"].values,
            "last_price": p0.round(2).values,
            "forecast": (p0 * np.exp(pred["q50"])).round(2).values,
            "lo": (p0 * np.exp(pred["q10"])).round(2).values,
            "hi": (p0 * np.exp(pred["q90"])).round(2).values,
        }
    )
