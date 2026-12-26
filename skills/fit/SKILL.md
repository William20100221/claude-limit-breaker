---
name: fit
description: Shrink, convert or split files that are too large to upload to an AI chat or to read at once. Use when a file is rejected as too big, has too many pages, or the user wants it made ready for upload.
argument-hint: <file...> [target limit]
---

Make these files fit: $ARGUMENTS

Run:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fit.py" fit FILE... --out limit-breaker-out
```

Choose options from what the user needs:

- `--max-mb N`: size cap per file. The default is 30, Claude's cap for project files. Use the cap of the service they named; if you are not sure of it, look it up or ask.
- `--max-tokens N`: also split text so each part stays under N tokens.
- `--as-text`: extract text from PDF, Word, PowerPoint or Excel. Much smaller, but loses images, charts and layout, so say so. Excel dates come out as serial numbers.
- `--pdf-pages N`: pages per PDF part. The default is 100 because Claude reads longer PDFs as text only.
- `--image-edge 1568`: shrink images further to save tokens. Avoid it for images with small text.
- `--trim`: collapse blank and repeated lines, good for logs.

If it reports that Pillow or pypdf is missing, ask before installing it.

Originals are never changed. Finish by listing the output files, what was lost if anything, and any file that failed. For audio, video and other unsupported formats, say the tool does not handle them.
