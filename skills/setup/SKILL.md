---
name: setup
description: Set up or change brain-kit (the second brain). Use for /brain-kit:setup, "install my brain", "change brain settings".
disable-model-invocation: true
---

# brain-kit setup

You do the asking; a script does the rest. Be friendly and short. Never make the user type commands you can run.

Before changing anything, explain that setup enables automatic background processing.
The first job can scan up to seven days of supported local histories across projects.
Agent choices and context_roots do not limit that scan. Session text, notes and wiki
content may reach selected providers and fallbacks, using plan quota or paid API credit.
Hook output reaches the active agent. Masking can miss secrets. Ask for explicit consent
for automatic processing before running setup. If declined, stop before setup.
Never request credentials in chat.

1. **Check tools.** Check Python 3.10+, Git and a POSIX shell. Check qmd for search
   (it can download models) and gh only for optional backup. Ask before installing anything.
   - macOS: `brew install python git gh` and `npm install -g @tobilu/qmd` (needs Node; `brew install node`).
   - Windows: `winget install -e --id Python.Python.3.12`, `winget install -e --id Git.Git`, `winget install -e --id GitHub.cli`, `winget install -e --id OpenJS.NodeJS.LTS`, then `npm install -g @tobilu/qmd`.
   If they pick install, run the commands yourself and check again.
2. **Ask** in chat or with the available question tool (up to four at a time). If `~/.brain-kit.json` exists, read the current `brain.json` and offer the current values first.
   - Name to use in notes, and the language for daily summaries.
   - Empty private folder (default `~/brain`) or the user’s existing trusted Brain Kit folder. Never use a project checkout. The folder can contain executable local extensions.
   - Which coding agents they use (Claude Code, Codex, Droid, OpenCode, Gemini CLI, Cursor, other) and the plan of each (e.g. Claude Pro/Max, ChatGPT Plus/Pro).
   - Which of those should run brain's own background jobs (daily summary), in order of preference: Claude, Codex (ChatGPT), or an Anthropic API key (`api`, spends prepaid credit; the key must already be in `BRAIN_API_KEY`, `ANTHROPIC_API_KEY`, or on macOS a Keychain item whose name goes to `api_keychain` in brain.json: never ask the user to paste it into chat or write it to a file). Several can be combined (the first is tried first, the others are fallbacks). Include only explicitly approved providers in `llm`.
   - Other subscriptions worth remembering (to-do, calendar, notes apps, others) and their plans.
   - Usage analytics: "Send plan names and aggregate usage, limit and failure data to the selected model for weekly advice? Default off." Yes / No.
   - Claude only (skip if they do not use Claude Code): if Claude is on Pro or analytics is yes: statusline. "Let brain-kit read your Claude limit % from the status line? Usage advice can include aggregate limits. Your current status line keeps working." Yes / No.
   - GitHub backup: "Upload tracked history, including notes and settings, to a private GitHub repository as <user>/brain?" Yes / No.
3. **Write** the answers to a private temporary JSON file outside the repo: `{"name":"Sam","language":"en","folder":"~/brain","agents":[{"name":"codex","plan":"plus"}],"subscriptions":[],"llm":["codex"],"analytics":false,"statusline":false}` (`llm` lists `api`, `claude` and/or `codex`; `statusline` is false without Claude) and run `<base>/../../bin/run setup --answers <file>`. Use a short language code such as en. Remove the temporary answers afterwards. Stop on failure. Show the summary.
4. **GitHub backup** (if yes): Review tracked files and history with the user. Exclude secrets, .state, .patches and .qmd. Only push after explicit approval of the repository and contents. Run `gh auth status` (if not logged in, run `gh auth login` with the user), then `gh repo create brain --private --source <folder> --push`. Never make it public.
5. **Updates.** Setup enables automatic updates if the Claude marketplace entry is present. Use the README for normal updates and rollback to a previous release. Never approve hook trust or add duplicate hooks for the user.
6. **Finish.** Run `brain doctor` and `brain gate --dry-run`. Use the installed shim under ~/.local/bin if PATH needs updating. Explain the decision and point to the clip and status skills. No manual nightly run is needed.
