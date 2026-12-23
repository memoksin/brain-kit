"""Stand-in for the `codex` CLI: answers like `codex exec --json`.
FAKE_CODEX_LOG: file to append {argv, stdin} to. FAKE_CODEX_REPLY: final agent message.
FAKE_CODEX_FAIL: "limit" (usage-limit turn.failed), "429" (retries used up) or "error" (other turn.failed); all exit 1.
"reconnect": a transient error event before a normal reply."""
import json
import os
import sys

stdin = sys.stdin.read()
with open(os.environ["FAKE_CODEX_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "stdin": stdin}) + "\n")
fail = os.environ.get("FAKE_CODEX_FAIL", "")
print(json.dumps({"type": "thread.started", "thread_id": "t1"}))
print(json.dumps({"type": "turn.started"}))
if fail == "reconnect":  # the CLI reports a retry as an error event, then finishes the turn
    print(json.dumps({"type": "error", "message": "Reconnecting... 1/5 (exceeded retry limit, last status: 429 Too Many Requests)"}))
elif fail:
    message = {"limit": "You've hit your usage limit. Try again later.",
               "429": "exceeded retry limit, last status: 429 Too Many Requests"}.get(fail, "stream disconnected")
    print(json.dumps({"type": "turn.failed", "error": {"message": message}}))
    sys.exit(1)
print(json.dumps({"type": "item.completed", "item": {"id": "0", "type": "reasoning", "text": "thinking"}}))
print(json.dumps({"type": "item.completed",
                  "item": {"id": "1", "type": "agent_message", "text": os.environ.get("FAKE_CODEX_REPLY", "ok")}}))
print(json.dumps({"type": "turn.completed",
                  "usage": {"input_tokens": 1000, "cached_input_tokens": 600, "output_tokens": 30}}))
