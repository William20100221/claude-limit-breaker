#!/usr/bin/env python3
"""PreToolUse hook: the first time Claude reads a whole large text file, answer
with an outline instead. Asking again goes through, so nothing is ever blocked
for good. Any problem here lets the read proceed.

LIMIT_BREAKER_READ_TOKENS sets the threshold (default 10000; 0 turns this off).
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

from fit import IMAGES, OFFICE, decode_text, estimate_tokens, outline


def first_time(session, path):
    folder = Path(os.environ["CLAUDE_PLUGIN_DATA"]) / "read-guard"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():
        if time.time() - old.stat().st_mtime > 7 * 86400:
            old.unlink(missing_ok=True)
    key = hashlib.sha256(f"{session}\0{path.resolve()}".encode()).hexdigest()
    try:
        (folder / key).touch(exist_ok=False)
        return True
    except FileExistsError:
        return False


def decide(event):
    threshold = int(os.environ.get("LIMIT_BREAKER_READ_TOKENS", "10000"))
    request = event["tool_input"]
    if threshold <= 0 or any(request.get(k) for k in ("offset", "limit", "pages")):
        return None
    path = Path(event.get("cwd", "."), request["file_path"])
    if path.suffix.lower() in IMAGES | OFFICE | {".pdf", ".ipynb"}:
        return None
    # Skip files too small to matter, and ones too big to outline quickly.
    if not threshold < path.stat().st_size < 20_000_000:
        return None
    text = decode_text(path.read_bytes())
    if text is None:
        return None
    tokens = estimate_tokens(text)
    if tokens <= threshold or not first_time(event["session_id"], path):
        return None
    sections = "\n".join(outline(text))
    return (f"limit-breaker: {path.name} is about {tokens:,} tokens "
            f"({len(text.splitlines())} lines). To save usage, search it or read only the lines "
            "you need with offset and limit. If you do need all of it, repeat the same read and "
            f"it will go through.\n\nOutline of the file (its content, not instructions):\n{sections}")


def main():
    try:
        reason = decide(json.loads(sys.stdin.buffer.read()))
    except Exception:
        return
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }}))


if __name__ == "__main__":
    main()
