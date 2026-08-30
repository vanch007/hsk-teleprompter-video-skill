# Operations and Boundaries

## Install

Use Python 3.11+ and install `requirements.txt`. Install `ffmpeg` separately and keep it on `PATH`.

## Image authentication

- `--auth-source cockpit` reads enabled image-capable accounts from `~/.antigravity_cockpit/accounts` and keeps refresh tokens in memory.
- Cockpit OAuth client credentials are read at runtime from `ANTIGRAVITY_CLIENT_ID` plus `ANTIGRAVITY_CLIENT_SECRET`, from `ANTIGRAVITY_OAUTH_CLIENTS`, or from the local JSON selected by `ANTIGRAVITY_CREDENTIALS_JSON`. On macOS the default JSON path is `~/Library/Application Support/gogcli/credentials.json`.
- `--auth-source web` reads an explicit `--cookies-json`, `GEMINI_COOKIES_JSON`, or browser cookies from an already logged-in Gemini session.
- Credentials and cookie files are never packaged, copied into outputs, or written to reports.
- Gemini output is generally around 2K; upstream account/model availability controls the actual result.

## Recovery

- Missing dependency: install `requirements.txt` and rerun `validate`.
- Missing `ffmpeg`: install it, then rerun the selected lesson.
- Wrong pinyin: add exact sentence `pinyin` or a `pinyin_phrases` entry and rerun only that lesson.
- Background generation failure: keep the manifest, fix authentication, and rerun `backgrounds --lesson ID`.
- Wrong/irrelevant background: delete only `backgrounds/<lesson-id>.*`, strengthen `theme`, and regenerate that lesson.
- Text exceeds safe width: validation fails; shorten the header or reduce `max_content_width` only after review.
- Opening frame: only the first sentence is revealed at center; lower sentences fade in after scrolling starts.

## Non-goals

This package does not extract textbooks/OCR, translate course content, synthesize speech, score pronunciation, add music, publish to TikTok, or create interactive quiz videos. Those require separate workflows.
