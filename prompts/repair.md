Repair the harvest report below so a script can parse it. Change only its format; do not add, drop or invent items.

Format rules:
- No preamble. The first line is `DONE harvest: N items from M files` (N = the number of blocks).
- One block per item:

### <short title in English>
- kind: decision|lesson|tool|finding|project|preference|skill|skill-fix|open|closed
- source: <exact file name> (<date>)
- confidence: high | medium
- <2-6 bullets with the facts>

- End with one line per file that gave nothing: `EMPTY <file name>: <reason>`.
- If the text holds no item at all, answer only `DONE harvest: 0 items from 0 files`.

Return only the repaired report.

<report>
{bad}
</report>
