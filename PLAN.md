# brain-kit plan

Port of Memo's `brain` (bash + python, macOS only) to a cross-platform Claude Code plugin.

## Shape

- Plugin `brain-kit` = engine: `brainkit/` (Python 3.10+, stdlib only), prompts, `brain` skill, hooks, slash commands.
- Data repo = the user's `brain/` folder: `wiki/ raw/ inbox/ index.md log.md brain.conf`. No code.
- Optional backup: private `<user>/brain` on GitHub. Setup asks.
- One CLI: `python -m brainkit <cmd>`; each command is `brainkit/<cmd>.py` with `main(argv) -> int`. Setup installs a `brain` shim.
- Data repo is found by `BRAIN_ROOT`, else `~/.brain-kit.json` `root` (written by setup), else cwd. Settings: `brain.json` in the data repo.

## Commands (from old bin/)

sessions, nightly, promote, merge, consolidate, ingest (ingest-one), related, find (q), brief, qmd_hook, doctor, dump, recall, clip, review, skill_usage, usage (new), gate (new).
Dropped: harvest-review, plan-score, install-gate, gates.tsv. Memo-only extras stay in his data repo `bin/local/`.

## LLM calls: `brainkit/llm.py`

Exact port of cw's cheap headless call (~2.9k vs ~75k token cold start):

```
claude -p --safe-mode --settings '{"permissions":{"deny":[...]}}' --model <tier>
  --system-prompt "<short role>" --tools Read,Bash --permission-mode dontAsk
  --allowedTools <read-only list> --output-format stream-json --verbose
env: unset CLAUDECODE CLAUDE_CODE_ENTRYPOINT CLAUDE_CODE_* CLAUDE_PID CLAUDE_EFFORT
```

Model tier and effort per job come from `brain.conf`. Tests replace the executable with `BRAIN_CLAUDE` (path to a fake).

## Scheduling: no OS scheduler, spend quota that would expire

`brainkit gate` runs from the SessionStart and Stop hooks (cheap: reads `.state/` only). It starts at most one capped `brainkit nightly` run per 5h window, never in the window's first hour:

