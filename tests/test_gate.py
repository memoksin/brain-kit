"""Run gate (seams 3 and 8): when may the daily job start? Truth: old bin/nightly --check cases + PLAN.md scheduling rules."""
import json
import unittest
from datetime import datetime

from helpers import run, temp_root


def ep(s):
    return int(datetime.fromisoformat(s).timestamp())


class Gate(unittest.TestCase):
    def decide(self, now, last=None, limits=None, lock_age_h=None, conf=None, failed=None):
        d, root = temp_root()
        self.addCleanup(d.cleanup)
        (root / ".state").mkdir()
        if last or failed:
            data = {**({"last_success": ep(last)} if last else {}), **({"last_failed": ep(failed)} if failed else {})}
            (root / ".state" / "nightly.json").write_text(json.dumps(data), encoding="utf-8")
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

    # Day rule from the old nightly: one run per day, a day starts at 02:00 local.
    def test_first_run_ever_starts(self):
        self.assertTrue(self.decide("2026-11-04T02:00").startswith("start"))

    def test_not_due_before_0200_when_ran_yesterday_after_0200(self):
        self.assertEqual(self.decide("2026-11-04T01:59", last="2026-11-03T05:00"), "skip not due")

    def test_due_after_0200(self):
        self.assertTrue(self.decide("2026-11-04T09:00", last="2026-11-03T05:00").startswith("start"))

    def test_not_due_twice_same_day(self):
        self.assertEqual(self.decide("2026-11-04T09:00", last="2026-11-04T02:30"), "skip not due")

    def test_due_before_0200_when_last_run_was_two_days_ago(self):
        self.assertTrue(self.decide("2026-11-04T01:00", last="2026-11-02T23:00").startswith("start"))

    def test_not_due_before_0200_when_ran_after_previous_cutoff(self):
        self.assertEqual(self.decide("2026-11-04T01:00", last="2026-11-03T03:00"), "skip not due")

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
        # Default job cost estimate is 15% of a 5h window: 90 + 15 > 100.
        out = self.decide("2026-11-04T09:00", last="2026-11-03T05:00", limits=(90, "2026-11-04T09:30"))
        self.assertEqual(out, "skip waiting for quota")

    def test_job_cost_from_conf(self):
        out = self.decide("2026-11-04T09:00", last="2026-11-03T05:00", limits=(90, "2026-11-04T09:30"),
                          conf={"nightly_cost_pct": 5})
        self.assertEqual(out, "start full claude")

    def test_overdue_36h_starts_light_even_without_quota_moment(self):
        out = self.decide("2026-11-05T09:00", last="2026-11-03T20:00", limits=(40, "2026-11-05T12:00"))
        self.assertEqual(out, "start light")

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
