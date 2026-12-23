"""Run gate with the ChatGPT plan: Codex 5h quota from rollout files picks the provider for a full nightly run."""
import json
import unittest
from datetime import datetime, timezone

from helpers import run, temp_root

NOW = "2026-11-04T09:00"
LAST = "2026-11-03T05:00"


def ep(s):
    return int(datetime.fromisoformat(s).timestamp())


def iso_utc(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class GateCodex(unittest.TestCase):
    def decide(self, llm=None, codex=None, claude=None, conf=None, key="", minutes=300, last=LAST, now=NOW):
        """codex/claude: (used_percent, resets_at local ISO[, snapshot time local ISO])."""
        d, root = temp_root()
        self.addCleanup(d.cleanup)
        state, home = root / ".state", root / "home"
        state.mkdir()
        state.joinpath("nightly.json").write_text(json.dumps({"last_success": ep(last)}), encoding="utf-8")
        if claude:
            snap = {"t": ep(claude[2] if len(claude) > 2 else NOW),
                    "five_hour": {"used_percentage": claude[0], "resets_at": ep(claude[1])}}
            state.joinpath("limits.jsonl").write_text(json.dumps(snap) + "\n", encoding="utf-8")
        if codex:
            day = home / ".codex" / "sessions" / "2026" / "11" / "04"
            day.mkdir(parents=True)
            t = ep(codex[2] if len(codex) > 2 else NOW)
            rows = [
                {"type": "session_meta", "timestamp": iso_utc(t - 600), "payload": {"id": "c1", "originator": "codex_cli_rs"}},
                {"type": "event_msg", "timestamp": iso_utc(t - 300), "payload": {"type": "token_count", "rate_limits": {
                    "primary": {"used_percent": 99, "window_minutes": 300, "resets_at": ep(codex[1])}}}},
                {"type": "event_msg", "timestamp": iso_utc(t), "payload": {"type": "token_count", "rate_limits": {
                    "primary": {"used_percent": codex[0], "window_minutes": minutes, "resets_at": ep(codex[1])},
                    "secondary": {"used_percent": 10, "window_minutes": 10080, "resets_at": ep(codex[1]) + 86400},
                    "plan_type": "plus"}}},
            ]
            day.joinpath("rollout-2026-11-04T08-50-00-c1.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        values = {**({"llm": llm} if llm is not None else {}), **(conf or {})}
        if values:
            root.joinpath("brain.json").write_text(json.dumps(values), encoding="utf-8")
        r = run("gate", "--dry-run", root=root, env={"BRAIN_NOW": now, "HOME": str(home), "USERPROFILE": str(home),
                                                       "BRAIN_API_KEY": key, "ANTHROPIC_API_KEY": ""})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        return r.stdout.strip()

    def test_codex_window_resets_soon_starts_full_on_codex(self):
        self.assertEqual(self.decide(llm=["codex"], codex=(40, "2026-11-04T09:30")), "start full codex")

    def test_codex_window_resets_late_waits(self):
        self.assertEqual(self.decide(llm=["codex"], codex=(40, "2026-11-04T12:00")), "skip waiting for quota")

    def test_codex_window_too_full_waits(self):
        self.assertEqual(self.decide(llm=["codex"], codex=(90, "2026-11-04T09:30")), "skip waiting for quota")

    def test_codex_max_used_from_conf(self):
        self.assertEqual(self.decide(llm=["codex"], codex=(90, "2026-11-04T09:30"), conf={"nightly_max_used": 95}),
                         "start full codex")

    def test_stale_codex_snapshot_counts_as_no_data(self):
        self.assertEqual(self.decide(llm=["codex"], codex=(40, "2026-11-04T09:30", "2026-11-04T08:30")), "start light")

    def test_codex_used_when_claude_must_wait(self):
        out = self.decide(llm=["claude", "codex"], claude=(40, "2026-11-04T12:00"), codex=(40, "2026-11-04T09:30"))
        self.assertEqual(out, "start full codex")

    def test_both_ready_follows_conf_order(self):
        both = {"claude": (40, "2026-11-04T09:30"), "codex": (40, "2026-11-04T09:30")}
        self.assertEqual(self.decide(llm=["codex", "claude"], **both), "start full codex")
        self.assertEqual(self.decide(llm=["claude", "codex"], **both), "start full claude")

    def test_default_order_considers_codex(self):
        self.assertEqual(self.decide(codex=(40, "2026-11-04T09:30")), "start full codex")

    def test_provider_not_in_llm_is_ignored(self):
        self.assertEqual(self.decide(llm=["claude"], codex=(40, "2026-11-04T09:30")), "start light")

    def test_waits_when_one_provider_has_data_but_no_room(self):
        out = self.decide(llm=["claude", "codex"], claude=(40, "2026-11-04T12:00"))
        self.assertEqual(out, "skip waiting for quota")

    # API key credit has no window to wait for: listed with a key, it is always ready.
    def test_api_with_key_starts_full_on_api(self):
        self.assertEqual(self.decide(llm=["api", "claude"], claude=(40, "2026-11-04T12:00"), key="sk-x"),
                         "start full api")

    def test_api_without_key_is_skipped(self):
        self.assertEqual(self.decide(llm=["api", "claude"], claude=(40, "2026-11-04T09:30")), "start full claude")
        self.assertEqual(self.decide(llm=["api"]), "start light")

    # ChatGPT Pro reports a weekly primary window, not a 5h one.
    def test_weekly_window_starts_in_a_quiet_hour(self):
        out = self.decide(llm=["codex"], codex=(32, "2026-11-08T01:00", "2026-11-04T03:00"), minutes=10080,
                          now="2026-11-04T03:00")
        self.assertEqual(out, "start full codex")

    def test_weekly_window_waits_outside_quiet_hours(self):
        self.assertEqual(self.decide(llm=["codex"], codex=(32, "2026-11-08T01:00"), minutes=10080), "skip waiting for quota")

    def test_weekly_window_spends_its_last_hour(self):
        self.assertEqual(self.decide(llm=["codex"], codex=(32, "2026-11-04T09:30"), minutes=10080), "start full codex")
        # 4h50m before reset is a fresh 5h window, but the end of a weekly one.
        late = dict(llm=["codex"], codex=(32, "2026-11-04T07:50", "2026-11-04T03:00"), now="2026-11-04T03:00")
        self.assertEqual(self.decide(**late, minutes=300), "skip window just started")
        self.assertEqual(self.decide(**late, minutes=10080), "start full codex")

    def test_weekly_window_keeps_five_hours_between_runs(self):
        out = self.decide(llm=["codex"], codex=(32, "2026-11-08T01:00"), minutes=10080, last="2026-11-04T06:00")
        self.assertEqual(out, "skip not due")

    # `brain limits off`: no budget and no quiet hours; only the 5h spacing and an exhausted plan stop a run.
    def test_limits_off_starts_at_any_hour_on_the_first_provider(self):
        off = {"nightly_limits": False}
        self.assertEqual(self.decide(llm=["codex"], codex=(95, "2026-11-08T01:00"), minutes=10080, conf=off), "start full codex")
        self.assertEqual(self.decide(llm=["codex"], conf=off), "start full codex")
        self.assertEqual(self.decide(llm=["codex"], conf=off, last="2026-11-04T06:00"), "skip not due")

    def test_limits_off_follows_conf_order(self):
        both = {"claude": (40, "2026-11-04T12:00"), "codex": (40, "2026-11-04T12:00"), "conf": {"nightly_limits": False}}
        self.assertEqual(self.decide(llm=["codex", "claude"], **both), "start full codex")
        self.assertEqual(self.decide(llm=["claude", "codex"], **both), "start full claude")

    def test_limits_off_uses_the_next_provider_when_the_first_is_exhausted(self):
        full, off = (100, "2026-11-08T01:00"), {"nightly_limits": False}
        self.assertEqual(self.decide(llm=["codex", "claude"], codex=full, minutes=10080, conf=off), "start full claude")
        out = self.decide(llm=["codex", "claude"], codex=full, claude=(100, "2026-11-04T12:00"), minutes=10080, conf=off)
        self.assertEqual(out, "skip waiting for quota")

    def test_limits_switch_early_in_a_five_hour_window(self):
        def out(used, on):
            return self.decide(llm=["codex"], codex=(used, "2026-11-04T07:50", "2026-11-04T03:00"),
                               now="2026-11-04T03:00", conf={"nightly_limits": on})
        self.assertEqual([out(40, True), out(40, False)], ["skip window just started", "start full codex"])
        self.assertEqual([out(100, True), out(100, False)], ["skip window just started", "skip waiting for quota"])


class LaunchProvider(unittest.TestCase):
    def test_launch_passes_provider_to_nightly(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from brainkit import gate
        with tempfile.TemporaryDirectory() as d, mock.patch.object(gate.subprocess, "Popen") as popen:
            gate.launch(Path(d) / ".state", "full", "codex")
        call = popen.call_args
        self.assertEqual(call.args[0][-2:], ["--mode", "full"])
        self.assertEqual(call.kwargs["env"]["BRAIN_PROVIDER"], "codex")


if __name__ == "__main__":
    unittest.main()
