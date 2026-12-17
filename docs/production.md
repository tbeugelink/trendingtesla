# Production reference

How the site and the videos are built. The publishing rules are in `README.md`. This file is the technical reference that used to be scattered through that document.

## Build and deploy

- Articles: `content/articles/YYYY-MM-DD-slug.json`. The fields the builder reads are documented at the top of `build.py`.
- `python3 build.py` writes the whole site to `public/`, including a cover per article and language (`covers.py`, Pillow).
- Push to `main`. Cloudflare deploys `public/` (`wrangler.jsonc`). Never edit `public/` by hand.
- Author in the page and in NewsArticle JSON-LD is the organization (`EDITORIAL_ORG` in `build.py`), never a person.

## Photos

Real, freely licensed photos come first.

1. `real_photos`: 0–3 entries. Wikimedia Commons files that are public domain, CC0 or CC BY (open the File page and check; not CC BY-SA, not NC, not ND), or photos published by a US federal agency (NTSB, NHTSA, NASA, FAA, DOT and similar; public domain). Never a news-agency, press, social-media or fire-department photo.
   - `{"page": "https://commons.wikimedia.org/wiki/File:...", "describe": "what is visible"}`
   - or `{"page": "<agency page>", "src": "<direct .jpg>", "credit": "NTSB", "describe": "..."}`
   - `tools/real_photos.py` (the video workflow) checks the licence again, downloads the file, puts it first in `images`, and adds the credit under the article and in the YouTube description.
2. `images`: 4–6 fitting photos from `PHOTOS.md`, not the same opening photos as the latest articles in that category.
3. `gen_image.extra`: 1–2 more scenes of the same subject, each `{"prompt", "describe"}`.

A picture of something the voice names starts when that thing is said. Describe library and real photos with the words the voice will use. In a beat with two pictures, put them in spoken order.

The first photo is the cover, the Short's opening frame and the long video's opening frame. One concrete subject, large and sharp, in the horizontal centre (the Short crops to the middle third). Keep the lower-left third calm for the label. `tools/gen_image.py` adds that thumbnail instruction to the main scene.

Checked detail photos live in `ops/library.json` and are referenced as `lib/<file>`. They are preferred when they show exactly what the beat says.

## Generated images

`gen_image`: `prompt`, `subject`, `refs`, `describe`, optional `profile` (`editorial`, `cinematic`, `technical`) and `category` (`A`, `B`, `C`). At least one reference is `{"src": "lib/<file>"}` or another photo whose rights allow a derivative (the checked library, or CC0 / public domain). References must be the same product and the same version.

New article photos are made by OpenAI, with Gemini as the check and the fallback. The monthly image budget is about $11 (25 images a day). Every image is logged in `ops/images-log.jsonl`. `IMAGE_PROVIDER=gemini` switches the maker. Skip `gen_image` for a story about one specific car model; its real photos are used. The scene is an illustration, never a fake photo of the news event.

The moving hook clip (`tools/video_clip.py`) is separate: about $0.41 per clip, capped at **$15 a month** (`CLIP_MONTH_CAP_USD`, log in `ops/clips-log.jsonl`). `STORY_CLIP=0` switches it off.

## Video pipeline

| Piece | Role |
|---|---|
| `.github/workflows/shorts.yml` | One Short. `ops/preview-once/<slug>` renders a preview and does not upload. `ops/publish-once/<slug>` is the one publish route. An article push does not start it. Long videos stay paused while `ops/videos-paused` exists. YouTube and Buffer run here, then it starts the X workflow. |
| `.github/workflows/short-x.yml` | Posts that reviewed Short on X in a new run, so the job reads the current `X_REFRESH_TOKEN`. It shares the `x-post-oauth2` lock with the article poster. |
| `video/story.py` | The Short. Constants for the cut are at the top of the file: `XFADE`, `SHOT_MAX`, `USE_DEFAULT_SFX`. The voice comes from `video/short.py`. |
| `video/full.py` | The long video. `SCENE_MAX` and `SCENE_XFADE` set the shot length and the crossfade. The voice comes from `video/short.py`. It exits if the article has no `video` script for that language. |
| `video/upload.py` | Uploads to YouTube. Refuses a Short whose slug or title is already in `content/shorts.json`, `ops/story-pending.json` or `ops/short-uploads.json`, or whose publish is already claimed or finished in `ops/publish-state/`. It records every new Short in `ops/short-uploads.json`. |
| `tools/video_watchdog.py` | Not run by the 15-minute job. It used to write `video/queue.txt` and start an upload. Nothing calls it now. |
| `video/short.py` | Shared layout, voice helper and metadata. The story Short and the long video both use it. The legacy portrait renderer is not the daily path. |

