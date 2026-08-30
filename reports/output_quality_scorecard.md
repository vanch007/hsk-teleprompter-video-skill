# Output Quality Scorecard

Status: `pending` human visual review after the first real course run.

| Gate | Automated evidence | Status |
| --- | --- | --- |
| Complete full-sentence pinyin | Manifest validation + preview smoke fixture | pass |
| Vietnamese Unicode/diacritics | UTF-8 fixture + bundled Nunito font | pass |
| TikTok side-safe width | `max_content_width <= 720`, default 680 | pass |
| Center-start + 1.5× scroll | Renderer constants and preview fixture | pass |
| Zoom-only background motion | Renderer path has no random x/y movement | pass |
| Lesson-theme relevance | Requires real Gemini output and human inspection | pending |
| Final mobile visual quality | Requires TikTok/device review | missing evidence |

No provider-backed benchmark or usage telemetry is claimed.
