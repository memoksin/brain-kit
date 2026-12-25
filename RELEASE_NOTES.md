# Brain Kit 0.4.1

Brain Kit uses regular 0.x releases for the beta period. Version 1.0.0
will mark the first stable release. See the [quick start](https://github.com/memoksin/brain-kit/blob/v0.4.1/README.md#quick-start)
or [update and rollback instructions](https://github.com/memoksin/brain-kit/blob/v0.4.1/README.md#upgrade-pause-or-roll-back).

## Changes since v0.4.0

- `brain find "retry policy"` now selects up to eight relevant index lines
  from up to 40 candidates across projects. Try `brain find --all "retries"`
  when the focused view misses a synonym. An explicit count still bypasses filtering.
- In enabled projects, startup and prompt hooks remember which claims
  they showed in the session. A correction can appear without repeating
  the rest of the page.
- Setup refuses nonempty folders without a Brain Kit configuration.
  Missing or damaged setup pointers no longer trigger background work.
  The status line ignores the working directory when setup is missing.
- The setup guide now asks before enabling automatic processing and explains
  what can reach a provider. The README covers pausing and rolling back.

## Before enabling hooks

After you opt in during setup, the first job can process up to seven days
of local history across projects. Project recall settings do not restrict
this scan. Selected providers can receive session text, notes and wiki
content. Usage advice can also send plan and usage summaries. Earlier
documentation incorrectly described usage advice as local only.
Review `brain.json`, including `llm` and `analytics`. Back up your private data.
Existing setups can run automatically without asking again. If the history
cannot be shared, leave hooks disabled and use the offline example only.

Feedback on a missed decision, an unwanted repeat or a setup issue is welcome.
Please share a synthetic example and the client version. Keep real session
text, private notes, settings and logs out of public issues.