1. Budget: every LLM call goes through `llm.ask`, which logs each attempt to `.state/spend.jsonl` in Sonnet-equivalent units and refuses a call past the run cap. Cap per run = `nightly_window_pct` (3) × learned units per 1% of the window; per week = `nightly_week_pct` (10) × `nightly_week_windows` (4.5) × the same. Units per 1% are learned from the run's own spend vs. the plan's `rate_limit_event` deltas (`.state/calibration.json`).
2. Limit data present (`.state/limits.jsonl`, written by `llm.ask` from `claude -p` rate-limit events, by the statusline, or Codex rollouts): start in a quiet hour (`quiet_hours`, learned from the user's hourly activity) or when the window resets within 60 min, while `used_percentage` + 3 ≤ `nightly_max_used` (90).
3. No limit data: a light run (a third of the cap) in a quiet hour or when the last success is 20h+ old.

A run that hits its cap stops, keeps the unharvested sessions in `.patches/nightly/pending/`, and the next window picks them up. A malformed harvest report gets one small repair call, never a resend of the batch.

On Pro, setup recommends the statusline wrapper for this reason (local data, same consent text). Same code on macOS and Windows.

## Session readers

Claude Code, Droid, OpenCode (exist), Codex (new: `~/.codex/sessions/**/*.jsonl`). Project dir names on Windows look like `C--Users-x-proj`.

## Usage analytics (opt-in)

- Setup asks before enabling model-backed advice. Aggregate usage and plan details can go to the selected provider.
- `.state/usage.jsonl` (not in git): tokens per agent/model/day from session logs, plus brain's own jobs.
- 5h / weekly limit %: verified 2026-12-06, statusline stdin JSON has `rate_limits.five_hour` / `.seven_day` (`used_percentage`, `resets_at`). Plugins cannot set statusLine, so setup (after asking) points statusLine at `brainkit statusline`: it appends a throttled snapshot to `.state/limits.jsonl`, then pipes stdin to the user's previous statusline command and prints its output. No consent = no wrapper.
- Weekly report in the digest. The agent writing it MUST use its own judgement, not a fixed rule table. Facts it gets: plans per agent, usage per window, ingest failure counts.
  - Pro is the lowest paid Claude plan: never call it "too much". On the lowest plan, suggest what fits the situation (e.g. spend free headroom on a smarter ingest model, or trim jobs if near the limit).
  - Higher plans: may say the plan is too big or too small; across several subscriptions, say which ones are under- or over-used.
  - Changes happen only after the user says yes.

## Slash commands

- `/brain-kit:setup`: agent asks with AskUserQuestion, then runs `brainkit setup --answers <json>`. Asks: name, digest language, folder, GitHub backup y/n, agents used + plan for each (Claude Code, Codex, Droid, OpenCode, Gemini CLI, Cursor, other), other subscriptions (todo, calendar, notes...) → `brain.conf` + `wiki/me.md`, analytics consent. Missing deps (python, git, qmd, gh): ask "install for you?" → brew/winget; else print the command. Re-run = change settings.
- `/brain-kit:clip <url|text>`: save a link or note.
- `/brain-kit:review`: walk pending preference/skill proposals one by one with AskUserQuestion.
- `/brain-kit:status`: last run, failures, usage report.

## TDD protocol (anti worker-trap)

1. Truth = the old bash system. Golden outputs are recorded by running old `~/Developer/brain/bin/*` on fixtures (macOS), stored in `tests/golden/`. Never derived from new code.
2. Lead writes tests, sees them red for the right reason, commits. Only then a coder ports.
3. `tests/` is locked: `.githooks/pre-commit` rejects staged changes under `tests/` unless `TESTS_UNLOCK=1` (lead only). Coder spec: "never edit tests/; if a test looks wrong, stop and report".
4. Lead checks every worker result: `git diff --stat tests/` empty, rerun suite, read diff.
5. Vertical slices: one command per slice, disjoint files, parallel coders.
6. CI runs the suite on macos-latest and windows-latest.

## Seams (confirmed by Memo 2026-12-06)

1. CLI per command in a temp data repo: stdout, exit code, files written.
2. Session readers: fixture jsonl (incl. Windows dir names) → condensed txt; secret masking.
3. Day gate `should_run` with clock from `BRAIN_NOW`.
4. LLM boundary: fake `claude` via `BRAIN_CLAUDE` returns canned reports.
5. Hooks: stdin JSON → stdout text (brief, qmd_hook).
6. Setup: answers JSON → skeleton, conf, shim (dry run).
7. Analytics: fixture sessions → usage.jsonl + report facts.
8. Run gate: `BRAIN_NOW` + lock state → start or skip.

## Phases

Status 2026-12-06: phases 1-4 done (87 tests, green on macOS + Windows CI; real Claude + qmd smoke passed). Next: 5 and 6 need Memo.


1. Repo, README (early beta), plugin skeleton, CI, test lock, rate_limits check.
2. Golden recording on fixtures.
3. Parallel port of commands, llm.py, Codex reader, analytics.
4. Slash commands, hooks, setup flow.
5. Memo's brain moves to the plugin; 3 days old vs new side by side.
6. Windows VM rehearsal, then her machine.

## Releases

Use regular `0.x` releases during beta. Reserve `1.0.0` for the first stable release.
Keep both plugin manifests at the same version. Setup enables automatic updates
when the Brain Kit marketplace entry is present in Claude Code settings.

For 0.4.1 both manifests already contain the release version. After approval,
run the full suite on the exact commit going to main and tag that commit
`v0.4.1` for a regular release. Do not bump it again.

For future releases starting from an unbumped main, `tools/release.py patch|minor|major`
runs the full suite, bumps both manifests, commits, tags and pushes.
