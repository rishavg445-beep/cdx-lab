# CDX Lab — Research-Driven Roadmap

This roadmap is based on the Gemini institutional quantitative research blueprint, reviewed against the current repository and official CoinDCX API documentation. Status labels describe implementation status, not performance claims.

## Operating decisions

- Universe: all active CoinDCX USDT perpetual instruments for which valid historical candles can be obtained.
- Prediction philosophy: balanced; rank opportunities, preserve a no-trade state, and report uncertainty.
- Scan cadence: target every 45 minutes. GitHub Actions schedules are best-effort and may be delayed or dropped.
- Retraining cadence: no more than once per 24 hours in the current engine.
- Execution: research and paper evaluation only; no order placement.

## Phase 1 — Repair publishing and freshness

**Implemented in repository**
- The scanner deploys `docs/` to GitHub Pages in the same workflow after publishing fresh JSON. This avoids relying on a second workflow being triggered by a bot-authenticated commit.
- Dashboard JSON fetches use `cache: no-store` and a cache-busting query parameter.
- Dashboard freshness is based on scan completion time, not only scan start time.
- Scheduled cron offsets are staggered away from the top of the hour.
- Workflow logs record the trigger event, scheduled cron expression, and runner start time.

**Acceptance checks**
- A successful scanner run must be followed by a successful Pages deployment in the same Actions run.
- Published `latest.json` timestamp must advance.
- The live dashboard must show the same timestamp and new scan contents.
- If a scan fails, the dashboard must explicitly label the last successful data as stale.

## Phase 2 — Universe and model stability

**Implemented in repository; validate on the next scheduled run**
- Remove the exclusion of major coins and the top-volume contracts.
- Default the liquidity floor to zero so all active USDT contracts with usable candles can enter the research universe. Liquidity remains a risk input.
- Publish active instrument count, successfully processed count, and candle-coverage percentage.
- Retrain at most once every 24 hours rather than refitting every 45-minute scan.
- Record the last model-training timestamp in the dashboard.
- Add unit tests for the retraining gate.

**Limitations**
- Contracts with unavailable, sparse, or stale candle histories remain excluded from model inference and are counted in coverage.
- The scanner has a finite time budget; coverage must be reported rather than assuming all contracts were processed.

## Phase 3 — Durable market-data archive

**Next implementation stage**
- Keep incremental hourly and shorter-interval OHLCV history.
- Archive CoinDCX futures order-book snapshots and public trade observations at a controlled cadence.
- Capture CoinDCX futures funding-rate/mark-price fields where supplied by the public ticker.
- Add Binance USD-M derivatives observations (open interest, taker buy/sell volume, long/short ratios, basis and funding) only after endpoint limits, availability, symbol mapping and GitHub runner reachability are verified.
- Record timestamps, source, symbol mapping, freshness and missing-data flags.
- Do not backfill missing derivatives history with fabricated or proxy values.

**Storage decision**
- GitHub Actions ephemeral disks are not durable. Use versioned, compact partitions or a deliberately chosen external free-tier store only after measuring repository growth and GitHub limits.
- Store raw observations separately from engineered features and predictions.

## Phase 4 — Features and labels

Build and test feature families separately:
1. Price/volume/volatility: returns, realized volatility, ATR, relative volume, compression and breakouts.
2. Derivatives: open-interest change, funding z-score, basis, taker imbalance and positioning.
3. Microstructure: order-book imbalance, spread, depth, trade-flow imbalance, CVD and liquidity gaps.
4. Market context: BTC/ETH regime, broad market returns, correlations and event calendar.

Use time-aligned, point-in-time features only. Apply triple-barrier/first-passage labels for target-before-stop outcomes and retain the existing pump label as a separate research objective.

## Phase 5 — Model comparison and honest validation

- Establish simple baselines first.
- Compare regularized logistic regression, LightGBM and XGBoost only when dependencies and CPU budgets are suitable.
- Use purged, embargoed chronological walk-forward evaluation.
- Calibrate probabilities out-of-fold; report Brier score, log loss, ECE and precision-recall metrics.
- Report net expectancy after fees, spread, slippage and funding.
- Break results down by market regime, liquidity bucket and time horizon.
- Do not promote a challenger based on training accuracy or a single favourable fold.

## Phase 6 — Learning and governance

- Log predictions for the full eligible universe, not only emitted recommendations.
- Mature each horizon before scoring its outcome.
- Monitor feature/score drift (e.g. PSI) and live calibration.
- Maintain champion and challenger model versions.
- Promote only after statistically credible out-of-sample improvement; keep rollback capability.
- Preserve counterfactual outcomes for coins not selected.

## Known limitations to keep visible

- Current-active-contract history creates survivorship bias unless delisted instruments are added to the historical universe.
- Hourly OHLC cannot reveal intrabar event order; when stop and target are both touched in one bar, use conservative stop-first assumptions or finer-grained data.
- Public order-book snapshots are point-in-time views, not a complete message-level order book.
- A score or model probability is not a guarantee of profit.
- GitHub cron is best-effort; 45-minute cadence is a target, not a hard real-time SLA.
