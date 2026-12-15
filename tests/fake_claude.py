"""Stand-in for the `claude` CLI (seam 4). Records how it was called, answers like `claude -p --output-format stream-json`.
FAKE_CLAUDE_LOG: file to append {argv, env, stdin} to. FAKE_CLAUDE_REPLY: result text. FAKE_CLAUDE_FAIL=1: error result.
FAKE_CLAUDE_REPLIES: JSON file {substring of stdin: reply}; the first key found in stdin wins over FAKE_CLAUDE_REPLY.
FAKE_CLAUDE_FAIL_TEXT: result text of a failure. FAKE_CLAUDE_FAIL_WITH_KEY=1: fail only when ANTHROPIC_API_KEY is set.
FAKE_CLAUDE_LIMITS: JSON of rate_limit_event unifiedWindows, e.g. {"five_hour": {"utilization": 0.36, "resetsAt": 1}}.
FAKE_CLAUDE_LIMITS_SEQ: JSON file with a list of such objects; each call uses the next one (the last one repeats)."""
import json
import os
import re
import sys

stdin = sys.stdin.read()
seen = {k: v for k, v in os.environ.items() if k.startswith("CLAUDE") or k == "ANTHROPIC_API_KEY"}
with open(os.environ["FAKE_CLAUDE_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "env": seen, "stdin": stdin}) + "\n")
fail = os.environ.get("FAKE_CLAUDE_FAIL") == "1" or (
    os.environ.get("FAKE_CLAUDE_FAIL_WITH_KEY") == "1" and bool(os.environ.get("ANTHROPIC_API_KEY")))
reply = os.environ.get("FAKE_CLAUDE_REPLY", "ok")
if os.environ.get("FAKE_CLAUDE_REPLIES"):
    with open(os.environ["FAKE_CLAUDE_REPLIES"], encoding="utf-8") as f:
        reply = next((v for k, v in json.load(f).items() if k in stdin), reply)
if os.environ.get("FAKE_EMPTY_PACKETS") and stdin.startswith("Harvest the inlined"):
    names = re.findall(r'<file path="[^"]*/([^"/]+[.]txt)">', stdin)
    reply = f"DONE harvest: 0 items from {len(names)} files\n" + "".join(f"EMPTY {n}: chatter only\n" for n in names)
print(json.dumps({"type": "system", "subtype": "init", "session_id": "s1"}))
if os.environ.get("FAKE_CLAUDE_LIMITS_SEQ"):
    with open(os.environ["FAKE_CLAUDE_LIMITS_SEQ"], encoding="utf-8") as f:
        seq = json.load(f)
    os.environ["FAKE_CLAUDE_LIMITS"] = json.dumps(seq[0])
    with open(os.environ["FAKE_CLAUDE_LIMITS_SEQ"], "w", encoding="utf-8") as f:
        json.dump(seq[1:] or seq, f)
if os.environ.get("FAKE_CLAUDE_LIMITS"):
    print(json.dumps({"type": "rate_limit_event", "rate_limit_info": {
        "status": "allowed", "rateLimitType": "five_hour", "unifiedWindows": json.loads(os.environ["FAKE_CLAUDE_LIMITS"])}}))
print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "thinking"}]}}))
print(json.dumps({"type": "result", "subtype": "error_during_execution" if fail else "success", "is_error": fail,
                  "result": os.environ.get("FAKE_CLAUDE_FAIL_TEXT", "") if fail else reply, "session_id": "s1",
                  "usage": {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 3000,
                            "cache_creation_input_tokens": 50}}))
sys.exit(1 if fail else 0)
