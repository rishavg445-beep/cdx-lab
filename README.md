# CDX Lab

CoinDCX futures market research scanner and GitHub Pages dashboard.

## What it does

- Scans eligible CoinDCX futures instruments using public market-data endpoints.
- Produces research-only signal and watchlist candidates.
- Stores scan output in `docs/data/` for the static dashboard.
- Tracks prediction outcomes and walk-forward backtest statistics.
- Does not place trades or require exchange trading credentials.

## Live dashboard

The dashboard is served from `docs/index.html` and reads the JSON files in `docs/data/`.
It refreshes its displayed data every minute. New market results appear after a scanner run
finishes and publishes updated JSON files.

## Scheduled scanner

GitHub Actions runs `bot.py` every 30 minutes (and can also be started manually):

1. Open the repository's **Actions** tab.
2. Select **CDX Lab scanner**.
3. Choose **Run workflow** to start a manual scan.

The workflow installs `requirements.txt`, runs the scanner with `MARGIN=USDT`, and commits
updated scan data, model state, prediction history, and logs to `main`.

If scheduled runs do not start, check that GitHub Actions are enabled for the repository and
that the workflow has permission to write repository contents.

## Important limitations

- Dashboard refresh is not a WebSocket stream. It refreshes the published scan snapshot;
  the scanner itself runs on a schedule and may take several minutes.
- A model score is a ranking/model output, not a guaranteed or necessarily calibrated
  probability of profit.
- Review the walk-forward backtest and live graded outcomes before considering any signal.
- Futures and low-liquidity assets can lose value rapidly. This project is recommendation-only
  and is not financial advice.
