"""Product name normalisation and the clean daily panel.

The source has ~500 product ids with free-text names such as
"Domates (Antalya) Sera", "Biber (Sivri)İkinci" or "Elma(GoldenII.)". For
analysis we group them into canonical products ("Domates", "Biber (Sivri)",
"Elma") and keep only first-grade, domestic rows in one unit, then take the
median midpoint across varieties for each day.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import numpy as np
import pandas as pd

MARKET_PRODUCE = 2  # "Meyve - Sebze"; market 1 (fish) stopped publishing in 2022
CATEGORY_NAMES = {5: "Meyve", 6: "Sebze", 7: "İthal"}
UNIT_NAMES = {
    1: "kg",
    2: "kasa",
    3: "adet",
    4: "çift",
    5: "demet",
    6: "çuval",
    7: "sandık",
    8: "paket",
    9: "kutu",
    10: "poşet",
    11: "koli",
    13: "kap",
}
REDENOMINATION_DATE = "2005-01-01"  # 1 YTL = 1,000,000 TL

# Spelling variants seen in the source
_SPELLING = {
    "fasülye": "fasulye",
    "avakado": "avokado",
    "capia": "kapya",
    "capya": "kapya",
    "granasimit": "gransimit",
    "starking": "starkin",
    "inc.": "",
}

# Second-grade / leftover markers
_GRADE2 = re.compile(
    r"\b(ii\.?|ikinci|2\s*\.?\s*kalite|2\s*inci|çıkma|\(2\))(?=\W|$)|\(\s*2\s*\)|(?:ii|ıı)\.",
    re.IGNORECASE,
)
_GRADE1 = re.compile(r"\b(i\.|1\s*\.?\s*kalite|1\s*inci|\(1\))(?=\W|$)", re.IGNORECASE)

# Products whose variety is effectively a different product
_VARIETY_SPLIT = {
    "biber": ["sivri", "dolma", "çarli", "kapya", "kırmızı", "köy", "renkli"],
    "lahana": ["kırmızı", "brüksel", "kara", "beyaz"],
    "soğan": ["taze", "yeşil", "kuru", "kırmızı", "mor", "beyaz"],
    "sarımsak": ["taze", "yeşil", "kuru"],
    "fasulye": ["barbunya", "boncuk", "şeker", "çalı"],
    "patates": ["taze", "yeni"],
    "turp": ["kırmızı", "japon", "şalgam"],
}
_VARIETY_ALIAS = {"mor": "kırmızı", "beyaz": "kuru", "yeşil": "taze", "yeni": "taze"}
_VARIETY_ALIAS_BY_BASE = {"lahana": {"beyaz": "beyaz"}, "biber": {"köy": "köy"}}

_RENAME_BASE = {"salatalık": "Salatalık", "göbek": "Göbek Salata", "marul": "Marul", "kıvırcık": "Kıvırcık"}


@dataclass(frozen=True)
class ParsedName:
    canonical: str
    grade: int  # 1 = first grade / unspecified, 2 = second grade or leftovers
    raw: str


def _lower_tr(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def _title_tr(s: str) -> str:
    return " ".join(w[:1].replace("i", "İ").replace("ı", "I").upper() + w[1:] for w in s.split())


def parse_name(name: str) -> ParsedName:
    raw = " ".join(unicodedata.normalize("NFC", str(name)).split())
    low = _lower_tr(raw)
    for k, v in _SPELLING.items():
        low = low.replace(k, v)
    grade = 2 if _GRADE2.search(low) else 1
    low = _GRADE2.sub(" ", low)
    low = _GRADE1.sub(" ", low)
    # Acur is filed under both "Salatalık(Acur)" and "Acur"
    if "acur" in low:
        return ParsedName("Acur", grade, raw)
    base = re.split(r"[(\d]", low, maxsplit=1)[0].strip(" .-")
    base_word = base.split()[0] if base else low.strip()
    if base_word == "salihli":
        return ParsedName("Kiraz", grade, raw)
    if base_word in ("göbek",):
        return ParsedName("Göbek Salata", grade, raw)
    if base_word in (
        "hindistan",
        "trabzon",
        "yer",
        "kuzu",
        "yaban",
        "asma",
        "akdeniz",
        "boncuk",
        "pitahaya",
        "norveç",
        "dökme",
        "iri",
        "kültür",
        "ithal",
    ):
        canonical = _title_tr(base) if base else _title_tr(low)
        return ParsedName(canonical, grade, raw)
    if base_word in _VARIETY_SPLIT:
        for var in _VARIETY_SPLIT[base_word]:
            if re.search(rf"(?<!\w){var}", low):
                alias = _VARIETY_ALIAS_BY_BASE.get(base_word, {}).get(var, _VARIETY_ALIAS.get(var, var))
                if base_word == "soğan" and alias == "kuru":
                    return ParsedName("Soğan (Kuru)", grade, raw)
                return ParsedName(f"{_title_tr(base_word)} ({_title_tr(alias)})", grade, raw)
        if base_word == "soğan":
            return ParsedName("Soğan (Kuru)", grade, raw)
    return ParsedName(_RENAME_BASE.get(base_word, _title_tr(base_word)), grade, raw)


def product_map(products: pd.DataFrame) -> pd.DataFrame:
    """Add canonical name, grade, category and unit label to the product table."""
    out = products.copy()
    parsed = out["name"].map(parse_name)
    out["canonical"] = [p.canonical for p in parsed]
    out["grade"] = [p.grade for p in parsed]
    out["category"] = out["category_id"].map(CATEGORY_NAMES).fillna("Diğer")
    # imported products are tracked as their own series
    imported = out["category_id"] == 7
    out.loc[imported, "canonical"] = "İthal " + out.loc[imported, "canonical"]
    return out


def clean_rows(raw: pd.DataFrame, products: pd.DataFrame) -> pd.DataFrame:
    """Join raw rows with the product map and fix units, zeros and redenomination."""
    pm = product_map(products)[["product_id", "name", "canonical", "grade", "category", "market_id"]]
    df = raw.merge(pm, on="product_id", how="inner")
    df = df[df["market_id"] == MARKET_PRODUCE]
    df["date"] = pd.to_datetime(df["date"])
    old = df["date"] < pd.Timestamp(REDENOMINATION_DATE)
    for col in ("min_price", "max_price"):
        df.loc[old, col] = df.loc[old, col] / 1_000_000
    df = df[(df["min_price"] > 0) & (df["max_price"] > 0)]
    # occasionally min/max are swapped
    lo = df[["min_price", "max_price"]].min(axis=1)
    hi = df[["min_price", "max_price"]].max(axis=1)
    df = df.assign(min_price=lo, max_price=hi)
    # drop absurd spreads (typos like 4 vs 400)
    df = df[df["max_price"] <= df["min_price"] * 6]
    df["mid"] = (df["min_price"] + df["max_price"]) / 2
    df["unit"] = df["unit_id"].map(UNIT_NAMES).fillna("birim")
    return df


def daily_panel(clean: pd.DataFrame) -> pd.DataFrame:
    """One price per (canonical product, day): median midpoint of first-grade
    varieties in the product's dominant unit."""
    first = clean[clean["grade"] == 1]
    # dominant unit per canonical product over the last 3 years
    recent = first[first["date"] >= first["date"].max() - pd.Timedelta(days=3 * 365)]
    unit = recent.groupby(["canonical", "unit"]).size().reset_index(name="n")
    unit = unit.sort_values(["canonical", "n"], ascending=[True, False]).drop_duplicates("canonical")
    first = first.merge(unit[["canonical", "unit"]], on=["canonical", "unit"], how="inner")
    panel = (
        first.groupby(["canonical", "category", "unit", "date"])
        .agg(
            price=("mid", "median"),
            low=("min_price", "min"),
            high=("max_price", "max"),
            n_varieties=("product_id", "nunique"),
        )
        .reset_index()
    )
    panel["price"] = panel["price"].round(2)
    return panel


def weekly_panel(daily: pd.DataFrame) -> pd.DataFrame:
    """Weekly (Mon-Sun, labelled by Monday) mean price per product."""
    d = daily.copy()
    d["week"] = d["date"].dt.to_period("W-SUN").dt.start_time
    w = (
        d.groupby(["canonical", "category", "unit", "week"])
        .agg(price=("price", "mean"), days=("price", "size"))
        .reset_index()
    )
    w["log_price"] = np.log(w["price"])
    return w
