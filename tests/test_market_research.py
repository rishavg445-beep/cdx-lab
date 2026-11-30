import gzip
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from market_research import build_snapshot, capture_market_snapshot, summarize_orderbook


class FakeResponse:
    status_code = 200
    def json(self):
        return {
            "ts": 1790000000000,
            "bids": {"99": "2", "98": "3"},
            "asks": {"101": "1", "102": "4"},
        }


class FakeSession:
    def get(self, url, timeout=5):
        self.url = url
        return FakeResponse()


class MarketResearchTests(unittest.TestCase):
    def test_orderbook_spread_and_depth_imbalance(self):
        result = summarize_orderbook({
            "bids": {"99": "2"},
            "asks": {"101": "1"},
        })
        self.assertAlmostEqual(result["spread_bps"], 200.0)
        self.assertGreater(result["depth_imbalance"], 0)

    def test_missing_orderbook_is_not_fabricated(self):
        self.assertIsNone(summarize_orderbook({"bids": {}, "asks": {}}))

    def test_snapshot_keeps_missing_derivatives_fields_null(self):
        row = build_snapshot("B-TEST_USDT", {"ls": "10", "mp": "10.1"}, None,
                             datetime(2026, 11, 30, tzinfo=timezone.utc))
        self.assertAlmostEqual(row["mark_premium_pct"], 1.0)
        self.assertIsNone(row["funding_rate"])
        self.assertIsNone(row["book"])

    def test_capture_writes_gzip_jsonl_and_limits_universe(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = FakeSession()
            result = capture_market_snapshot(
                {"B-A_USDT": {"ls": 10, "mp": 10.1, "fr": 0.0001},
                 "B-B_USDT": {"ls": 20, "mp": 20.1}},
                {"B-A_USDT": 1000, "B-B_USDT": 2000},
                tmp, now=datetime(2026, 11, 30, tzinfo=timezone.utc),
                max_pairs=1, session=session
            )
            self.assertEqual(result["pairs_saved"], 1)
            self.assertEqual(result["orderbooks_available"], 1)
            path = Path(tmp) / "2026-11-30.jsonl.gz"
            with gzip.open(path, "rt", encoding="utf-8") as stream:
                row = json.loads(stream.readline())
            self.assertEqual(row["pair"], "B-B_USDT")
            self.assertIn("B-B_USDT-futures/50", session.url)


if __name__ == "__main__":
    unittest.main()
