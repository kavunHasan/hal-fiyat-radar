import pandas as pd
import pytest

from halradar.facts import build_facts, public_facts, tr_money, tr_num, tr_pct, week_label
from halradar.summary import (
    TemplateProvider,
    parse_numbers,
    unsupported_numbers,
    write_summary,
)


def test_turkish_formatting():
    assert tr_num(1234.5) == "1.234,5"
    assert tr_pct(-12.34) == "%12,3"
    assert tr_money(45.5) == "45,50 TL"
    assert week_label(pd.Timestamp("2026-12-07")) == "7-13 Aralık 2026"
    assert week_label(pd.Timestamp("2026-12-28")) == "28 Aralık 2026-3 Ocak 2027"


def test_parse_numbers():
    assert parse_numbers("Domates %12,4 arttı, 1.234,50 TL oldu; 3 ürün") == [12.4, 1234.5, 3]


@pytest.fixture
def facts():
    week = pd.Timestamp("2026-12-07")
    changes = pd.DataFrame(
        {
            "canonical": ["Domates", "Biber (Sivri)", "Limon"],
            "category": ["Sebze", "Sebze", "Meyve"],
            "unit": ["kg", "kg", "kg"],
            "price": [40.0, 55.5, 30.0],
            "prev_price": [32.0, 60.0, 30.0],
            "wow_pct": [25.0, -7.5, 0.0],
            "yoy_pct": [10.0, 5.0, None],
            "week": week,
        }
    )
    anomalies = pd.DataFrame(
        {
            "canonical": ["Domates"],
            "category": ["Sebze"],
            "week": [week],
            "price": [40.0],
            "change_pct": [25.0],
            "z": [4.2],
            "direction": ["up"],
        }
    )
    seasonal = pd.DataFrame({"canonical": ["Domates"] * 2, "month": [12, 1], "index": [1.0, 1.2], "count": [9, 9]})
    forecast = pd.DataFrame(
        {
            "canonical": ["Domates"],
            "h": [4],
            "last_price": [40.0],
            "forecast": [44.0],
            "lo": [36.0],
            "hi": [52.0],
            "target_week": [week + pd.Timedelta(weeks=4)],
            "origin": [week],
        }
    )
    scores = pd.DataFrame({"h": [1, 1], "model": ["naive", "gbm"], "mape": [8.0, 7.5]})
    return build_facts(changes, anomalies, seasonal, forecast, scores, week)


def test_facts_shape(facts):
    assert facts["karsilastirilan_urun_sayisi"] == 3
    assert facts["en_cok_artanlar"][0]["degisim"] == "%25,0"
    assert facts["mevsimsel_beklenti"]["urunler"][0]["beklenen_mevsimsel_degisim"] == "%20,0"
    assert "_wow_pct" not in str(public_facts(facts))


def test_template_passes_number_check(facts):
    text = TemplateProvider().generate(facts)
    assert unsupported_numbers(text, facts) == []
    assert "Domates" in text and "7-13 Aralık 2026" in text


def test_invented_number_is_caught(facts):
    assert unsupported_numbers("Domates %25,0 arttı ve 41,20 TL oldu.", facts) == [41.2]


class Liar:
    name, model = "liar", "fake"

    def __init__(self):
        self.calls = 0

    def available(self):
        return True

    def generate(self, facts, feedback=None):
        self.calls += 1
        return "Domates %99,9 arttı."


class Broken(Liar):
    def generate(self, facts, feedback=None):
        raise ConnectionError("down")


def test_falls_back_to_template(facts):
    liar = Liar()
    res = write_summary(facts, providers=[Broken(), liar, TemplateProvider()])
    assert res.provider == "template"
    assert liar.calls == 2  # one retry with feedback
    assert any("99.9" in r for r in res.rejected)
    assert any("error" in r for r in res.rejected)


def test_no_key_means_template(facts, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:9")
    monkeypatch.setenv("HALRADAR_LLM", "auto")
    from halradar import summary

    monkeypatch.setattr(summary, "OLLAMA_HOST", "http://127.0.0.1:9")
    res = write_summary(
        facts,
        providers=[summary.ClaudeProvider(), summary.OllamaProvider(host="http://127.0.0.1:9"), TemplateProvider()],
    )
    assert res.provider == "template"
