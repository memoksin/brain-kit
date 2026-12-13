---
name: status
description: Show how the second brain is doing: last daily run, failures, health, usage. Use for /brain-kit:status.
disable-model-invocation: true
---

Data repo = `root` in `~/.brain-kit.json`. Read `.state/nightly.json` and the newest `inbox/digest/*.md`, run `brain doctor` and, if analytics is on in `brain.json`, `brain usage --report`.
Answer in the user's language (`brain.json` language) in at most 8 short lines: when the daily job last ran and what it did, anything that failed (with the fix), health items worth acting on, and one usage line. If analytics is on, add your own judgement about whether their plans fit (Claude Pro is the lowest Claude plan: never call it too much; ChatGPT plans count too). Offer `brain usage --advise` for a longer view.
