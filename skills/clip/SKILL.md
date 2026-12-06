---
name: clip
description: Save a link or a quick note into the second brain. Use for /brain-kit:clip <url or text>.
disable-model-invocation: true
---

Run `brain clip $ARGUMENTS` (if `brain` is missing: `<this skill's base directory>/../../bin/run clip $ARGUMENTS`).
- A link prints a raw path: then run `brain ingest <that path>` and tell the user in 2-4 lines what was saved and which pages changed.
- Plain text goes to the inbox; say "Saved, the daily job will file it." and stop.
