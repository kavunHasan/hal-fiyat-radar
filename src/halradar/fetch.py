"""Fetch İBB hal prices into data/.

python -m halradar.fetch backfill        # full history, one request per product
python -m halradar.fetch daily --days 14 # recent days, safe to run repeatedly
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from .api import HalApi
from .store import products_from_api, rows_from_api, upsert_prices, upsert_products

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def refresh_reference(api: HalApi, data_dir: Path) -> None:
    ref = {
        "markets": api.markets(),
        "categories": api.categories(),
        "measure_types": api.measure_types(),
    }
    path = data_dir / "reference.json"
    text = json.dumps(ref, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def backfill(api: HalApi, data_dir: Path, since: str | None = None, pause: float = 0.3) -> dict:
    refresh_reference(api, data_dir)
    types = api.product_types()
    upsert_products(data_dir / "products.csv", products_from_api(types))
    ids = sorted({t["TabelaGId"] for t in types if t.get("TabelaGId")})
    frames = []
    for i, pid in enumerate(ids, 1):
        results = api.prices_by_product(pid)
        rows = rows_from_api(results)
        if since:
            rows = rows[rows["date"] >= since]
        frames.append(rows)
        if results:  # the price records carry the unit id
            upsert_products(data_dir / "products.csv", products_from_api(results[:1]))
        print(f"[{i}/{len(ids)}] {pid}: {len(rows)} rows", flush=True)
        time.sleep(pause)
    all_rows = pd.concat(frames) if frames else rows_from_api([])
    changes = upsert_prices(data_dir / "raw", all_rows)
    return {"products": len(ids), "rows": len(all_rows), "changed_by_month": changes}


def daily(api: HalApi, data_dir: Path, days: int = 14, today: date | None = None) -> dict:
    """Re-pull the last `days` days. Upserts make this idempotent and let
    late corrections from the source flow in."""
    today = today or datetime.now(timezone(timedelta(hours=3))).date()
    frames, product_frames = [], []
    for k in range(days):
        day = today - timedelta(days=k)
        results = api.prices_by_day(day)
        frames.append(rows_from_api(results))
        product_frames.append(products_from_api(results))
    new_products = upsert_products(data_dir / "products.csv", pd.concat(product_frames))
    rows = pd.concat(frames)
    changes = upsert_prices(data_dir / "raw", rows)
    return {"days": days, "rows": len(rows), "new_products": new_products, "changed_by_month": changes}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backfill")
    b.add_argument("--since", default=None, help="drop rows before this ISO date")
    d = sub.add_parser("daily")
    d.add_argument("--days", type=int, default=14)
    p.add_argument("--data-dir", type=Path, default=DATA_DIR)
    args = p.parse_args(argv)
    api = HalApi()
    args.data_dir.mkdir(parents=True, exist_ok=True)
    if args.cmd == "backfill":
        out = backfill(api, args.data_dir, since=args.since)
    else:
        out = daily(api, args.data_dir, days=args.days)
    print(json.dumps(out, default=str))


if __name__ == "__main__":
    main()
