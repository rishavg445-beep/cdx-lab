# CDX Lab — Research-First Upgrade Plan

**Status:** Approved direction; staged implementation  
**Repository:** `rishavg445-beep/cdx-lab`  
**Deployment:** Existing GitHub Pages + GitHub Actions (free/public-repository workflow)  
**Product rule:** No signal is promoted unless data quality, backtest evidence, costs and out-of-sample validation pass explicit gates.

## 0. Preserve and audit before changing
- Keep the existing CoinDCX research scanner, 90-day hourly data collection, 45-minute scheduled workflow, prediction ledger, walk-forward folds, market microstructure archive and existing tests.
- Treat `docs/index.html` + `docs/data/` as the production dashboard contract. Do not replace the live system with a second disconnected dashboard.
- Treat `docs/quant-terminal.html` as a prototype only; it is not the source of truth and must not publish duplicate or contradictory signals.
- Record the current data schema and run existing unit tests before backend refactors.

## 1. Product and navigation redesign
Create a compact, responsive research terminal inspired by the information hierarchy of Investing.com / Univest, without copying their branding:
1. **Overview:** market regime, feed freshness, strongest validated setups, risk alerts and model status.
2. **Markets:** Indian indices and crypto perpetual universe with search, filters and clear data-source labels.
3. **Instrument detail:** real candlestick chart, timeframe selector, strategy-specific overlays, volume, RSI and ATR; show the exact rule checks that passed/failed.
4. **Research & backtests:** per-instrument/timeframe out-of-sample metrics, equity curve, drawdown, trades, cost assumptions and benchmark comparison.
5. **Model health:** prediction ledger, matured outcomes, calibration, drift and champion/challenger status.
6. **Methodology:** strategy definitions, data provenance, limitations and versioned model manifest.

No decorative scores pretending to be probabilities. Display probability only after out-of-fold calibration and adequate sample-size checks. Otherwise show a transparent alignment/ranking score and label it accordingly.

## 2. Chart and indicator design
Use TradingView Lightweight Charts (open-source Apache 2.0) for chart rendering; it does not provide market data or built-in indicators, so our code computes indicators from validated OHLCV data.
- **Indian index preset (5m entry / 15m filter):** candles, volume, EMA 9/21, session VWAP, Supertrend (10,3), RSI 14 and ATR 14. ADX 14 and Bollinger Bands (20,2) are used only for range-regime handling.
- **Crypto perpetual preset (15m entry / 1h filter):** candles, volume, EMA 20/50, Supertrend (10,3), RSI 14, ATR 14, funding and available open-interest/taker-flow context.
- Indicator values and signal markers must use the same closed candles as the strategy engine. Missing/late feeds must disable the signal rather than silently substituting values.
- Show chart source, last candle time, exchange/venue, timeframe and data-quality state.

## 3. Strategy and prediction quality
Keep the two Indian/crypto indicator blueprints as explicit, versioned deterministic baselines. Keep the existing institutional crypto pump-research model as a separate strategy family; do not blend its pump target with intraday trend-continuation signals.
- **Indices:** exact VWAP + EMA + Supertrend + RSI trigger, ADX regime gate, next-bar execution, swing/Supertrend/ATR stop, partial exits at 1R/2R, India session blocks and force-flat rule.
- **Crypto:** 1h trend confirmation + 15m EMA/Supertrend/RSI trigger + funding crowding gate; ATR stop, partial targets and funding/fees/slippage in net returns.
- **No-trade gate:** stale/missing data, spread/depth constraints, regime mismatch, event blackout where a verified calendar exists, or negative expected value after estimated costs.
- Do not train a complex ML model before baselines and labels pass leakage checks. Research candidates: regularized LightGBM/XGBoost/logistic ensemble, regime classifier and triple-barrier competing-risk labels. Keep advanced features shadow-only until they improve out-of-sample metrics.

## 4. Data architecture and free-source constraints
- **Crypto execution-market data:** preserve CoinDCX public futures data as the local venue; use Binance USD-M public derivatives telemetry as a reference/feature source and fallback only where symbol/venue equivalence is explicit.
- Archive point-in-time funding, mark/index premium, spread, depth imbalance, OI and taker flow prospectively. Do not fabricate missing history. The existing blueprint notes that Binance OI/long-short history is rolling (roughly one month), so older observations must come from our own archive.
- **Indian indices:** use a documented/inspectable free source with timestamp and coverage checks. Yahoo Finance intraday endpoints are unofficial and short-retention; do not use them to claim a 60–90-day intraday backtest. If reliable free intraday history is unavailable, label the limitation and keep those signals in paper/shadow mode until sufficient data is collected or a legitimate public source is verified.
- Store normalized candles/features/outcomes and strategy metadata as versioned JSON/CSV/Parquet artifacts. Static Pages reads generated snapshots; it does not call private credentials or execute trading.

## 5. Backtesting and promotion gates
- Chronological purged walk-forward folds with embargo; all labels must mature before training.
- Separate training, threshold calibration and untouched out-of-sample periods.
- Simulate next-bar fills, fees, half-spread, slippage/impact and funding. Conservative same-bar stop/target ordering; no look-ahead.
- Report trade count, win rate, average net expectancy, profit factor, max drawdown, Sharpe/Sortino, exposure, turnover, calibration (Brier/ECE where probabilities exist), and regime-by-regime performance.
- Compare against buy/hold and simple indicator baselines. Include cost stress cases.
- Promote a candidate only if it beats its baseline out-of-sample, has adequate trades, positive net expectancy after stressed costs, acceptable drawdown and stable performance across folds/regimes. Otherwise publish **NO TRADE / INSUFFICIENT EVIDENCE**.
- Champion/challenger changes are versioned and reversible; no silent online self-training.

## 6. Reliability, tests and operations
- Add unit tests for indicators, closed-candle handling, timezones/session boundaries, funding units, no-look-ahead labels, fills, costs and drawdown.
- Add schema validation and stale-data checks before publishing.
- Keep the 45-minute scan cadence and concurrency guard; scheduled runs are best-effort, not guaranteed.
- Daily: mature predictions and compute drift/calibration. Weekly: train challenger only if enough matured data exists, then compare against champion.
- Publish a visible last-success timestamp, last-failure reason and feed health. Never leave an old signal looking fresh after a failed scan.

## 7. Delivery sequence
**Phase A — Audit & UI foundation:** document schemas, run tests, unify the production dashboard, responsive layout, real chart and source/freshness labels.  
**Phase B — Strategy engine:** deterministic index and crypto baselines with shared indicator implementations and exact PDF rules.  
**Phase C — Data quality & archive:** reliable free feeds, normalized history, prospective derivatives archive, missing-data handling.  
**Phase D — Institutional backtests:** purged walk-forward, realistic costs, reports and strategy promotion gates.  
**Phase E — Probabilistic models:** labels, calibration, regime context and champion/challenger; only after enough matured observations.  
**Phase F — Deployment verification:** Actions tests, scanner run, Pages artifact/deployment status, browser smoke test and stale-data checks.

## Acceptance criteria
- One canonical production dashboard; all navigation controls work on phone and desktop.
- Each chart shows real OHLCV with indicators that match the selected strategy and timeframe.
- Every signal can be traced to data timestamp, strategy version, rule checks, stop/targets and backtest evidence.
- No unsupported performance claims or uncalibrated probability labels.
- Existing scanner and prediction ledger remain operational.
- GitHub Pages URL is reported as live only after successful deployment is observed.
