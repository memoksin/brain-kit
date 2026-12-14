"""Run gate (seams 3 and 8): when may the nightly job start? One capped run per 5h window, in a quiet hour or at the window's end."""
import json
import unittest
from datetime import datetime

from helpers import run, temp_root


def ep(s):
    return int(datetime.fromisoformat(s).timestamp())


class Gate(unittest.TestCase):
    def decide(self, now, last=None, limits=None, lock_age_h=None, conf=None, failed=None, quiet=None, extra=None,
               spend=()):
        d, root = temp_root()
        self.addCleanup(d.cleanup)
        (root / ".state").mkdir()
        data = {**({"last_success": ep(last)} if last else {}), **({"last_failed": ep(failed)} if failed else {}),
                **({"quiet_hours": quiet} if quiet is not None else {}), **(extra or {})}
        if data:
            (root / ".state" / "nightly.json").write_text(json.dumps(data), encoding="utf-8")
        if spend:
            (root / ".state" / "spend.jsonl").write_text("".join(
                json.dumps({"t": ep(t), "provider": "claude", "model": "haiku", "units": u, "ok": True}) + "\n"
                for t, u in spend), encoding="utf-8")
        if limits:
            five = {"used_percentage": limits[0], "resets_at": ep(limits[1])}
            snap = {"t": ep(limits[2] if len(limits) > 2 else now), "five_hour": five}
            (root / ".state" / "limits.jsonl").write_text(json.dumps({"t": 0}) + "\n" + json.dumps(snap) + "\n", encoding="utf-8")
        if lock_age_h is not None:
            lock = root / ".state" / "nightly.lock"
            lock.write_text("123", encoding="utf-8")
            t = ep(now) - lock_age_h * 3600
            import os
            os.utime(lock, (t, t))
        if conf:
            (root / "brain.json").write_text(json.dumps(conf), encoding="utf-8")
        home = str(root / "home")
        r = run("gate", "--dry-run", root=root, env={"BRAIN_NOW": now, "HOME": home, "USERPROFILE": home})
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    # Window rule: at most one run per 5h window; the old 02:00 daily rule is gone.
    def test_first_run_ever_starts(self):
        self.assertEqual(self.decide("2026-11-04T02:00"), "start light")

    def test_not_due_within_five_hours_without_limit_data(self):
        self.assertEqual(self.decide("2026-11-04T09:00", last="2026-11-04T05:00", quiet=[9]), "skip not due")

    def test_due_five_hours_later_in_a_quiet_hour(self):
        self.assertEqual(self.decide("2026-11-04T10:00", last="2026-11-04T05:00", quiet=[10]), "start light")

    def test_no_data_outside_quiet_hours_waits(self):
        self.assertEqual(self.decide("2026-11-04T15:00", last="2026-11-04T05:00", quiet=[3]),
                         "skip waiting for quiet hour")

    def test_no_data_and_20h_since_success_starts_a_slice(self):
        self.assertEqual(self.decide("2026-11-05T02:00", last="2026-11-04T05:00", quiet=[3]), "start light")

    def test_quiet_hours_default_to_the_small_hours(self):
        self.assertEqual(self.decide("2026-11-04T03:00", last="2026-11-03T22:00"), "start light")
        self.assertEqual(self.decide("2026-11-04T09:00", last="2026-11-04T03:00"), "skip waiting for quiet hour")

    def test_run_already_in_this_window_is_not_due(self):
        # The window resets at 09:45, so it started at 04:45; the 05:00 run used it.
        out = self.decide("2026-11-04T09:00", last="2026-11-04T05:00", limits=(40, "2026-11-04T09:45"))
        self.assertEqual(out, "skip not due")

    def test_run_in_the_previous_window_is_due(self):
        out = self.decide("2026-11-04T09:00", last="2026-11-04T04:00", limits=(40, "2026-11-04T09:45"))
        self.assertEqual(out, "start full claude")

    def test_a_started_run_counts_even_if_it_did_not_finish(self):
        out = self.decide("2026-11-04T09:00", last="2026-11-03T05:00", limits=(40, "2026-11-04T09:45"),
                          extra={"last_start": ep("2026-11-04T06:00")})
        self.assertEqual(out, "skip not due")

    # Never in the first hour of a window: that is when the user has just started working.
    def test_window_just_started_waits_even_in_a_quiet_hour(self):
        out = self.decide("2026-11-04T09:00", last="2026-11-03T05:00", limits=(10, "2026-11-04T13:50"), quiet=[9])
        self.assertEqual(out, "skip window just started")

    def test_quiet_hour_with_room_starts_full(self):
        out = self.decide("2026-11-04T09:00", last="2026-11-03T05:00", limits=(40, "2026-11-04T12:00"), quiet=[9])
        self.assertEqual(out, "start full claude")

    def test_late_run_does_not_burst_at_session_start(self):
        # 2026-12-14 10:38: a run 36h+ late started a full harvest while the user was working.
        out = self.decide("2026-11-05T10:38", last="2026-11-03T20:00", limits=(5, "2026-11-05T14:00"))
        self.assertEqual(out, "skip waiting for quota")

    # Weekly cap: the 5h cap alone would let the job eat a quarter of the week.
    def test_weekly_budget_spent_waits(self):
        out = self.decide("2026-11-04T09:00", last="2026-11-03T05:00", limits=(40, "2026-11-04T09:45"),
                          spend=[("2026-11-02T03:00", 10 ** 8)])
        self.assertEqual(out, "skip weekly budget")

    def test_spend_older_than_a_week_does_not_count(self):
        out = self.decide("2026-11-04T09:00", last="2026-11-03T05:00", limits=(40, "2026-11-04T09:45"),
                          spend=[("2026-10-27T03:00", 10 ** 8)])
        self.assertEqual(out, "start full claude")

    def test_cooling_down_after_failed_attempt(self):
        self.assertEqual(self.decide("2026-11-04T09:00", last="2026-11-01T05:00", failed="2026-11-04T05:00"), "skip cooling down")

    def test_starts_after_cooldown(self):
        self.assertTrue(self.decide("2026-11-04T09:00", last="2026-11-01T05:00", failed="2026-11-04T02:30").startswith("start"))

    def test_success_after_failure_resets_cooldown(self):
        self.assertEqual(self.decide("2026-11-04T09:00", last="2026-11-04T08:00", failed="2026-11-04T07:00"), "skip not due")

    # Lock: a run in progress blocks a second one; a stale lock (6h+) does not.
    def test_fresh_lock_skips(self):
        self.assertEqual(self.decide("2026-11-04T09:00", last="2026-11-03T05:00", lock_age_h=1), "skip running")

    def test_stale_lock_ignored(self):
        self.assertTrue(self.decide("2026-11-04T09:00", last="2026-11-03T05:00", lock_age_h=7).startswith("start"))

    # Quota rule: with fresh limit data, spend the 5h window that is about to reset.
    def test_window_resets_soon_with_room_starts_full(self):
        out = self.decide("2026-11-04T09:00", last="2026-11-03T05:00", limits=(40, "2026-11-04T09:45"))
        self.assertEqual(out, "start full claude")

    def test_window_resets_late_waits(self):
        out = self.decide("2026-11-04T09:00", last="2026-11-03T05:00", limits=(40, "2026-11-04T12:00"))
        self.assertEqual(out, "skip waiting for quota")

    def test_window_too_full_waits(self):
        # The job may add 3% (nightly_window_pct) only while the window stays at or under 90% (nightly_max_used).
        out = self.decide("2026-11-04T09:00", last="2026-11-03T05:00", limits=(90, "2026-11-04T09:30"))
        self.assertEqual(out, "skip waiting for quota")

    def test_max_used_from_conf(self):
        out = self.decide("2026-11-04T09:00", last="2026-11-03T05:00", limits=(90, "2026-11-04T09:30"),
                          conf={"nightly_max_used": 95})
        self.assertEqual(out, "start full claude")

    def test_stale_limit_snapshot_counts_as_no_data(self):
        # Snapshot older than 15 min: no quota data, so start light.
        out = self.decide("2026-11-04T09:00", last="2026-11-03T05:00", limits=(40, "2026-11-04T12:00", "2026-11-04T08:30"))
        self.assertEqual(out, "start light")

    def test_no_limit_data_starts_light(self):
        self.assertEqual(self.decide("2026-11-04T09:00", last="2026-11-03T05:00"), "start light")


class Launch(unittest.TestCase):
    def test_windows_nightly_has_hidden_console(self):
        # DETACHED_PROCESS left nightly without a console, so each claude/git child opened an empty window.
        import tempfile
        from pathlib import Path
        from unittest import mock
        from brainkit import gate
        fake = mock.Mock(CREATE_NO_WINDOW=0x08000000, CREATE_NEW_PROCESS_GROUP=0x200,
                         DETACHED_PROCESS=0x8, DEVNULL=-3, STDOUT=-2)
        fake_os = mock.Mock(environ={})
        fake_os.name = "nt"
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / ".state"
            with mock.patch.object(gate, "subprocess", fake), mock.patch.object(gate, "os", fake_os):
                gate.launch(state, "full")
        flags = fake.Popen.call_args.kwargs["creationflags"]
        self.assertTrue(flags & 0x08000000)
        self.assertFalse(flags & 0x8)


if __name__ == "__main__":
    unittest.main()
