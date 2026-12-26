---
name: pack
description: Merge many files or a whole folder into a few upload-ready files with a contents list. Use when the user has too many files to attach, or wants to give a codebase or document set to an AI chat.
argument-hint: <folder or files...>
---

Pack these: $ARGUMENTS

1. Check the cost first: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fit.py" scan PATH...`
2. If a few files dominate and look irrelevant (lock files, generated data, logs), pass only the paths that matter.
3. Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fit.py" pack PATH... --out limit-breaker-out --name NAME`

Options: `--max-tokens N` and `--max-mb N` cap each part, `--max-files N` warns when there are too many parts (default 20, Claude's per-chat cap), and `--trim` collapses blank and repeated lines.

Folders respect `.gitignore`. Files whose names suggest secrets, such as `.env` and private keys, are left out; do not work around that. This checks names only, so remind the user to look for passwords inside other files before uploading.

Finish by listing the output files with their token estimates, and what was not included.
