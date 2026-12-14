import pandas as pd
import pytest

from halradar.normalize import clean_rows, daily_panel, parse_name, weekly_panel


@pytest.mark.parametrize(
    "raw,canonical,grade",
    [
        ("Domates (Antalya) Sera", "Domates", 1),
        ("Domates (Çıkma)", "Domates", 2),
        ("Biber (Sivri)İkinci", "Biber (Sivri)", 2),
        ("Biber (Capia) Sera", "Biber (Kapya)", 1),
        ("Elma(GoldenII.)", "Elma", 2),
        ("Elma (Amasya)", "Elma", 1),
        ("Fasülye (Çalı)", "Fasulye (Çalı)", 1),
        ("Salatalık(Acur)", "Acur", 1),
        ("Soğan Kuru II.", "Soğan (Kuru)", 2),
        ("Soğan(mor)", "Soğan (Kırmızı)", 1),
        ("Soğan (Yeşil)", "Soğan (Taze)", 1),
        ("Patates (2.kalite)", "Patates", 2),
        ("Karpuz (1 inci)", "Karpuz", 1),
        (" Ayva ( İkinci )", "Ayva", 2),
        ("Avakado", "Avokado", 1),
        ("Göbek", "Göbek Salata", 1),
        ("Trabzon Hurması", "Trabzon Hurması", 1),
    ],
)
def test_parse_name(raw, canonical, grade):
    p = parse_name(raw)
    assert (p.canonical, p.grade) == (canonical, grade)


def _products():
    return pd.DataFrame(
        {
            "product_id": ["a", "b", "c", "d"],
            "name": ["Domates", "Domates (Sera)", "Domates (Çıkma)", "Ananas"],
            "category_id": [6, 6, 6, 7],
            "market_id": [2, 2, 2, 2],
            "unit_id": [1, 1, 1, 3],
        }
    )


def test_clean_and_panel():
    raw = pd.DataFrame(
        {
            "date": ["2004-12-31", "2024-01-02", "2024-01-02", "2024-01-02", "2024-01-02", "2024-01-03"],
            "product_id": ["a", "a", "b", "c", "d", "a"],
            "unit_id": [1, 1, 1, 1, 3, 1],
            "min_price": [1_000_000, 10, 30, 2, 50, 0],
            "max_price": [2_000_000, 20, 10, 4, 60, 0],
        }
    )
    clean = clean_rows(raw, _products())
    # redenomination, swapped min/max fixed, zero row dropped
    old = clean[clean["date"] == pd.Timestamp("2004-12-31")]
    assert old["mid"].iloc[0] == pytest.approx(1.5)
    swapped = clean[clean["product_id"] == "b"]
    assert swapped["min_price"].iloc[0] == 10 and swapped["max_price"].iloc[0] == 30
    assert not (clean["date"] == pd.Timestamp("2024-01-03")).any()

    daily = daily_panel(clean)
    dom = daily[(daily["canonical"] == "Domates") & (daily["date"] == pd.Timestamp("2024-01-02"))]
    # median of first-grade midpoints 15 and 20; the second-grade row is excluded
    assert dom["price"].iloc[0] == pytest.approx(17.5)
    assert dom["n_varieties"].iloc[0] == 2
    assert "İthal Ananas" in set(daily["canonical"])

    weekly = weekly_panel(daily)
    assert {"week", "price", "log_price", "days"} <= set(weekly.columns)
