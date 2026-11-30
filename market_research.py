"""Low-cost, point-in-time CoinDCX futures market microstructure archive.

Stores observed funding/mark-price fields and sampled order-book snapshots.
This is an observation archive, not a historical backfill and not a trading signal.
"""
import gzip
import json
import math
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests

PUBLIC_BASE = "https://public.coindcx.com"


def _number(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def summarize_orderbook(book, levels=10):
    """Return top-of-book spread and quote-notional depth imbalance."""
    bids = book.get("bids") if isinstance(book, dict) else None
    asks = book.get("asks") if isinstance(book, dict) else None
    if not isinstance(bids, dict) or not isinstance(asks, dict) or not bids or not asks:
        return None

    bid_rows = [(_number(p), _number(q)) for p, q in bids.items()]
    ask_rows = [(_number(p), _number(q)) for p, q in asks.items()]
    bid_rows = sorted([(p, q) for p, q in bid_rows if p and q and p > 0 and q > 0],
                      key=lambda x: x[0], reverse=True)[:levels]
    ask_rows = sorted([(p, q) for p, q in ask_rows if p and q and p > 0 and q > 0],
                      key=lambda x: x[0])[:levels]
    if not bid_rows or not ask_rows:
        return None

    best_bid, best_ask = bid_rows[0][0], ask_rows[0][0]
    if best_ask < best_bid:
        return None
    mid = (best_bid + best_ask) / 2
    bid_depth = sum(p * q for p, q in bid_rows)
    ask_depth = sum(p * q for p, q in ask_rows)
    total = bid_depth + ask_depth
    return {
        "best_bid": best_bid,
        "best_ask": best_ask,
        "mid_price": mid,
        "spread_bps": ((best_ask - best_bid) / mid * 10000) if mid else None,
        "bid_depth_quote": bid_depth,
        "ask_depth_quote": ask_depth,
        "depth_imbalance": ((bid_depth - ask_depth) / total) if total else None,
        "depth_levels": min(len(bid_rows), len(ask_rows)),
    }


def build_snapshot(pair, ticker, book, observed_at=None):
    """Build one timestamped row; absent fields stay null rather than being imputed."""
    ticker = ticker if isinstance(ticker, dict) else {}
    observed_at = observed_at or datetime.now(timezone.utc)
    ls, mp = _number(ticker.get("ls")), _number(ticker.get("mp"))
    premium = ((mp - ls) / ls) if ls and mp else None
    row = {
        "observed_at": observed_at.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "source": "coindcx_public_futures",
        "pair": pair,
        "last_price": ls,
        "mark_price": mp,
        "mark_premium_pct": premium * 100 if premium is not None else None,
        "funding_rate": _number(ticker.get("fr")),
        "effective_funding_rate": _number(ticker.get("efr")),
        "ticker_timestamp_ms": _number(ticker.get("cmRT") or ticker.get("btST")),
        "book_timestamp_ms": _number(book.get("ts")) if isinstance(book, dict) else None,
        "book": summarize_orderbook(book),
    }
    return row


def capture_market_snapshot(prices, quote_volume, archive_dir, now=None,
                            max_pairs=20, timeout=5, session=None):
    """Sample top quote-volume contracts once per scan and append a gzip JSONL archive."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    session = session or requests.Session()
    selected = sorted(
        ((pair, _number(volume) or 0.0) for pair, volume in quote_volume.items()),
        key=lambda item: item[1], reverse=True
    )[:max_pairs]
    folder = Path(archive_dir)
    folder.mkdir(parents=True, exist_ok=True)
    archive_path = folder / (now.strftime("%Y-%m-%d") + ".jsonl.gz")
    saved, books_ok, errors = 0, 0, 0

    with gzip.open(archive_path, "at", encoding="utf-8") as stream:
        for pair, qv in selected:
            ticker = prices.get(pair, {}) if isinstance(prices, dict) else {}
            book = None
            try:
                url = f"{PUBLIC_BASE}/market_data/v3/orderbook/{pair}-futures/50"
                response = session.get(url, timeout=timeout)
                if response.status_code == 200:
                    payload = response.json()
                    if isinstance(payload, dict):
                        book = payload
                else:
                    errors += 1
            except (requests.RequestException, ValueError, TypeError):
                errors += 1
            row = build_snapshot(pair, ticker, book, now)
            row["quote_volume_24h"] = qv
            if row["book"] is not None:
                books_ok += 1
            stream.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")
            saved += 1
            time.sleep(0.08)

    cutoff = now.date() - timedelta(days=30)
    removed = 0
    for path in folder.glob("*.jsonl.gz"):
        try:
            day = datetime.strptime(path.name[:10], "%Y-%m-%d").date()
            if day < cutoff:
                path.unlink()
                removed += 1
        except ValueError:
            continue

    return {
        "captured_at": now.isoformat(timespec="seconds"),
        "pairs_attempted": len(selected),
        "pairs_saved": saved,
        "orderbooks_available": books_ok,
        "request_errors": errors,
        "retention_days": 30,
        "archive_file": str(archive_path.relative_to(folder.parent)),
        "removed_expired_files": removed,
        "note": "Sampled observations only; not a complete historical order-book feed."
    }
