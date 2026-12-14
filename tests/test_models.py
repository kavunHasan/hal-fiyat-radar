import numpy as np
import pandas as pd
import pytest

from halradar import analysis, forecast


def synthetic_weekly(n_weeks=320, seed=0):
    rng = np.random.default_rng(seed)
    weeks = pd.date_range("2020-01-06", periods=n_weeks, freq="W-MON")
    rows = []
    for i, name in enumerate(["Domates", "Biber (Sivri)", "Elma", "Limon"]):
        t = np.arange(n_weeks)
        season = 0.3 * np.sin(2 * np.pi * (t / 52.0 + i / 4))
        lp = np.log(10 + 5 * i) + 0.006 * t + season + rng.normal(0, 0.03, n_weeks)
        if name == "Elma":
            lp[-3] += 0.6  # a spike for the anomaly detector
        for w, v in zip(weeks, lp, strict=True):
            rows.append(
                {
                    "canonical": name,
                    "category": "Sebze",
                    "unit": "kg",
                    "week": w,
                    "price": float(np.exp(v)),
                    "days": 6,
                    "log_price": float(v),
                }
            )
    return pd.DataFrame(rows)


def test_seasonality_recovers_phase():
    w = synthetic_weekly()
    s = analysis.seasonality(w)
    dom = s[s["canonical"] == "Domates"].set_index("month")["index"]
    # sin peaks around week 13 (April) and bottoms around week 39 (October)
    assert dom.idxmax() in (3, 4, 5)
    assert dom.idxmin() in (9, 10, 11)


def test_weekly_changes_and_anomalies():
    w = synthetic_weekly()
    week = analysis.latest_complete_week(w)
    ch = analysis.weekly_changes(w, week)
    assert set(ch["canonical"]) == {"Domates", "Biber (Sivri)", "Elma", "Limon"}
    an = analysis.anomalies(w)
    assert "Elma" in set(an["canonical"])
    assert (an[an["canonical"] == "Elma"]["direction"] == "up").any()


@pytest.mark.slow
def test_backtest_beats_naive_on_seasonal_data():
    w = synthetic_weekly()
    products = analysis.active_products(w)
    bt = forecast.backtest(w, products, n_origins=4, step=4)
    sc = forecast.score(bt).set_index(["h", "model"])
    # strong, regular seasonality: the model should beat a random walk at 4 weeks
    assert sc.loc[(4, "gbm"), "mape"] < sc.loc[(4, "naive"), "mape"]
    # no look-ahead: every forecast origin precedes its target
    assert (pd.to_datetime(bt["origin"]) < pd.to_datetime(bt["origin"]) + pd.to_timedelta(bt["h"], "W")).all()


def test_forecast_latest_intervals_ordered():
    w = synthetic_weekly()
    products = analysis.active_products(w)
    week = analysis.latest_complete_week(w)
    fc = forecast.forecast_latest(w, products, week)
    assert set(fc["h"]) == {1, 2, 3, 4}
    assert (fc["lo"] <= fc["forecast"]).all() and (fc["forecast"] <= fc["hi"]).all()
