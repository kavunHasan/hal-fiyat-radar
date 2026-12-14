from datetime import date

import pandas as pd

from halradar import fetch
from halradar.store import read_raw, rows_from_api, upsert_prices, upsert_products


def _rec(day, pid="p1", lo=10.0, hi=12.0, name="Domates"):
    return {
        "TabelaGId": pid,
        "UrunAd": name,
        "BirimTurId": 1,
        "KategoriId": 6,
        "EnDusukFiyat": lo,
        "EnYuksekFiyat": hi,
        "GuneAit": f"{day}T00:00:00",
        "HalTurId": 2,
    }


def test_upsert_is_idempotent(tmp_path):
    rows = rows_from_api([_rec("2025-12-30"), _rec("2026-01-02"), _rec("2026-01-02", "p2")])
    first = upsert_prices(tmp_path, rows)
    assert first == {"2025-12": 1, "2026-01": 2}
    snapshot = {p.name: p.read_bytes() for p in tmp_path.rglob("*.csv")}
    again = upsert_prices(tmp_path, rows)
    assert again == {"2025-12": 0, "2026-01": 0}
    assert snapshot == {p.name: p.read_bytes() for p in tmp_path.rglob("*.csv")}


def test_upsert_applies_corrections(tmp_path):
    upsert_prices(tmp_path, rows_from_api([_rec("2026-01-02")]))
    changed = upsert_prices(tmp_path, rows_from_api([_rec("2026-01-02", hi=15.0)]))
    assert changed == {"2026-01": 1}
    raw = read_raw(tmp_path)
    assert len(raw) == 1 and raw["max_price"].iloc[0] == 15.0


def test_upsert_products(tmp_path):
    path = tmp_path / "products.csv"
    added = upsert_products(
        path,
        pd.DataFrame([{"product_id": "p1", "name": " Domates ", "category_id": 6, "market_id": 2, "unit_id": None}]),
    )
    assert added == 1
    added = upsert_products(
        path, pd.DataFrame([{"product_id": "p1", "name": "Domates", "category_id": 6, "market_id": 2, "unit_id": 1}])
    )
    assert added == 0
    df = pd.read_csv(path)
    assert df["unit_id"].tolist() == [1]


class FakeApi:
    def __init__(self):
        self.calls = []

    def prices_by_day(self, day):
        self.calls.append(day)
        return [_rec(day.isoformat())]


def test_daily_fetch_twice_is_stable(tmp_path):
    api = FakeApi()
    out = fetch.daily(api, tmp_path, days=3, today=date(2026, 1, 3))
    assert out["rows"] == 3 and out["new_products"] == 1
    out2 = fetch.daily(api, tmp_path, days=3, today=date(2026, 1, 3))
    assert out2["changed_by_month"] == {"2026-01": 0} and out2["new_products"] == 0
