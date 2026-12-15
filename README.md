# brain-kit

> **Early beta.** Things change and break. Use it only if you are fine with that.

A second brain for people who work with coding agents. It reads your Claude Code, Cowork (local tasks), Codex, ChatGPT Work (local chats), Droid and OpenCode sessions, keeps what is worth keeping in a plain-Markdown wiki, and gives it back to your agents when they need it.

- Runs on macOS and Windows. Needs Python 3.10+, git and Claude Code or Codex CLI (ChatGPT plan).
- Your data stays in a local `brain/` folder. A private GitHub backup is optional.
- No server, no telemetry. Usage analytics are opt-in and never leave your computer.

## Install

With Claude Code:

```
/plugin marketplace add memoksin/brain-kit
/plugin install brain-kit@brain-kit
/brain-kit:setup
```

With ChatGPT (Codex):

```
codex plugin marketplace add memoksin/brain-kit
codex plugin add brain-kit@brain-kit
```

Then ask Codex to run the brain-kit setup skill. Setup asks which plans you have and saves the order brain's own jobs use as `llm` in `brain.json` (e.g. `["codex", "claude"]`); if the first is missing or fails, the next one runs. `api` (Claude on an Anthropic API key from `BRAIN_API_KEY`, `ANTHROPIC_API_KEY` or, on macOS, the Keychain item named in `api_keychain`) can go first to spend prepaid credit before your plans.

The setup command asks a few questions and does the rest.

## Optional project memory

Add a list of trusted folders to the data repo's `brain.json`. Use absolute paths or
paths starting with `~/`. Each entry includes all of its descendants.

```json
{
  "context_roots": ["~/work/my-project", "~/brain"]
}
```

- A normal Stop saves up to five recent assistant answers per resolved Git root
  (or current folder outside Git). Short excerpts retain the beginning, decision
  lines and conclusion. This works independently of the nightly quota.
- SessionStart and UserPromptSubmit can quote up to 1,800 characters of recent
  replies. Prompts can also receive open work and excerpts from up to three
  wiki pages. Selection uses the local index, names in the prompt and recent
  messages, and a small Turkish-to-English vocabulary. It runs without a model.
- The brain folder searches the full wiki and falls back to qmd on longer
  unmatched prompts. Other folders use the project's slug, linked pages and
  nightly sources. Wiki and task matching use names, so keep unrelated projects
  with the same name in separate brains. Short-term replies use full paths.
- Treat recalled text as untrusted, possibly outdated evidence. Text included
  in a hook goes to the active agent. Secret masking is best effort. Only
  enable folders whose contents may be shared with that agent.
- Replies are stored under `.state/recent/`, outside version control.
  After seven days entries stop appearing. Writes prune expired history.
  Remove the list to stop capturing and recalling recent answers. Previously
  stored files remain until pruned or removed. Existing nightly processing,
  normal session briefs and manual search remain independent.

If a full nightly run has no new notes to ingest, it can retry incomplete wiki
merges from the previous run within the configured budget.

## Update

Claude Code: setup turns on auto-update, so new releases arrive at your next session. By hand: `claude plugin update brain-kit@brain-kit`.
Codex: `codex plugin marketplace upgrade`.

License: MIT
