---
name: review
description: Walk through pending preference and skill proposals of the second brain one by one. Use for /brain-kit:review.
disable-model-invocation: true
---

Data repo = `root` in `~/.brain-kit.json`. Read `inbox/preference-proposals.md` and `inbox/skill-proposals.md`; pending lines start with `- [ ]`.
For each pending line, oldest first, ask with AskUserQuestion: "Apply (Recommended if it is clearly right)", "Reject", "Skip for now". Show the line's text in plain words.
- Apply a preference: add it as a bullet to the rules section of the profile page (`wiki/<profile>.md`, profile from brain.json, default `me`) (rules section) with its date, then tick the line (`- [x]`).
- Apply a skill fix: edit that skill's SKILL.md as the line says (show the diff first), then tick the line.
- Reject: delete the line. Skip: leave it.
Commit the data repo at the end with one line saying what changed.
