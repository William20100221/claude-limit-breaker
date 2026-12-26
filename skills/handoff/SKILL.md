---
name: handoff
description: Save the current conversation as a compact summary that a fresh chat can continue from, or resume from one. Use when a chat is getting too long, nearing its limit, or the user wants to move the work to a new session or another AI.
argument-hint: [resume | what to focus on]
---

Request: $ARGUMENTS

## If the request is to resume

Read the newest `.limit-breaker/handoff-*.md` in the project. Check that its claims about files still hold, state the next step in one or two sentences, and carry on from there.

## Otherwise, write a handoff

Create `.limit-breaker/handoff-YYYY-MM-DD-HHMM.md` using the current time. Someone with no access to this chat must be able to continue from it. Aim for under 800 words, with these sections, leaving out any that would be empty:

- **Goal**: what the user wants, in their own terms, including preferences and limits they stated
- **State**: what is done and verified, and separately what is done but not verified
- **Decisions**: each choice and its reason, including approaches that failed and why
- **Key facts**: exact paths, commands, error messages, names and numbers still needed
- **Next steps**: in order, the first one concrete enough to start at once
- **Open questions**: what only the user can answer

Point to files by path instead of copying them. Never include passwords, keys or tokens. Mark anything you are unsure of rather than guessing.

In a git repository, if `.limit-breaker/` is not ignored, mention that it could be committed by accident and offer to add it to `.gitignore`.

Finish with the file's path and how to continue: start a new session in this project and run `/limit-breaker:handoff resume`, or paste the file into any other AI chat.
