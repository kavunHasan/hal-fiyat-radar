# hal-fiyat-radar

Daily tracker for Istanbul wholesale fruit and vegetable prices (the *hal*). It pulls the city's open price feed every day, cleans ~400 free-text product names into ~100 products, flags unusual moves, forecasts 1-4 weeks ahead, and writes a short Turkish weekly summary in which every number comes from code, not from the language model.

**Demo:** a static dashboard (Turkish UI) rebuilt by GitHub Actions every weekday and served from GitHub Pages. To view it locally, see [How to run](#how-to-run).

![Dashboard: weekly summary, price chart with forecast band](docs/dashboard.jpg)

## Problem

Wholesale prices move first and retail follows, so the hal is the earliest public signal of what tomatoes or lemons will cost next month. İstanbul Büyükşehir Belediyesi publishes these prices every day, but only as a raw feed: one row per product name per day, with names like `Domates (Antalya) Sera`, `Biber (Sivri)İkinci` or `Elma(GoldenII.)`. That is hard to read. Prices have also risen many times over in nominal terms in recent years, so a "high" price only means something against the product's own trend and season.

## How it works

```mermaid
flowchart LR
    A[İBB hal API<br/>daily prices per product id] -->|fetch.py<br/>idempotent upsert| B[data/raw/YYYY/prices_YYYY-MM.csv]
    B --> C[normalize.py<br/>name → product, grade, unit,<br/>redenomination, outliers]
    C --> D[daily & weekly panel<br/>~100 products]
    D --> E[analysis.py<br/>week-over-week, seasonality,<br/>robust z-score anomalies]
    D --> F[forecast.py<br/>naive / seasonal-naive / GBM<br/>rolling backtest]
    E & F --> G[facts.py<br/>numbers + Turkish display strings]
    G --> H[summary.py<br/>Claude → Ollama → template,<br/>number check]
    E & F & H --> I[site/data/*.json]
    I --> J[static dashboard<br/>GitHub Pages]
```

**Data.** [Hal Ürünleri ve Fiyatları Web Servisi](https://data.ibb.gov.tr/dataset/hal-urunleri-ve-fiyatlari-web-servisi) on the İBB Open Data Portal. The Swagger page on the host does not load its spec, so the endpoints in `src/halradar/api.py` (`api/HalManager/getProductPricebyDay`, `getProductPricebyProductId`, `getProductTypes`, ...) were confirmed by calling them. The backfill makes one request per product id and gets its full history; the daily job re-pulls the last 14 days and upserts, so reruns change nothing and late corrections flow in. Raw rows are stored as they come, one CSV per month, so the daily commit touches one small file.

**License.** The dataset is published under the [İBB Açık Veri Lisansı](https://data.ibb.gov.tr/license), which allows copying, redistribution, adaptation and commercial use, provided the source is attributed (with a link to the license where possible). The dashboard footer and this README do that. The code in this repo is MIT.

**Normalization.** Names are cleaned (spelling variants such as `Fasülye`, `Avakado`, `Capia`), second-grade or leftover lots (`II.`, `ikinci`, `2.kalite`, `çıkma`) are separated, and varieties are grouped under one product unless the variety is effectively a different product (`Biber (Sivri)` vs `Biber (Dolma)`, `Soğan (Kuru)` vs `Soğan (Taze)`). Imported goods become their own series (`İthal Mango`). The daily price of a product is the median midpoint `(min+max)/2` of its first-grade varieties in its dominant unit. Prices before 2005 are divided by 1,000,000 (the lira redenomination), zero rows are dropped, swapped min/max values are fixed. The fish market feed stopped in 2022, so the analysis covers the fruit-and-vegetable market only; the raw fish rows are kept.

**Analysis.** Weekly means (Monday-labelled). *Seasonality*: log price minus a centred 52-week mean (removes inflation), averaged by month over the last 8 years. *Week-over-week* and year-over-year change on the latest complete week. *Anomalies*: a weekly log-return whose robust z-score (median/MAD of the product's previous 52 weekly returns, MAD floored at 2%) is at least 3.5.

**Forecast.** Three models on weekly prices, horizons 1-4 weeks:
- `naive`: next weeks = this week (random walk)
- `seasonal_naive`: this week times last year's change over the same weeks
- `gbm`: one global `HistGradientBoostingRegressor` with quantile loss (q10, q50, q90) on log-price changes; features are recent returns, volatility, distance from the 13-week mean, last year's and the year before's change over the same weeks, and a week-of-year seasonal profile estimated only from data available at the forecast origin

The backtest is rolling-origin: 26 origins two weeks apart over the last year, the model refit at each origin on data available that week, scored only where the target week has an observed price.

**Weekly summary.** `facts.py` computes every number and stores it with its Turkish display form (`%12,4`, `45,50 TL`). The LLM receives only that JSON and is told to copy numbers verbatim. `summary.py` then extracts every number from the generated text and rejects the text if any number is not in the facts; the model gets one retry with the offending numbers listed, then the next provider is tried. Providers: Claude (`claude-opus-5-5` by default, `HALRADAR_CLAUDE_MODEL` to change) when `ANTHROPIC_API_KEY` is set, a local Ollama model (`OLLAMA_MODEL`, default `qwen2.5:7b`) when one is running, otherwise a deterministic template, so the pipeline and CI never need a key. A summary is generated once per week and stored in `data/summaries/`.

## Results

Coverage (14 Dec 2026): 1,062,687 raw rows from Jan 2000 to 11 Dec 2026 (sparse before mid-2004) across 485 product ids; 786,305 usable fruit-and-vegetable rows from 403 product ids, normalized into 105 products, of which 70 are traded regularly and have at least two years of history (the dashboard set).

Backtest (`reports/backtest.md`, 26 origins from Nov 2025 to Nov 2026, 70 products, 6,671 forecasts):

| Horizon | Naive MAPE | Seasonal-naive MAPE | GBM MAPE | GBM vs naive | 80% interval coverage |
|---|---|---|---|---|---|
| 1 week | 9.1% | 11.2% | 8.9% | -2.7% | 72% |
| 2 weeks | 13.0% | 16.1% | 12.0% | -8.2% | 73% |
| 3 weeks | 17.6% | 20.4% | 15.6% | -11.4% | 69% |
| 4 weeks | 20.9% | 24.1% | 17.9% | -14.2% | 69% |

- One week ahead, the model is barely better than repeating last week's price; the gain grows with the horizon, where seasonal turns matter more.
- At 4 weeks it beats naive on 49 of 70 products. The biggest gains are on strongly seasonal greenhouse vegetables (peppers, aubergine, melon: 13-18 points); it is slightly worse on some leafy greens, lemon and onion.
- Seasonal-naive alone is worse than naive: last year's path is too noisy to copy, but it is useful as a feature.
- The "80%" intervals cover only ~70% of outcomes: they are too narrow, and the dashboard says "%80 aralık" for the nominal level. Conformal calibration on backtest residuals is the obvious next step.

## Limitations

- Prices are wholesale min/max quotes per lot, not traded volumes or retail prices. The product price is a median across varieties, so a shift in the variety mix can move it.
- The source has gaps (some days or weeks are missing) and occasional typos; zero rows and absurd spreads are dropped, the rest is used as published.
- The name mapping is rule-based and covers the names seen so far; a new spelling becomes a new product until a rule is added (`tests/test_normalize.py` lists the cases).
- The İBB API was reachable from Turkey during development; if it blocks requests from GitHub's runners, the daily job fails loudly and the data stays as of the last run.
- Forecasts are statistical, use no weather, fuel or import data, and are not trading advice.

## How to run

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"                            # add ,llm for the Claude provider

python -m halradar.fetch daily --days 14           # update data (backfill: python -m halradar.fetch backfill)
python -m halradar.build --backtest                # analysis, backtest (~4 min), summary, site data
python -m http.server 8000 --directory site        # open http://localhost:8000

pytest -q && ruff check src tests
```

To use Claude for the summary: `pip install -e ".[llm]"` and set `ANTHROPIC_API_KEY`. In GitHub Actions, add `ANTHROPIC_API_KEY` as a repository secret; without it the workflow uses the template. To use Ollama: `ollama pull qwen2.5:7b` and run the build. Force a provider with `HALRADAR_LLM=claude|ollama|template`.

**Automation.** `.github/workflows/daily.yml` runs Monday to Saturday at 17:15 Istanbul time: fetch, rebuild (backtest on Mondays), commit `data/`, `site/data/` and `reports/`, deploy `site/` to Pages. `ci.yml` runs lint and tests on every push. Enable Pages with source "GitHub Actions" in the repository settings.
