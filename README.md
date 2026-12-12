# brain-kit

> **Early beta.** Things change and break. Use it only if you are fine with that.

A second brain for people who work with coding agents. It reads your Claude Code, Cowork (local tasks), Codex, ChatGPT Work (local chats), Droid and OpenCode sessions, keeps what is worth keeping in a plain-Markdown wiki, and gives it back to your agents when they need it.

- Runs on macOS and Windows. Needs Python 3.10+, git and Claude Code.
- Your data stays in a local `brain/` folder. A private GitHub backup is optional.
- No server, no telemetry. Usage analytics are opt-in and never leave your computer.

## Install

```
/plugin marketplace add memoksin/brain-kit
/plugin install brain-kit@brain-kit
/brain-kit:setup
```

The setup command asks a few questions and does the rest.

## Update

Setup turns on auto-update: new releases arrive at your next session. By hand: `claude plugin update brain-kit@brain-kit`.

License: MIT
