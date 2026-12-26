# limit-breaker

A Claude Code plugin that helps you work within AI limits instead of running into them. It makes your content smaller and better organised. It does not bypass quotas, rotate accounts or defeat any service's controls.

| Limit | Skill | What it does |
| --- | --- | --- |
| File too large | `/limit-breaker:fit` | Shrinks images, splits PDFs and text, extracts text from PDF and Office files |
| Too many files | `/limit-breaker:pack` | Merges a folder into a few files with a contents list |
| Usage limits | `/limit-breaker:budget` | Estimates tokens and suggests what to cut |
| Chat too long | `/limit-breaker:handoff` | Writes a summary; `handoff resume` continues it in a new session |

**Read guard:** the first time Claude reads a whole text file of more than about 10,000 tokens, it gets an outline instead, so it can read just the part it needs. If it asks again, the full read goes through. Set the environment variable `LIMIT_BREAKER_READ_TOKENS` to change the threshold, or to `0` to turn it off.

## Install

In Claude Code:

```
/plugin marketplace add william20100221/claude-limit-breaker
/plugin install limit-breaker@limit-breaker-marketplace
```

You need Python 3.8 or later available as `python3`. Images also need Pillow and PDFs need pypdf:

```
python3 -m pip install pillow pypdf
```

## Use the script on its own

```
python3 scripts/fit.py scan my-folder
python3 scripts/fit.py fit report.pdf photo.png --max-mb 10
python3 scripts/fit.py pack my-folder --max-tokens 50000
```

Results go to `limit-breaker-out/`. Originals are never changed, and the script sends nothing over the network. Files you process through Claude Code are still seen by Claude as usual.

## Defaults

These follow [Claude's published upload limits](https://support.claude.com/en/articles/8241126-upload-files-to-claude) as of December 2026. Limits change and other services differ, so every one can be overridden.

- 30 MB per file, the cap for project files (chats allow more)
- 20 files per chat
- 10 MB and 8000 pixels per side for images
- 100 pages per PDF part, because longer PDFs are read as text only

## Good to know

- Token counts are rough estimates, not billing figures.
- Extracting text loses images, charts and layout. Scanned PDFs have no text to extract without OCR.
- `pack` leaves out files whose names suggest secrets, but does not look for passwords inside files. Check before you upload.
- Audio and video are not supported.

## Tests

```
python3 -m unittest discover tests
```
