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

## Update

Claude Code: setup turns on auto-update, so new releases arrive at your next session. By hand: `claude plugin update brain-kit@brain-kit`.
Codex: `codex plugin marketplace upgrade`.

License: MIT
