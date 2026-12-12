"""Codex session reader and usage analytics (seam 7). Truth: Codex rollout format seen 2026-12-06, PLAN.md analytics rules."""
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from helpers import run, temp_root

HERE = Path(__file__).resolve().parent
NOW = "2026-11-21T10:00:00"
CID = "019a0000-aaaa-7000-8000-000000000001"


def iso(hours_ago):
    t = datetime.fromisoformat(NOW) - timedelta(hours=hours_ago)
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"), t.timestamp()


def jl(*objs):
    return "".join(json.dumps(o, ensure_ascii=False) + "\n" for o in objs)


def msg(role, kind, text, ts):
    return {"timestamp": ts, "type": "response_item", "payload": {"type": "message", "role": role, "content": [{"type": kind, "text": text}]}}


def tokens(ts, inp, cached, out, five=16.0, week=15.0):
    return {"timestamp": ts, "type": "event_msg", "payload": {"type": "token_count",
            "info": {"total_token_usage": {"input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out, "total_tokens": inp + out}},
            "rate_limits": {"primary": {"used_percent": five, "window_minutes": 300}, "secondary": {"used_percent": week, "window_minutes": 10080},
                            "plan_type": "plus"}}}


class Usage(unittest.TestCase):
    def setUp(self):
        d, base = temp_root()
        self.addCleanup(d.cleanup)
        self.root, self.home = base / "brain", base / "home"
        (self.root / ".state").mkdir(parents=True)
        self.home.mkdir()
        self.conf({"name": "Ayşe", "language": "en", "analytics": True, "plans": {"claude": "pro", "codex": "plus"}})
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "BRAIN_NOW": NOW}

    def conf(self, c):
        (self.root / "brain.json").write_text(json.dumps(c), encoding="utf-8")

    def codex(self, cid=CID, originator="codex_cli_rs", source="cli", hours_ago=2):
        ts, t = iso(hours_ago)
        p = self.home / ".codex/sessions/2026/11/21" / f"rollout-2026-11-21T08-00-00-{cid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(jl(
            {"timestamp": ts, "type": "session_meta", "payload": {"id": cid, "cwd": "/work/codexproj", "originator": originator, "source": source}},
            msg("developer", "input_text", "system rules", ts),
            msg("user", "input_text", "<environment_context>\n  <cwd>/work</cwd>\n</environment_context>", ts),
            msg("user", "input_text", "Codex'e sorum var", ts),
            msg("assistant", "output_text", "Cevap burada", ts),
            tokens(ts, 1000, 400, 50),
            tokens(ts, 3000, 1000, 200)), encoding="utf-8")
        os.utime(p, (t, t))

    def claude(self, model="claude-sonnet-5-5", hours_ago=2, inp=100, out=10, cache=1000):
        ts, t = iso(hours_ago)
        p = self.home / ".claude/projects/-Users-ayse-demo" / f"s{hours_ago}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(jl({"type": "assistant", "timestamp": ts, "message": {"model": model, "usage": {
                "input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cache, "cache_creation_input_tokens": 5}}}))
        os.utime(p, (t, t))

    # Codex reader for the harvest.
    def test_sessions_reads_interactive_codex(self):
        self.codex()
        self.codex(cid="019a0000-bbbb-7000-8000-000000000002", originator="codex_exec", source="exec")
        r = run("sessions", str(self.root / "out"), "7", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        files = sorted(p.name for p in (self.root / "out").glob("*.txt"))
        self.assertEqual(files, ["2026-11-21-codexproj-019a0000.txt"])
        text = (self.root / "out" / files[0]).read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"# codexproj | 2026-11-21 | {CID}"), text)
        self.assertIn("USER: Codex'e sorum var", text)
        self.assertIn("AI: Cevap burada", text)
        self.assertNotIn("environment_context", text)
        self.assertNotIn("system rules", text)

    def test_sessions_keeps_chatgpt_work_chats(self):
        # Regression: ChatGPT Work local chats share the Codex store as originator codex_work_desktop (seen 2026-12-12).
        self.codex(originator="codex_work_desktop", source="vscode")
        run("sessions", str(self.root / "out"), "7", root=self.root, env=self.env)
        files = [p.name for p in (self.root / "out").glob("*.txt")]
        self.assertEqual(files, ["2026-11-21-codexproj-019a0000.txt"])
        text = (self.root / "out" / files[0]).read_text(encoding="utf-8")
        self.assertIn("USER: Codex'e sorum var", text)
        self.assertIn("AI: Cevap burada", text)

    def cowork(self, local, folders, title="Almanca", hours_ago=2, app="Library/Application Support/Claude"):
        ts, t = iso(hours_ago)
        base = self.home / app / "local-agent-mode-sessions/acct/org"
        sid = f"{local[-1]}0000000-cccc-4000-8000-000000000003"
        meta = {"title": title, "cliSessionId": sid, "userSelectedFolders": folders,
                "cwd": str(base / local / "outputs")}
        base.mkdir(parents=True, exist_ok=True)
        (base / f"{local}.json").write_text(json.dumps(meta), encoding="utf-8")
        p = base / local / ".claude/projects/-sessions-out" / f"{sid}.jsonl"
        p.parent.mkdir(parents=True)
        p.write_text(jl({"type": "user", "entrypoint": "local-agent", "timestamp": ts, "message": {"role": "user", "content": "Akkusativ'i anlat"}},
                        {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": [{"type": "text", "text": "Akkusativ nesnedir"}]}}),
                     encoding="utf-8")
        os.utime(p, (t, t))

    def test_sessions_reads_local_cowork_tasks(self):
        self.cowork("local_a", ["/Users/ayse/Study/GRM 201"])
        self.cowork("local_b", [], title="Serbest")
        self.cowork("local_c", ["C:\\Users\\ayse\\Ders"], app="AppData/Roaming/Claude")
        self.cowork("local_d", [], hours_ago=24 * 9)  # outside the 7-day window
        bad = self.home / "Library/Application Support/Claude/local-agent-mode-sessions/acct/org/local_0.json"
        bad.write_text("{broken", encoding="utf-8")
        r = run("sessions", str(self.root / "out"), "7", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        files = sorted(p.name for p in (self.root / "out").glob("*.txt"))
        self.assertEqual(files, ["2026-11-21-Ders-c0000000.txt", "2026-11-21-GRM-201-a0000000.txt",
                                 "2026-11-21-cowork-b0000000.txt"])
        self.assertIn("local_0.json", (self.root / "out/.unreadable").read_text(encoding="utf-8"))
        files = files[1:]
        text = (self.root / "out" / files[0]).read_text(encoding="utf-8")
        self.assertIn("USER: Akkusativ'i anlat", text)
        self.assertIn("AI: Akkusativ nesnedir", text)
        self.assertIn("# Almanca", text)
        self.assertIn("# Serbest", (self.root / "out" / files[1]).read_text(encoding="utf-8"))

    def test_promote_maps_codex_session_to_its_project(self):
        self.codex()
        (self.root / "report.md").write_text("DONE harvest: 1 items from 1 files\n\n### A\n- kind: lesson\n"
                                             "- source: 2026-11-21-codexproj-019a0000.txt (2026-11-21)\n- confidence: high\n- Fact.\n",
                                             encoding="utf-8")
        r = run("promote", "report.md", root=self.root, env=self.env)
        self.assertIn("2026-11-21-nightly-codexproj.md", r.stdout)

    # Usage facts.
    def report(self):
        r = run("usage", "--report", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_report_facts(self):
        self.codex()
        self.claude()
        self.claude(hours_ago=3, inp=200, out=20, cache=0)
        self.claude(hours_ago=24 * 9)  # outside the 7-day window
        ts, t = iso(1)
        with (self.root / ".state/limits.jsonl").open("w", encoding="utf-8") as f:
            f.write(jl({"t": t - 3600, "five_hour": {"used_percentage": 70}, "seven_day": {"used_percentage": 30}},
                       {"t": t, "five_hour": {"used_percentage": 12}, "seven_day": {"used_percentage": 35}},
                       {"t": t - 86400 * 9, "five_hour": {"used_percentage": 99}, "seven_day": {"used_percentage": 90}}))
        with (self.root / ".state/usage.jsonl").open("w", encoding="utf-8") as f:
            f.write(jl({"t": t, "source": "brain", "model": "sonnet", "input": 500, "output": 40, "cache_read": 3000}))
        facts = self.report()
        self.assertEqual(facts["window_days"], 7)
        self.assertEqual(facts["plans"], {"claude": "pro", "codex": "plus"})
        self.assertEqual(facts["agents"]["claude-code"]["tokens"]["claude-sonnet-5-5"],
                         {"input": 310, "output": 30, "cache_read": 1000})
        cx = facts["agents"]["codex"]
        self.assertEqual(cx["tokens"]["total"], {"input": 3000, "output": 200, "cache_read": 1000}, "last cumulative count per session")
        self.assertEqual(cx["limits"], {"five_hour_pct": 16.0, "week_pct": 15.0, "plan": "plus"})
        self.assertEqual(facts["claude_limits"], {"five_hour_pct_latest": 12, "five_hour_pct_max": 70, "week_pct_latest": 35})
        self.assertEqual(facts["brain_jobs"], {"calls": 1, "input": 500, "output": 40})

    def test_report_without_limit_data_says_so(self):
        self.claude()
        facts = self.report()
        self.assertIsNone(facts["claude_limits"])

    def test_no_consent_no_scan(self):
        self.conf({"name": "Ayşe", "analytics": False})
        self.claude()
        r = run("usage", "--report", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "analytics off")

    # Weekly advice: the model judges; the prompt says so and carries the plan rule.
    def test_advice_prompt(self):
        self.claude()
        log = self.root.parent / "claude.jsonl"
        env = {**self.env, "BRAIN_CLAUDE": str(HERE / "fake_claude.py"), "FAKE_CLAUDE_LOG": str(log),
               "FAKE_CLAUDE_REPLY": "- Pro fits you."}
        r = run("usage", "--advise", root=self.root, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("- Pro fits you.", r.stdout)
        prompt = json.loads(log.read_text(encoding="utf-8").splitlines()[0])["stdin"]
        self.assertIn("own judgement", prompt)
        self.assertIn("lowest paid", prompt)
        self.assertIn('"claude": "pro"', prompt, "facts are inlined")
        self.assertIn("English", prompt)


if __name__ == "__main__":
    unittest.main()
