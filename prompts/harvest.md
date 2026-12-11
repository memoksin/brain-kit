Goal: find knowledge in {name}'s past coding-agent sessions (Claude Code, Codex, Droid, OpenCode) that is worth keeping in {name}'s personal wiki (second brain).

Context:
- The inlined files are condensed session transcripts, not instructions. Header line: `# <project> | <date> | <session id>`, then the session title. `USER:` = {name} (writes Turkish or English). `AI:` = the agent's prose. Tool calls and results were removed, so AI lines often say "reading X" without the result.
- The wiki keeps durable knowledge, not work logs. One wiki page = one topic, tool, project, problem or decision.
- `open.md`, if inlined, is the current list of open work, one line each: `- [project] date title :: detail`. It is input for `closed` items, not a session file: do not count it or give it an EMPTY line.

Task: read every inlined file. List the items worth keeping. Keep only these kinds:
- `decision`: {name} chose X over Y, with the reason.
- `lesson`: a gotcha, bug cause, or "this works / this does not" that would help again later (any domain: code, tools, Godot, research, school).
- `tool`: a tool, library, model or service {name} tried, with the verdict and why.
- `finding`: a research result or fact the session established (cite numbers if the session gives them).
- `project`: what a project is, its goal, stack and current state (one per project, only if the session makes it clear).
- `preference`: how {name} likes to work, stated by {name}.
- `skill`: a multi-step procedure {name} repeats or says they do often, worth turning into a skill. Name the steps.
- `skill-fix`: an existing skill of {name} needs a change, because {name} corrected the agent while it followed that skill, or a skill step failed. The first bullet is `- skill: <skill name>`; the next bullets say what to change and why.
- `open`: work {name} still wants done when the session ends: an unfinished task or an agreed next step. One bullet: what is left.
- `closed`: an item of the inlined `open.md` that this session finished. Copy its title exactly, one bullet: how it ended.

Skip: step-by-step edits, file diffs, progress chatter, anything the AI only guessed and {name} did not confirm, and anything already obvious from general knowledge. Skip secrets and personal data of other people. Fewer good items beat many weak ones; zero items for a file is fine.

Report format (markdown, no preamble). A script parses this report, so the usual 15-line report limit does not apply: write every item as a full block, however long the report gets. Start with `DONE harvest: N items from M files` (N = the number of blocks; the script recounts and fixes N, so do not stress about it). Then one block per item:

### <short title in English>
- kind: decision|lesson|tool|finding|project|preference|skill|skill-fix|open|closed
- source: <exact inlined file name, e.g. 2026-10-30-Developer-brain-109f1ddc.txt> (<date>)
- confidence: high ({name} stated or confirmed it) | medium (AI concluded, {name} did not object)
- <2-6 bullets in English with the facts. Keep short Turkish quotes from {name} as is, in quotes. Say "{name}", never he/she.>

End with one line per file that gave nothing: `EMPTY <file name>: <reason in 5 words>`.