Only English videos are built (`langs=en`).

### Which articles get a video

An article push, a pull request, or the 15-minute site sync does not start this workflow. A manual run uses the `slug` input.

A file `ops/preview-once/<slug>` on main renders that one Short and keeps the video as an artifact. It does not upload or post.

Publishing a reviewed Short is one file, `ops/publish-once/<slug>`, in the same commit as the reviewed mp4. The file is the lock:

```
sha256: <64 hex characters of that exact mp4>
seconds: 24.7
title: <YouTube claim, no #Shorts and no link>
file: video/<folder>/render-out/<slug>-short.mp4
credit: Photos: ...
tags: Tesla, TrendingTesla
```

Pushing that file to main is the only publish step. The workflow claims the slug, copies those bytes (it does not render again), uploads them to YouTube public with the thumbnail at the first frame, and sends Buffer to Facebook, Instagram and TikTok. It then starts a new run of `.github/workflows/short-x.yml` for the X video. The main X post is the title with no link. The reply is the YouTube URL and `https://trendingtesla.com/<slug>/`. GitHub Actions keeps the secrets from the moment a run is created, so the X post is its own workflow. The article workflow refreshes `X_REFRESH_TOKEN` before its Cloudflare wait, and a Short run created during that wait sees the rotated secret. If `X_REFRESH_TOKEN` was written at or after the Short run was created, that run dispatches itself again and does not call the token endpoint. The trigger is removed only when the publish state is `published` and `x` is the status id. The byte lock stays in `ops/approved-renders/<slug>.json`.

Do not add `APPROVED_RENDERS` in a separate pull request, and do not push `ops/x-video/<slug>`. That old X trigger is refused and does not post. A second publish for a slug that is already published, or already in progress, is refused before any upload or post. A re-run of the same GitHub run may upload to YouTube only when that upload is not recorded yet. Buffer is claimed before it is sent, so a re-run does not send it again. An X post left at `pending` is posted again by the publish run that holds the claim. Push `ops/retry-x/<slug>` to start that post in a fresh run. The file is only a marker. `ops/publish-once/<slug>` stays until that post succeeds.

`ops/videos-paused` stays, so every other slug is still paused. This route does not make or upload a long video. The voice on a new render is Kokoro `am_fenrir` at speed 1.1. A locked file is not spoken again.

The file still contains the old article-push path: it diffs `github.event.before`..`HEAD` (`fetch-depth: 0`) and keeps added files under `content/articles/` (`--diff-filter=A`). That path does not run, because an article push is not a trigger.

- `short` present, and the slug is not already uploaded → Short (`video/story.py` when `short.story` is set).
- `video.en` present, and the slug is not already in `content/videos.json` → long video, after the Short.
- No `video` section → no long video.

`video/queue.txt` (first non-comment line: `slug [langs] [--full] [--upload]`) is read only by a manual run with `slug=queue`. Nothing on a schedule writes that file. `--full` asks for a long video.

A reviewed Short is uploaded public by the one `ops/publish-once/<slug>` route above, with the thumbnail at the first frame. `tools/story_approve.py` does not change YouTube privacy. It posts a story Short that is already public to TikTok, Instagram and Facebook, and when it takes the slug off `ops/story-pending.json` it also writes the slug into `content/shorts.json`. Making a waiting Short public is the manual "Publish story Short" workflow.

### Voice and picture constants

