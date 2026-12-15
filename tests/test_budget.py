"""Nightly spend budget: provider-neutral units, learned plan size, per-window and per-week caps."""
import json
import os
import unittest
from pathlib import Path

from brainkit import budget
from helpers import temp_root

DAY = 86400


class Budget(unittest.TestCase):
    def setUp(self):
        d, self.root = temp_root()
        self.addCleanup(d.cleanup)
        self.state = self.root / ".state"
        self.state.mkdir()
        os.environ["BRAIN_ROOT"] = str(self.root)
        self.addCleanup(os.environ.pop, "BRAIN_ROOT", None)

    def spend(self, *rows):
        with (self.state / "spend.jsonl").open("a", encoding="utf-8") as f:
            for t, u in rows:
                f.write(json.dumps({"t": t, "provider": "claude", "model": "haiku", "units": u, "ok": True}) + "\n")

    def test_units_weight_output_and_discount_cache_reads(self):
        usage = {"input_tokens": 1000, "cache_creation_input_tokens": 500, "output_tokens": 200,
                 "cache_read_input_tokens": 3000}
        self.assertEqual(budget.units(usage), 1000 + 500 + 5 * 200 + 300)

    def test_units_scale_with_the_model_price_tier(self):
        usage = {"input_tokens": 3000, "output_tokens": 600}
        self.assertEqual(budget.units(usage, "claude-sonnet-5-5"), 6000)
        self.assertEqual(budget.units(usage, "haiku"), 2000)
        self.assertEqual(budget.units(usage, "gpt-9-luna"), 2000)
        self.assertEqual(budget.units(usage, "opus"), 10000)
        self.assertEqual(budget.units(usage, "gpt-9-astra"), 10000)

    def test_units_of_empty_usage_is_zero(self):
        self.assertEqual(budget.units({}), 0)
        self.assertEqual(budget.units(None), 0)

    def test_spent_sums_rows_in_range_and_skips_bad_lines(self):
        self.spend((100, 5), (200, 7))
        with (self.state / "spend.jsonl").open("a", encoding="utf-8") as f:
            f.write("not json\n{\"t\": 250}\n")
        self.spend((300, 11))
        self.assertEqual(budget.spent(self.state, 150), 18)
        self.assertEqual(budget.spent(self.state, 0), 23)

    def test_spent_without_ledger_is_zero(self):
        self.assertEqual(budget.spent(self.state, 0), 0)

    def test_default_plan_size_without_samples(self):
        self.assertEqual(budget.units_per_pct(self.state, "claude"), budget.DEFAULT_UNITS_PER_PCT)

    def test_conf_overrides_default_plan_size(self):
        (self.root / "brain.json").write_text(json.dumps({"nightly_units_per_pct": 90000}), encoding="utf-8")
        self.assertEqual(budget.units_per_pct(self.state, "codex"), 90000)

    def test_learned_samples_win_and_use_the_median(self):
        for u, pct in ((60000, 2), (100000, 2), (300000, 3)):
            budget.learn(self.state, "claude", u, pct)
        self.assertEqual(budget.units_per_pct(self.state, "claude"), 50000)
        self.assertEqual(budget.units_per_pct(self.state, "codex"), budget.DEFAULT_UNITS_PER_PCT)

    def test_small_deltas_are_too_noisy_to_learn(self):
        budget.learn(self.state, "claude", 50000, 1)
        budget.learn(self.state, "claude", 50000, 0)
        self.assertFalse((self.state / "calibration.json").exists())

    def test_only_recent_samples_are_kept(self):
        for _ in range(budget.SAMPLES):
            budget.learn(self.state, "claude", 20000, 2)
        for _ in range(budget.SAMPLES):
            budget.learn(self.state, "claude", 80000, 2)
        self.assertEqual(budget.units_per_pct(self.state, "claude"), 40000)
        data = json.loads((self.state / "calibration.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["claude"]), budget.SAMPLES)

    def test_caps_scale_with_plan_size(self):
        window, week = budget.caps(self.root, self.state, "claude")
        self.assertEqual(window, 3 * budget.DEFAULT_UNITS_PER_PCT)
        self.assertEqual(week, int(20 * 4.5 * budget.DEFAULT_UNITS_PER_PCT))
        budget.learn(self.state, "claude", 400000, 2)  # A Max plan: the same percent buys more tokens.
        window, week = budget.caps(self.root, self.state, "claude")
        self.assertEqual(window, 3 * 200000)

    def test_caps_from_conf(self):
        (self.root / "brain.json").write_text(json.dumps(
            {"nightly_window_pct": 2, "nightly_week_pct": 6, "nightly_week_windows": 5}), encoding="utf-8")
        window, week = budget.caps(self.root, self.state, "claude")
        self.assertEqual((window, week), (2 * budget.DEFAULT_UNITS_PER_PCT, 30 * budget.DEFAULT_UNITS_PER_PCT))

    def test_week_left_counts_only_the_last_seven_days(self):
        now = 100 * DAY
        _, week = budget.caps(self.root, self.state, "claude")
        self.spend((now - 8 * DAY, week), (now - DAY, 1000))
        self.assertEqual(budget.week_left(self.root, self.state, "claude", now), week - 1000)

    def test_week_left_never_negative(self):
        now = 100 * DAY
        self.spend((now - DAY, 10 ** 9))
        self.assertEqual(budget.week_left(self.root, self.state, "claude", now), 0)


if __name__ == "__main__":
    unittest.main()
