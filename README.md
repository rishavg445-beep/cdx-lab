# CDX Lab

CoinDCX futures market research scanner and GitHub Pages dashboard.

## Research engine

- Fetches up to 90 days of hourly CoinDCX futures OHLCV data in 30-day API windows.
- Uses a chronological walk-forward backtest: 30-day warm-up followed by six 10-day out-of-sample folds.
- Uses a separate 7-day threshold-calibration window before each test fold.
- Retrains on older, fully matured historical labels; keeps the newest seven days out of fitting for threshold calibration.
- Does not upweight outcomes from the model's own previous picks, avoiding a self-reinforcing training feedback loop.
- Reports pump-detection precision separately from simulated TP1 trading win rate and net trade returns.
- Stress-tests average net trade return under 0.6%, 1.0%, and 1.5% round-trip cost assumptions.
- Reports observed per-pair history coverage rather than assuming every listed contract has a full 90 days.
- Explicitly warns that the current-active-contract universe has survivorship bias and hourly OHLC candles cannot reveal the exact intrabar price path.
- Runs unit tests for forward-only pump labels and conservative stop/target collision handling before each scan.
- Records validation statistics, historical backtest metrics, live prediction outcomes, and model-weight changes.
- Does not place trades or require exchange trading credentials.

## Live dashboard

The dashboard is served from `docs/index.html` and reads JSON files in `docs/data/`.
It refreshes its displayed data every minute. New market results appear after a scanner run
finishes and publishes updated JSON files.

## Scheduled scanner

GitHub Actions is configured for an exact 45-minute UTC cron cadence (:00, :45, :30, :15 in a repeating 3-hour pattern), plus manual runs. GitHub may delay scheduled starts during periods of high load:

1. Open the repository's **Actions** tab.
2. Select **CDX Lab scanner**.
3. Choose **Run workflow** to start a manual scan.

The workflow installs `requirements.txt`, runs `bot.py` with `MARGIN=USDT` and
`HISTORY_DAYS=90`, then commits updated scan data, model state, prediction history, and logs
to `main`.

The scanner job has a 35-minute timeout so a normal run should finish before the next scheduled slot. If a run takes longer, the concurrency setting prevents overlapping runs.

## GitHub Actions usage

This repository is currently public. GitHub documents standard GitHub-hosted runner usage
in public repositories as free; the monthly included minutes apply to private repositories
using standard hosted runners. See
https://docs.github.com/en/actions/concepts/billing-and-usage.

## Important limitations

- The 90-day target depends on CoinDCX returning sufficient historical candles for each pair.
  Newly listed instruments naturally have shorter histories.
- The dashboard refreshes the published snapshot; it is not a WebSocket feed.
- Model scores are rankings, not guaranteed or necessarily calibrated probabilities of profit.
- Backtests are simulations and can differ from live fills due to spread, slippage, funding,
  liquidity, and market impact. Futures and small-cap assets can lose value rapidly.
- Recommendation-only: no orders are placed. This is not financial advice.
