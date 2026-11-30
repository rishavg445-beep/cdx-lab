import unittest
import numpy as np
import pandas as pd

import bot


class ResearchEngineTests(unittest.TestCase):
    def test_label_uses_future_bars_not_current_bar(self):
        frame = pd.DataFrame({"h": [150.0] + [100.0] * 25, "c": [100.0] * 26})
        gains = bot.label(frame)
        self.assertAlmostEqual(float(gains.iloc[0]), 0.0)

    def test_label_detects_future_pump(self):
        highs = [100.0] * 26
        highs[1] = 130.0
        frame = pd.DataFrame({"h": highs, "c": [100.0] * 26})
        gains = bot.label(frame)
        self.assertAlmostEqual(float(gains.iloc[0]), 0.30)

    def test_same_hour_stop_and_target_uses_conservative_stop_first(self):
        high = np.array([100.0] + [100.0] * bot.H)
        low = np.array([100.0] + [100.0] * bot.H)
        high[1], low[1] = 116.0, 89.0
        close = np.full(bot.H + 1, 100.0)
        result = bot.trade({"c": close, "h": high, "l": low}, 0, 0.10)
        self.assertIsNotNone(result)
        self.assertEqual(result[1], "sl")
        self.assertLess(result[0], 0)

    def test_trade_waits_for_full_forward_horizon(self):
        close = np.full(bot.H + 1, 100.0)
        high = np.full(bot.H + 1, 100.0)
        low = np.full(bot.H + 1, 100.0)
        result = bot.trade({"c": close, "h": high, "l": low}, 1, 0.10)
        self.assertIsNone(result)

    def test_retraining_waits_until_daily_interval(self):
        now = pd.Timestamp("2026-11-30T12:00:00Z")
        model = {"fitted": True, "updated": "2026-11-29T13:00:00Z"}
        self.assertFalse(bot.retraining_due(model, now))
        model["updated"] = "2026-11-29T11:00:00Z"
        self.assertTrue(bot.retraining_due(model, now))

    def test_unfitted_model_is_due_for_training(self):
        self.assertTrue(bot.retraining_due({"fitted": False}, pd.Timestamp("2026-11-30T12:00:00Z")))


if __name__ == "__main__":
    unittest.main()
