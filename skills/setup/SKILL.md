---
name: setup
description: Set up or change brain-kit (the second brain). Use for /brain-kit:setup, "install my brain", "change brain settings".
disable-model-invocation: true
---

# brain-kit setup

You do the asking; a script does the rest. Be friendly and short. Never make the user type commands you can run.

1. **Check tools.** Run `<this skill's base directory>/../../bin/run --help` style checks: `python3 --version` (or `python`/`py` on Windows), `git --version`, `qmd --version`, `gh --version`. For each missing one ask with AskUserQuestion: "Install it for you?" (Recommended) or "Show me the command".
   - macOS: `brew install python git gh` and `npm install -g @tobilu/qmd` (needs Node; `brew install node`).
   - Windows: `winget install -e --id Python.Python.3.12`, `winget install -e --id Git.Git`, `winget install -e --id GitHub.cli`, `winget install -e --id OpenJS.NodeJS.LTS`, then `npm install -g @tobilu/qmd`.
   If they pick install, run the commands yourself and check again.
2. **Ask** with AskUserQuestion (at most 4 questions per call; add "Other" answers as given). If `~/.brain-kit.json` exists, read the current `brain.json` and offer the current values first.
   - Name to use in notes, and the language for daily summaries.
   - Folder for the brain (default `~/brain`).
   - Which coding agents they use (Claude Code, Codex, Droid, OpenCode, Gemini CLI, Cursor, other) and the plan of each (e.g. Claude Pro/Max, ChatGPT Plus/Pro).
   - Which of those should run brain's own background jobs (daily summary), in order of preference: Claude, Codex (ChatGPT), or an Anthropic API key (`api`, spends prepaid credit; the key must already be in `BRAIN_API_KEY`, `ANTHROPIC_API_KEY`, or on macOS a Keychain item whose name goes to `api_keychain` in brain.json: never ask the user to paste it into chat or write it to a file). Several can be combined (the first is tried first, the others are fallbacks). Only offer providers whose agent they use; this becomes `llm`.
   - Other subscriptions worth remembering (to-do, calendar, notes apps, others) and their plans.
   - Usage analytics: "Your usage data stays on this computer and is never sent anywhere. It is only used to tell you whether your plans fit you." Yes / No.
   - Claude only (skip if they do not use Claude Code): if Claude is on Pro or analytics is yes: statusline. "Let brain-kit read your Claude limit % from the status line (local only)? Your current status line keeps working." Yes / No.
   - GitHub backup: "Keep a private backup on GitHub as <user>/brain?" Yes / No.
3. **Write** the answers to a temp JSON file: `{"name", "language", "folder", "agents": [{"name", "plan"}], "subscriptions": [{"name", "plan"}], "llm": ["codex", "claude"], "analytics", "statusline"}` (`llm` lists `api`, `claude` and/or `codex`; `statusline` is false without Claude) and run `<base>/../../bin/run setup --answers <file>`. Show its summary.
4. **GitHub backup** (if yes): `gh auth status` (if not logged in, run `gh auth login` with the user), then `gh repo create brain --private --source <folder> --push`. Never make it public.
5. **Updates** (Claude Code only): setup turns on auto-update for the brain-kit marketplace. Say in one line that new versions arrive on their own; if they ever do not, `/plugin` → Marketplaces → brain-kit → auto-update on. For Codex: `codex plugin marketplace upgrade` refreshes it by hand. Codex quota needs no statusline; brain-kit reads it from Codex's own session files.
6. **Finish**: run `brain nightly --dry-run` and tell the user in 3 lines what happens next: the daily job runs on its own when Claude Code or Codex is in use, `/brain-kit:clip` saves links and notes, `/brain-kit:status` shows how it is doing.
