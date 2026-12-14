"""Versioned, append-friendly storage for raw price rows.

Raw rows live in one CSV per month (``data/raw/YYYY/prices_YYYY-MM.csv``) so a
daily run only touches the current month's file and git history stays small. Writes are
upserts keyed on (date, product_id) and the output is sorted and formatted
deterministically, so running the fetcher twice yields identical bytes.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pandas as pd

PRICE_COLUMNS = ["date", "product_id", "unit_id", "min_price", "max_price"]
PRODUCT_COLUMNS = ["product_id", "name", "category_id", "market_id", "unit_id"]
KEY = ["date", "product_id"]


def rows_from_api(results: Iterable[dict[str, Any]]) -> pd.DataFrame:
    """Convert API price records into raw rows (no cleaning beyond typing)."""
    records = [
        {
            "date": str(r["GuneAit"])[:10],
            "product_id": r["TabelaGId"],
            "unit_id": r.get("BirimTurId"),
            "min_price": r.get("EnDusukFiyat"),
            "max_price": r.get("EnYuksekFiyat"),
        }
        for r in results
        if r.get("TabelaGId") and r.get("GuneAit")
    ]
    df = pd.DataFrame.from_records(records, columns=PRICE_COLUMNS)
    return _typed(df)


def products_from_api(results: Iterable[dict[str, Any]]) -> pd.DataFrame:
    records = [
        {
            "product_id": r["TabelaGId"],
            "name": " ".join(str(r.get("UrunAd", "")).split()),
            "category_id": r.get("KategoriId"),
            "market_id": r.get("HalTurId"),
            "unit_id": r.get("BirimTurId"),
        }
        for r in results
        if r.get("TabelaGId")
    ]
    return pd.DataFrame.from_records(records, columns=PRODUCT_COLUMNS)


def _typed(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["date"] = df["date"].astype(str)
    df["product_id"] = df["product_id"].astype(str)
    df["unit_id"] = pd.to_numeric(df["unit_id"], errors="coerce").astype("Int64")
    for col in ("min_price", "max_price"):
        df[col] = pd.to_numeric(df[col], errors="coerce").round(4)
    return df


def month_path(raw_dir: Path, month: str) -> Path:
    return raw_dir / month[:4] / f"prices_{month}.csv"


def read_raw(raw_dir: Path) -> pd.DataFrame:
    files = sorted(raw_dir.glob("*/prices_*.csv"))
    if not files:
        return pd.DataFrame(columns=PRICE_COLUMNS)
    return _typed(pd.concat([pd.read_csv(f, dtype={"date": str, "product_id": str}) for f in files]))


def upsert_prices(raw_dir: Path, new_rows: pd.DataFrame) -> dict[str, int]:
    """Merge rows into the monthly files. Returns {"YYYY-MM": rows added or changed}."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    if new_rows.empty:
        return {}
    new_rows = _typed(new_rows).drop_duplicates(KEY, keep="last")
    changes: dict[str, int] = {}
    for month, part in new_rows.groupby(new_rows["date"].str[:7]):
        path = month_path(raw_dir, month)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            old = _typed(pd.read_csv(path, dtype={"date": str, "product_id": str}))
        else:
            old = pd.DataFrame(columns=PRICE_COLUMNS)
        merged = pd.concat([old, part]).drop_duplicates(KEY, keep="last")
        merged = merged.sort_values(KEY).reset_index(drop=True)
        before = old.sort_values(KEY).reset_index(drop=True)
        changed = _count_changes(before, merged)
        if changed or not path.exists():
            _write_csv(merged, path)
        changes[str(month)] = changed
    return changes


def _count_changes(before: pd.DataFrame, after: pd.DataFrame) -> int:
    if before.empty:
        return len(after)
    b = before.set_index(KEY)
    a = after.set_index(KEY)
    added = len(a.index.difference(b.index))
    common = a.index.intersection(b.index)
    diff = a.loc[common].fillna(-1).ne(b.loc[common].fillna(-1)).any(axis=1).sum()
    return int(added + diff)


def _write_csv(df: pd.DataFrame, path: Path) -> None:
    out = df[PRICE_COLUMNS].copy()
    for col in ("min_price", "max_price"):
        out[col] = out[col].map(lambda v: "" if pd.isna(v) else f"{v:g}")
    out.to_csv(path, index=False, lineterminator="\n")


def upsert_products(path: Path, new: pd.DataFrame) -> int:
    """Keep the latest name/category per product id. Returns number of new ids."""
    if path.exists():
        old = pd.read_csv(path, dtype={"product_id": str})
    else:
        old = pd.DataFrame(columns=PRODUCT_COLUMNS)
    new = new.dropna(subset=["product_id"])
    # product_types has no unit; keep the known unit when the new row lacks one
    merged = pd.concat([old, new])
    merged["unit_id"] = merged.groupby("product_id")["unit_id"].transform(lambda s: s.ffill().bfill())
    merged = merged.drop_duplicates("product_id", keep="last").sort_values(["market_id", "name", "product_id"])
    for col in ("category_id", "market_id", "unit_id"):
        merged[col] = pd.to_numeric(merged[col], errors="coerce").astype("Int64")
    added = len(set(merged["product_id"]) - set(old["product_id"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    merged[PRODUCT_COLUMNS].to_csv(path, index=False, lineterminator="\n")
    return added
