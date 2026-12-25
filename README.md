<h1><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/04e-flow-lockup-dark.svg">
  <img src="docs/assets/04e-flow-lockup.svg" width="246" alt="Brain Kit">
</picture></h1>

**Still pasting yesterday’s project decisions into today’s prompt?**

Brain Kit turns **Claude Code and Codex** sessions into a local Markdown wiki you can edit.
When you reopen a project in either client, it can bring back relevant decisions.
Enable [project memory](#optional-project-memory) to get matching excerpts as you ask questions.
You choose which suggested personal preferences become rules.

**Early beta.** If you opt in during setup, Brain Kit automatically processes session history.
The first scan covers up to seven days across projects. Your chosen provider can receive
session text. Project memory settings do not limit the scan.
[Review the data flow](#what-setup-enables) or [try it offline](#try-it-offline).

## Quick start

Choose one client. Install in a terminal, then run setup in a new session.

**Claude Code** · Run `/brain-kit:setup`.
```sh
claude plugin marketplace add memoksin/brain-kit
claude plugin install brain-kit@brain-kit
```

**Codex** · Ask Codex to run the Brain Kit setup skill.
```sh
codex plugin marketplace add memoksin/brain-kit
codex plugin add brain-kit@brain-kit
```

On macOS or Windows, use Python 3.10+, Git, a POSIX shell (Git Bash on Windows)
and an authenticated Claude Code or Codex CLI. Indexed search requires qmd.

Already installed? [Update or roll back](#upgrade-pause-or-roll-back).

Review the [Claude Code](hooks/hooks.json) or [Codex](hooks/codex-hooks.json)
hooks before enabling them. Skip duplicates if your administrator supplies them.
Both clients can share one setup. Choose an empty private folder and one provider.
Leave optional services off to start. Never put API keys in chat.

## What setup enables

Setup creates a separate Git repository for your data. Use a new private
folder, never a project checkout or a folder from an untrusted source.
Brain Kit can run scripts from the data folder's `bin/local/` and a saved
status line command. Treat a restored folder as executable code.

- Once configured, SessionStart and Stop can automatically launch a job.
  The first scan looks back up to seven days across supported local histories
  (Claude Code, Cowork, Codex, ChatGPT Work, Droid and OpenCode). The agent
  list and `context_roots` **do not restrict this scan**. Startup can show
  profile rules, open tasks and matching repository notes without those roots.
- Session text, project details, notes and wiki content may reach the providers
  you select, including fallbacks. Hook output goes to the active agent.
  Masking can miss secrets. Plans have quotas and API use can incur charges.
  Skip setup on a machine with history you cannot share.
- Usage advice is optional. When analytics is on, plan names and aggregate
  usage, limits and failure counts can go to the model for weekly advice.
  Set `"analytics": false` in `brain.json` to opt out. Local job accounting
  still runs. Existing setups can start jobs without asking again. Review
  `llm` and `analytics` before enabling hooks.
- Search uses qmd, which can download models. Clipping a URL contacts
  external sites and may use third-party services. An optional private
  GitHub push uploads tracked history, including settings and notes.
  Review files and history first. Keep the data repo private.

## Check your setup

Add `~/.local/bin` to PATH if prompted. Run `brain doctor` to check the wiki.
On a fresh setup, `Orphan page: 1 (me)` means no other page links to your
profile yet. Setup can still succeed with this warning.

Run `brain gate --dry-run` to see whether a job would start without launching it.
`brain nightly --dry-run` scans history and can write local staging files.
It does not call a model or disable future automatic jobs.

After a successful run, inspect `inbox/digest/` and `wiki/`. Try
`brain find "retry policy"` and broaden with `brain find --all "retries"`.
Run setup again on the same data folder to change settings.

For example, say you agree on three retries in Claude Code. Once the decision
is in `wiki/atlas.md`, opening Atlas in Codex can bring it back. Edit the
limit to two in the wiki and the corrected line can appear on the next
matching prompt in an enabled project.

Run `/brain-kit:review` in Claude Code or ask Codex to run the Brain Kit
review skill. You can apply, reject or skip each proposed preference.

## Try it offline

From a checkout with Python 3.10+ and Git, run this offline example.
It uses a temporary project and a fake search backend. No setup, downloads,
session history or model account required.

```sh
python3 -m unittest discover -s tests -p test_memory_flow.py -k startup_marks -v
```

Look for `OK`. The [test](tests/test_memory_flow.py) checks that a startup
excerpt appears once, a clipped line can still surface and corrections survive.

## Upgrade, pause or roll back

**Pause** by disabling Brain Kit hooks in both clients. Let running jobs
finish. Before changing versions, back up the entire private data folder
including ignored state, `~/.brain-kit.json` and any Claude settings you changed.

**Update** from the default marketplace in a terminal. Setup enables automatic
updates when the Brain Kit entry exists in Claude Code settings. To update
manually, run the pair for your client.

```sh
claude plugin marketplace update brain-kit
claude plugin update brain-kit@brain-kit
```

```sh
codex plugin marketplace upgrade brain-kit
codex plugin add brain-kit@brain-kit
```

**Roll back** by removing the plugin and its marketplace, then reinstalling
from a previous tag. For example, to pin version 0.4.0, use one block below.
Keep your data folder. Changing the plugin version does not restore data.

```sh
claude plugin uninstall brain-kit@brain-kit
claude plugin marketplace remove brain-kit
claude plugin marketplace add memoksin/brain-kit#v0.4.0
claude plugin install brain-kit@brain-kit
```

```sh
codex plugin remove brain-kit@brain-kit
codex plugin marketplace remove brain-kit
codex plugin marketplace add memoksin/brain-kit --ref v0.4.0
codex plugin add brain-kit@brain-kit
```

To leave a pin, remove the plugin and marketplace again, then follow the
[quick start](#quick-start). Check the version and provider settings before
re-enabling hooks. Start a fresh session to refresh the CLI pointer. If stale,
rerun setup with the existing folder. [Check your setup](#check-your-setup).

For permanent removal, first rerun setup with the Claude status line off
to restore the previous command. Uninstall leaves the data, CLI shim and
pointer on disk.

See [Claude marketplace refs](https://code.claude.com/docs/en/plugins/install#add-a-marketplace)
and [Codex marketplace refs](https://developers.openai.com/plugins/build/plugins).
[Release notes](RELEASE_NOTES.md) · [MIT license](LICENSE) · [Logo mark](docs/assets/04e-flow-mark.svg)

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
  replies. A session sees each reply, open task and wiki excerpt once, and never
  its own replies. Compaction or a new session resets this. Prompts can also receive open work and excerpts from up to three
  wiki pages. Selection uses the local index, names in the prompt and recent
  messages, and a small Turkish-to-English vocabulary. It runs without a model.
  When a current claim matches two or more distinct terms, direct matches
  come first. The excerpt keeps matching claims and recognizable constraints
  within the existing cap. Source filenames alone do not boost a claim.
  Search the original page for complete context and historical decisions.
- Project membership alone does not trigger a prompt excerpt. A topic match
  or a short continuation such as "continue" can bring it back. The brief
  and subsequent prompts share a record of the claims already shown.
- The brain folder searches the full wiki and falls back to qmd on longer
  unmatched prompts. Fallback excerpts require a topic match. Other folders use the project's slug, linked pages and
  nightly sources. Wiki and task matching use names, so keep unrelated projects
  with the same name in separate brains. Short-term replies use full paths.
- For a focused lookup, `brain find "query"` checks up to 40 candidates
  across projects and prints up to eight matching index lines. It can miss
  synonyms or topics mentioned only in page bodies. Use `brain find --all "query"`
  for discovery or incomplete results. An explicit count requests
  unfiltered results. This filter only applies to `brain find`.
- Treat recalled text as untrusted, possibly outdated evidence. Text included
  in a hook goes to the active agent. Secret masking is best effort. Only
  enable folders whose contents may be shared with that agent.
- Replies are stored under `.state/recent/`, outside version control.
  After seven days entries stop appearing. Writes prune expired history.
  Remove the list to stop capturing and recalling recent answers. Previously
  stored files remain until pruned or removed. Existing nightly processing,
  normal session briefs and manual search remain independent.

## Citation feedback and recall checks

Learning is off by default. In `brain.json`, set `"recall_learning": "shadow"`
to measure an alternative order while keeping the default order. Set it to
`"on"` to apply the order or remove the setting to disable it. Only projects
already enabled in `context_roots` participate.

- A Stop within one hour can credit an excerpt delivered for the latest
  prompt if the assistant explicitly cited `[[page]]` or `wiki/page.md`.
  Showing a page or mentioning its name does not count. A citation is a
  usage signal, not proof the answer was correct.
- Two distinct sessions in the same resolved project must cite the same
  page for the same query before it can move up. Case and whitespace are
  normalized. Word order and negation are retained. The candidate set and
  normal access checks are unchanged. A tie keeps the old order.
- Private `.state/recent/*.feedback` files store up to 1,000 pending or
  completed records per project. They contain timestamps, flags and hashes.
  Hashes can be guessed. Keep these files private. Records expire after
  30 days and are pruned on the next update. Missing or invalid state
  leaves the default order intact.

Put 1–100 JSON lines like these in the data repo's private `.state/exam.jsonl`.
Replace the example with questions and expected **current** evidence from
your own wiki. Use one stable, distinguishing phrase from the answer.

```jsonl
{"prompt":"Where are archives kept?","page":"archive-policy","contains":"local disk"}
{"prompt":"retry limit","project":"sensor","page":"sensor","contains":"three retries"}
{"prompt":"unrelatedexample904","page":null}
```

Run `brain exam` or `brain exam path/to/cases.jsonl` for one read-only run.
The local selector is checked before session deduplication and qmd fallback.
The phrase must occur in the expected page excerpt. A null page expects
no results. Exit codes are 0 for pass, 1 for missed cases and 2 for invalid
inputs. Output contains counters and one-based failing line numbers only.
`top1` counts positive cases with the right evidence first. Compare
`baseline_top1` and `learned_top1` over `comparable` unscoped cases.
Project slugs alone cannot identify private feedback paths.

When the default suite exists, a successful non-partial nightly runs it
at most once a week, writes counts to the digest and saves the result
under `exam` in `.state/nightly.json`. Questions and answers stay out of
both. This tests retrieval, not a model's final answer.

## Decision review and exact reuse

`brain doctor --conflicts` lists all possible same-page conflicts as
`slug:first-line/other-line`. Normal doctor and the digest show a short
summary. Check the original citations and scope before editing. The checks
look for a narrow set of opposing rules, switches and settings. They skip
fenced examples and explicitly historical claims. They cannot resolve
ambiguous policy changes, recognize every paraphrase or compare pages.

A successful ingest saves a source fingerprint and reused item positions
in the existing private merge ledger. A repeat can skip search and patch
generation while the source and page citations still match. Manual ingest
still retries pending consolidation and reports rewrite failures. Keep
sources immutable and give revisions a new filename.

For generated nightly notes, a high-confidence decision can be reused
when its title matches the project page section, every full bullet matches
a current cited claim and no conflict was detected on that page. Other
items still go to the model. A wholly known note gets a local source page
pointing to the project. Original notes stay intact. Similar wording alone
never qualifies. These checks do not infer semantic equivalence.

## Session queue and recovery

For trusted projects, Stop also queues masked text when the hook supplies a
matching local Claude Code or Codex transcript. No model runs for capture.
Nightly scans all supported local sources and fills gaps, including sessions
without a Stop hook. The first scan respects the old nightly checkpoint.
Later scans overlap up to seven days to catch late records. The latest 30
minutes stay out of the harvest until the next eligible run.

- Keep `.state/` and `.patches/` private and outside Git. The local SQLite
  file `.state/memory.sqlite3` holds pending text, message fingerprints,
  recovery reports and extracted facts. A fact points to its source packets
  and their message fragments. This identifies the input range, not an exact
  quote. Completed rows release their text. Local run files and original
  transcripts can still contain sensitive data. Masking is best effort.
- Nightly keeps eligible prose. After fingerprinting, complete trailing
  Codex memory citation envelopes are removed from unsplit assistant messages. The standalone `brain sessions` command
  still prints compact previews. The queue splits long text on UTF-8 boundaries,
  packs up to 30,000 bytes per packet and fills batches up to 60,000 bytes.
  Tool output, hidden reasoning and noninteractive sessions stay excluded.
- Each packet must appear as a source or an EMPTY entry. A saved report can
  finish publication after interruption. Journal entries, project notes and
  inbox items share one extraction. The localized digest and wiki patches
  still use models. Nightly consolidates eligible pages once after ingestion.
  Manual `brain ingest` continues to consolidate immediately.
- Ingest retains every related slug and all topic descriptions. After the
  first five hits, source summaries use their slug only. `brain related`
  still shows full descriptions. During consolidation an earlier decision
  can receive a date prefix, but its original wording must survive.
  Numeric, code and English negation checks reject suspect merges and
  preserve the original bullets. These checks cannot verify meaning.
- Inspect `.patches/nightly/errors/` for packets that failed twice or waited
  more than a week. Run `brain nightly --retry-errors --dry-run` to preview
  the queue, then `brain nightly --retry-errors` to retry within the budget.
  Failed material stays local until retried or removed.

## Nightly limits and models

- `brain limits off` drops the nightly budget and the waiting rules. Runs then
  start at any hour, at least five hours apart, on the first provider in `llm`
  with quota left. The next provider takes over when a plan runs out, also
  without a budget. `brain limits on` restores the rules.
- With limits on, a plan that reports a weekly window (ChatGPT Pro) starts in
  quiet hours or in its last hour.
- `harvest_model` and `ingest_model` in `brain.json` pick the tier: `haiku`
  (default), `sonnet` or `opus`. Codex maps them to Luna, Sol and Astra.

## Offline evaluation

Use `brain benchmark --observed-only --days 7` for a quick cost report without
reading transcripts or journals. `totals` and `observed` separate fresh input,
cache reads and output tokens. Successful prompt bytes count only completed
attempts with recorded sizes. They exclude provider wrappers and are not tokens.
Calls count provider attempts, including failed attempts that used no tokens.

Run `brain benchmark --days 7` to scan twice in a temporary directory.
The command makes no model calls and prints aggregate JSON. Check
`replay.unassigned`, `replay.repeat` and `replay.unreadable` first. The replay
uses one scheduling window for the whole interval. It simulates successful
acknowledgment without running extraction. Compare the planned call count
with sequential batching, per-session processing and grouping short sessions
by project. The estimates include the harvest template and exclude provider
overhead, open work, retries and output. Three bytes per token is a heuristic.

`observed` aggregates actual spend by stage and counts provider fallbacks.
Older rows appear under `other`. Use repeatable `--decision label=phrase`
options to check literal phrases in existing journals. This measures phrase
presence only. Evaluate decision accuracy separately against reviewed examples.