Picture timing for a Short comes from the recording. Kokoro `am_fenrir` at speed 1.1 speaks the whole narration in one pass (`video/story.py` joins the beats, `video/free_tts.py` synthesizes them once). Each later beat's picture and overlay start when that beat's first word starts, using the word timings of that one file. No silence is inserted between sentences. Kokoro's single pass holds 510 phonemes. A longer script is split on sentence boundaries and joined with no extra gap. A normal 25–40 second Short stays in one pass. Long videos still use Noah. `TTS_ENGINE=elevenlabs` keeps the old Tony Smyles Short voice and the per-beat gaps; Noah's id does not override that fallback. The workflow sets `TTS_ENGINE=kokoro`, `FREE_TTS_SPEED=1.1` and `STORY_VOICE=1`.

| Constant | File | Value |
|---|---|---|
| Short voice | `video/free_tts.py` | Kokoro `am_fenrir`, speed 1.1 (owner approved 10 Dec 2026; one pass on 17 Dec 2026) |
| Short narration | `video/story.py` | one Kokoro pass for the whole script; beats follow its word timings |
| Short fallback | `video/short.py` `TONY_VOICE_ID` | `q1OMOTZNtqpS50TIQtu4` (Tony Smyles), only when `TTS_ENGINE=elevenlabs` |
| Short model | `video/short.py` `short_narration_body` | `eleven_multilingual_v2` (ElevenLabs fallback only) |
| Short stability / similarity / style / speed | `video/short.py` | 0.45 / 0.8 / 0.3 / 1.07, speaker boost on, no delivery tag (ElevenLabs fallback only) |
| Long-video voice | `video/short.py` `NOAH_VOICE_ID` | `9hb1f7xQcMLB90qbYSY3` (Noah), `eleven_v4`, stability 0, similarity 0, clone strength 0, tag `[enthousiast]` |
| `XFADE` | `video/story.py` | 0.15 s |
| `SHOT_MAX` | `video/story.py` | 2.0 s |
| `MUSIC_BED` | `video/story.py` | off (`SHORT_MUSIC=1` is the only way to add the drone) |
| `USE_DEFAULT_SFX` | `video/story.py` | `False` (no default impact hit or bass drop; a beat's own `sfx` still plays) |
| `SCENE_MAX` | `video/full.py` | 2.0 s |
| `SCENE_XFADE` | `video/full.py` | 0.15 s |

## YouTube text

- Short title (`short.yt_title_*`): one claim, at most 8 words and 50 characters before ` #Shorts`. No clause comma, no "but" / "maar", no ellipsis. A comma inside a number (`1,020`, `1.020`) is allowed. The builder writes that claim whole and does not cut it down.
- Long-video title (`video.yt_title_*`): a search title, at most 70 characters. One clear claim or question that contains the main search phrase. No ellipsis and no truncation. A missing title is not filled from the article headline, and the upload does not slice a title at 100 characters.
- The description links to the article. The long video's description also has chapters from the headings (`full.py` `meta()`).
- No spoken call to action. The end card and the spoken slogan are off (`STORY_ENDCARD` and `FULL_OUTRO` are not set).

## Jobs that still run

These are not publishing tasks. They only write reports.

- `.github/workflows/yt-learn.yml` — channel and site stats (`ops/stats/`), `ops/performance.md`, `ops/short-signals.md`, `ops/scout-tesla.md`, `ops/proven-topics.md`. Proven topics are a hint, not a rule.
- `.github/workflows/shorts-page.yml` — YouTube feed into `content/shorts.json` and `content/videos.json`, and social catch-up. It does not upload or queue a video.
- `tools/health.py` — the chain check. Run it when something looks wrong. It expects one article a day around 21:00 Europe/Amsterdam, and a long video only when that article has a `video` script.

## Retired

`ops/tasks/daily-review.md` and `ops/tasks/monitor.md` are in `ops/tasks/archive/`. `ops/rework-brief.md` is in `ops/archive/`. They are not instructions. The morning look at yesterday's numbers, and the check after publication, are done by the owner outside this repo. Repairs that need a commit still follow the safety rules in `README.md`: no deletions, no unpublished rewrites, and code changes only as a pull request.
