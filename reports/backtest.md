# Backtest report

Rolling-origin backtest, 26 forecast origins every 2 weeks from 2025-11-24 to 2026-11-09, 70 products, 6671 forecasts. The model is refit at every origin on data available at that week only. Errors are on weekly mean prices (TL per unit).

| Horizon | Naive MAPE | Seasonal-naive MAPE | GBM MAPE | Naive MAE | GBM MAE | GBM vs naive (MAPE) | 80% interval coverage |
|---|---|---|---|---|---|---|---|
| 1 wk | 9.1% | 11.2% | 8.9% | 8.78 | 8.63 | -2.7% | 72% |
| 2 wk | 13.0% | 16.1% | 12.0% | 13.48 | 12.91 | -8.2% | 73% |
| 3 wk | 17.6% | 20.4% | 15.6% | 17.21 | 16.10 | -11.4% | 69% |
| 4 wk | 20.9% | 24.1% | 17.9% | 21.91 | 20.19 | -14.2% | 69% |

At 4 weeks the model has lower MAPE than naive for 49 of 70 products.

Largest gains and losses at 4 weeks (MAPE, percentage points):

| Product | Naive | GBM | Gain |
|---|---|---|---|
| Biber (Çarli) | 47.1% | 28.8% | +18.3 |
| Biber (Sivri) | 34.9% | 19.1% | +15.8 |
| Kavun | 35.2% | 19.3% | +15.8 |
| Biber (Köy) | 38.7% | 23.2% | +15.5 |
| Patlıcan | 40.6% | 27.4% | +13.3 |
| Kıvırcık | 16.0% | 20.2% | -4.3 |
| Limon | 20.1% | 22.6% | -2.4 |
| Böğürtlen | 53.6% | 55.7% | -2.1 |
| Dereotu | 19.1% | 21.1% | -2.0 |
| Soğan (Kuru) | 11.6% | 13.5% | -1.9 |

Notes: MAPE is the mean absolute percentage error; MAE is in TL per unit and is dominated by expensive products. The naive forecast repeats the last weekly price; seasonal-naive applies last year's change over the same weeks.
