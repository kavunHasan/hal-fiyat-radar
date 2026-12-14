"""Rebuild analysis outputs and the dashboard data.

python -m halradar.build              # analysis, forecast, summary, site data
python -m halradar.build --backtest   # also rerun the rolling backtest (slower)
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from . import analysis, forecast
from .facts import build_facts
from .normalize import clean_rows, daily_panel, weekly_panel
from .store import read_raw
from .summary import write_summary

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
SITE_DATA = ROOT / "site" / "data"
REPORTS = ROOT / "reports"
SERIES_YEARS = 6


def load_panels(data_dir: Path = DATA) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    raw = read_raw(data_dir / "raw")
    products = pd.read_csv(data_dir / "products.csv", dtype={"product_id": str})
    clean = clean_rows(raw, products)
    daily = daily_panel(clean)
    weekly = weekly_panel(daily)
    return clean, daily, weekly


def _clean(obj):
    """Replace NaN with None and numpy/pandas scalars with plain Python types."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, float | np.floating):
        return None if np.isnan(obj) else float(obj)
    if obj is pd.NaT:
        return None
    return obj


def _json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(_clean(obj), ensure_ascii=False, separators=(",", ":"), default=_default, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def _default(o):
    if isinstance(o, pd.Timestamp):
        return o.date().isoformat()
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return None if np.isnan(o) else float(o)
    raise TypeError(type(o))


def run_backtest(weekly: pd.DataFrame, products: list[str]) -> pd.DataFrame:
    bt = forecast.backtest(weekly, products)
    REPORTS.mkdir(exist_ok=True)
    bt.to_csv(REPORTS / "backtest_predictions.csv", index=False, float_format="%.4f", lineterminator="\n")
    scores = forecast.score(bt)
    scores.to_csv(REPORTS / "backtest_scores.csv", index=False, float_format="%.3f", lineterminator="\n")
    write_backtest_report(bt, scores)
    return scores


def write_backtest_report(bt: pd.DataFrame, scores: pd.DataFrame) -> None:
    piv = scores.pivot(index="h", columns="model", values=["mape", "mae"])
    cov = scores.dropna(subset=["coverage80"]).set_index("h")["coverage80"]
    lines = [
        "# Backtest report",
        "",
        f"Rolling-origin backtest, {bt['origin'].nunique()} forecast origins every 2 weeks from "
        f"{pd.Timestamp(bt['origin'].min()).date()} to {pd.Timestamp(bt['origin'].max()).date()}, "
        f"{bt['canonical'].nunique()} products, {len(bt)} forecasts. The model is refit at every origin on "
        "data available at that week only. Errors are on weekly mean prices (TL per unit).",
        "",
        "| Horizon | Naive MAPE | Seasonal-naive MAPE | GBM MAPE | Naive MAE | GBM MAE | GBM vs naive (MAPE) "
        "| 80% interval coverage |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for h in piv.index:
        n, s, g = (piv.loc[h, ("mape", m)] for m in ("naive", "seasonal_naive", "gbm"))
        lines.append(
            f"| {h} wk | {n:.1f}% | {s:.1f}% | {g:.1f}% | {piv.loc[h, ('mae', 'naive')]:.2f} | "
            f"{piv.loc[h, ('mae', 'gbm')]:.2f} | {(g / n - 1) * 100:+.1f}% | {cov.loc[h]:.0f}% |"
        )
    # per-product view at h=4: where does the model help or hurt
    b4 = bt[bt["h"] == 4].copy()
    for m in ("naive", "gbm"):
        b4[f"ape_{m}"] = (b4[m] - b4["actual"]).abs() / b4["actual"]
    per = b4.groupby("canonical")[["ape_naive", "ape_gbm"]].mean() * 100
    per["gain"] = per["ape_naive"] - per["ape_gbm"]
    wins = int((per["gain"] > 0).sum())
    lines += [
        "",
        f"At 4 weeks the model has lower MAPE than naive for {wins} of {len(per)} products.",
        "",
        "Largest gains and losses at 4 weeks (MAPE, percentage points):",
        "",
        "| Product | Naive | GBM | Gain |",
        "|---|---|---|---|",
    ]
    for name, r in pd.concat([per.nlargest(5, "gain"), per.nsmallest(5, "gain")]).iterrows():
        lines.append(f"| {name} | {r['ape_naive']:.1f}% | {r['ape_gbm']:.1f}% | {r['gain']:+.1f} |")
    lines += [
        "",
        "Notes: MAPE is the mean absolute percentage error; MAE is in TL per unit and is dominated by "
        "expensive products. The naive forecast repeats the last weekly price; seasonal-naive applies last "
        "year's change over the same weeks.",
        "",
    ]
    (REPORTS / "backtest.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def build(do_backtest: bool = False, data_dir: Path = DATA, site_data: Path = SITE_DATA) -> dict:
    clean, daily, weekly = load_panels(data_dir)
    week = analysis.latest_complete_week(weekly)
    weekly_done = weekly[weekly["week"] <= week]
    active = analysis.active_products(weekly_done)

    if do_backtest or not (REPORTS / "backtest_scores.csv").exists():
        scores = run_backtest(weekly_done, active)
    else:
        scores = pd.read_csv(REPORTS / "backtest_scores.csv")

    changes = analysis.weekly_changes(weekly_done, week)
    changes = changes[changes["canonical"].isin(active)]
    anomalies = analysis.anomalies(weekly_done)
    anomalies = anomalies[anomalies["canonical"].isin(active)]
    seasonal = analysis.seasonality(weekly_done)
    fc = forecast.forecast_latest(weekly_done, active, week)

    # weekly summary: regenerate only when the week changes (avoids daily LLM calls)
    summary_path = data_dir / "summaries" / f"{week.date().isoformat()}.json"
    if summary_path.exists():
        summary = json.loads(summary_path.read_text(encoding="utf-8", newline="\n"))
    else:
        facts = build_facts(changes, anomalies, seasonal, fc, scores, week)
        res = write_summary(facts)
        summary = {
            "week": week.date().isoformat(),
            "text": res.text,
            "provider": res.provider,
            "model": res.model,
            "attempts": res.attempts,
            "rejected": res.rejected,
            "facts": facts,
        }
        _json(summary_path, summary)

    # ---- site data
    since = week - pd.DateOffset(years=SERIES_YEARS)
    series = {}
    for name, g in weekly_done[weekly_done["canonical"].isin(active) & (weekly_done["week"] >= since)].groupby(
        "canonical"
    ):
        series[name] = {"w": [d.date().isoformat() for d in g["week"]], "p": g["price"].round(2).tolist()}
    seas = {n: dict(zip(g["month"].astype(int), g["index"], strict=True)) for n, g in seasonal.groupby("canonical")}
    fc_by = {
        n: g.sort_values("h")[["target_week", "forecast", "lo", "hi"]].to_dict("records")
        for n, g in fc.groupby("canonical")
    }
    ch_by = changes.set_index("canonical")
    products = []
    for name in active:
        g = weekly_done[weekly_done["canonical"] == name]
        last = g.iloc[-1]
        products.append(
            {
                "name": name,
                "category": last["category"],
                "unit": last["unit"],
                "last_week": last["week"],
                "price": round(float(last["price"]), 2),
                "wow": None if name not in ch_by.index else ch_by.loc[name, "wow_pct"],
                "yoy": None if name not in ch_by.index else ch_by.loc[name, "yoy_pct"],
                "seasonal": seas.get(name),
                "forecast": fc_by.get(name, []),
            }
        )
    for p in products:
        for k in ("wow", "yoy"):
            if p[k] is not None and pd.isna(p[k]):
                p[k] = None

    bt_summary = scores.to_dict("records")
    meta = {
        "built_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "week": week,
        "latest_day": daily["date"].max(),
        "first_day": clean["date"].min(),
        "raw_rows": int(len(clean)),
        "products_tracked": len(active),
        "canonical_products": int(daily["canonical"].nunique()),
        "source": "İBB Açık Veri Portalı - Hal Ürünleri ve Fiyatları Web Servisi",
        "source_url": "https://data.ibb.gov.tr/dataset/hal-urunleri-ve-fiyatlari-web-servisi",
        "license": "İBB Açık Veri Lisansı",
        "license_url": "https://data.ibb.gov.tr/license",
    }
    dashboard = {
        "meta": meta,
        "summary": {k: summary[k] for k in ("week", "text", "provider", "model")},
        "movers": changes.drop(columns=["week"]).to_dict("records"),
        "anomalies": anomalies.to_dict("records"),
        "products": products,
        "backtest": bt_summary,
    }
    _json(site_data / "dashboard.json", dashboard)
    _json(site_data / "series.json", series)
    return {"week": week.date().isoformat(), "active_products": len(active), "summary_provider": summary["provider"]}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--backtest", action="store_true")
    args = p.parse_args(argv)
    print(json.dumps(build(do_backtest=args.backtest)))


if __name__ == "__main__":
    main()
