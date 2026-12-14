"""Structured weekly facts. Every number that may appear in the summary text is
computed here, in code, and stored together with its Turkish display form."""

from __future__ import annotations

import pandas as pd

TR_MONTHS = [
    "Ocak",
    "Şubat",
    "Mart",
    "Nisan",
    "Mayıs",
    "Haziran",
    "Temmuz",
    "Ağustos",
    "Eylül",
    "Ekim",
    "Kasım",
    "Aralık",
]


def tr_num(x: float, decimals: int = 1) -> str:
    """Turkish number format: 1.234,5"""
    s = f"{abs(x):,.{decimals}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if decimals and s.endswith("," + "0" * decimals) and abs(x) >= 100:
        s = s[: -(decimals + 1)]
    return ("-" if x < 0 else "") + s


def tr_pct(x: float) -> str:
    return f"%{tr_num(abs(x), 1)}"


def tr_money(x: float) -> str:
    return f"{tr_num(x, 2)} TL"


def week_label(week_start: pd.Timestamp) -> str:
    end = week_start + pd.Timedelta(days=6)
    if week_start.month == end.month:
        return f"{week_start.day}-{end.day} {TR_MONTHS[end.month - 1]} {end.year}"
    if week_start.year == end.year:
        return f"{week_start.day} {TR_MONTHS[week_start.month - 1]}-{end.day} {TR_MONTHS[end.month - 1]} {end.year}"
    return (
        f"{week_start.day} {TR_MONTHS[week_start.month - 1]} {week_start.year}-"
        f"{end.day} {TR_MONTHS[end.month - 1]} {end.year}"
    )


def _mover(row: pd.Series) -> dict:
    return {
        "urun": row["canonical"],
        "birim": row["unit"],
        "fiyat": tr_money(row["price"]),
        "onceki_fiyat": tr_money(row["prev_price"]),
        "degisim": tr_pct(row["wow_pct"]),
        "yon": "artış" if row["wow_pct"] > 0 else "düşüş",
        "_wow_pct": float(row["wow_pct"]),
    }


def build_facts(
    changes: pd.DataFrame,
    anomalies: pd.DataFrame,
    seasonal: pd.DataFrame,
    forecast: pd.DataFrame,
    scores: pd.DataFrame,
    week: pd.Timestamp,
    top_n: int = 5,
) -> dict:
    ch = changes.dropna(subset=["wow_pct"])
    up = ch[ch["wow_pct"] > 0].nlargest(top_n, "wow_pct")
    down = ch[ch["wow_pct"] < 0].nsmallest(top_n, "wow_pct")
    median_wow = float(ch["wow_pct"].median()) if len(ch) else 0.0

    an = anomalies[anomalies["week"] == week]
    anomaly_items = [
        {
            "urun": r["canonical"],
            "degisim": tr_pct(r["change_pct"]),
            "yon": "artış" if r["change_pct"] > 0 else "düşüş",
            "fiyat": tr_money(r["price"]),
        }
        for _, r in an.head(5).iterrows()
    ]

    # products whose price usually rises/falls most from this month to next month
    month = week.month
    nxt = month % 12 + 1
    s = seasonal.pivot(index="canonical", columns="month", values="index")
    seasonal_items = []
    if month in s.columns and nxt in s.columns:
        delta = ((s[nxt] / s[month] - 1) * 100).dropna()
        delta = delta[delta.index.isin(ch["canonical"])]
        for name, v in pd.concat([delta.nlargest(3), delta.nsmallest(3)]).items():
            if abs(v) >= 5:
                seasonal_items.append(
                    {
                        "urun": name,
                        "beklenen_mevsimsel_degisim": tr_pct(v),
                        "yon": "artış" if v > 0 else "düşüş",
                        "_pct": round(float(v), 1),
                    }
                )

    fc_items = []
    if not forecast.empty:
        f4 = forecast[forecast["h"] == 4].copy()
        f4["chg"] = (f4["forecast"] / f4["last_price"] - 1) * 100
        f4 = f4[f4["canonical"].isin(ch["canonical"])]
        for _, r in pd.concat([f4.nlargest(2, "chg"), f4.nsmallest(2, "chg")]).iterrows():
            fc_items.append(
                {
                    "urun": r["canonical"],
                    "ufuk_hafta": 4,
                    "tahmin": tr_money(r["forecast"]),
                    "aralik_alt": tr_money(r["lo"]),
                    "aralik_ust": tr_money(r["hi"]),
                    "beklenen_degisim": tr_pct(r["chg"]),
                    "yon": "artış" if r["chg"] > 0 else "düşüş",
                }
            )

    model_note = {}
    if not scores.empty:
        h1 = scores[scores["h"] == 1].set_index("model")
        if {"naive", "gbm"} <= set(h1.index):
            model_note = {
                "naif_mape_1_hafta": tr_pct(h1.loc["naive", "mape"]),
                "model_mape_1_hafta": tr_pct(h1.loc["gbm", "mape"]),
            }

    return {
        "hafta": week_label(week),
        "hafta_baslangic": week.date().isoformat(),
        "karsilastirilan_urun_sayisi": int(len(ch)),
        "artan_urun_sayisi": int((ch["wow_pct"] > 0).sum()),
        "dusen_urun_sayisi": int((ch["wow_pct"] < 0).sum()),
        "medyan_haftalik_degisim": tr_pct(median_wow),
        "medyan_yon": "artış" if median_wow > 0 else ("düşüş" if median_wow < 0 else "değişim yok"),
        "en_cok_artanlar": [_mover(r) for _, r in up.iterrows()],
        "en_cok_dusenler": [_mover(r) for _, r in down.iterrows()],
        "anomaliler": anomaly_items,
        "mevsimsel_beklenti": {
            "bu_ay": TR_MONTHS[month - 1],
            "gelecek_ay": TR_MONTHS[nxt - 1],
            "urunler": seasonal_items,
        },
        "tahminler": fc_items,
        "tahmin_araligi": "%80",
        "model_basarisi": model_note,
        "kaynak": "İBB Açık Veri Portalı, Hal Ürünleri ve Fiyatları Web Servisi",
    }


def public_facts(facts: dict) -> dict:
    """Strip internal helper keys (prefixed with _) before sending to an LLM."""
    if isinstance(facts, dict):
        return {k: public_facts(v) for k, v in facts.items() if not k.startswith("_")}
    if isinstance(facts, list):
        return [public_facts(v) for v in facts]
    return facts
