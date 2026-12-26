---
name: budget
description: Estimate how many tokens files or a folder will use and suggest how to spend fewer. Use when the user worries about usage limits, message limits, cost, or asks what is eating their context.
argument-hint: [files or folder]
---

Work out what is expensive and how to spend less. Target: $ARGUMENTS (the current project if empty).

1. Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fit.py" scan PATH...`
2. For a large file, `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fit.py" outline FILE` lists its sections with line numbers, so only the needed part has to be read.
3. Give at most five suggestions, biggest saving first, each tied to something you actually saw. Common ones:
   - read or attach only the relevant section
   - extract text from PDFs and Office files with the `fit` skill
   - trim logs with `fit --trim`
   - start a fresh chat for a new topic, using the `handoff` skill if context is needed
   - shorten a long CLAUDE.md, since it is loaded in every session
   - use a smaller model for simple work

The figures are rough estimates. Do not present them as billing numbers or claim to know how much of the user's plan is left; `/usage` shows that and `/context` shows what fills this session.

Do not suggest extra accounts, shared logins or other ways around a quota. If the user needs more than their plan allows, the options are upgrading, paying for API use, or waiting for the reset.
