# Starship's Booster Is Days Away From Florida (preview Short, 10 Dec 2026)

Preview only. Nothing here uploads or publishes; no workflow watches this folder.
The render is reviewed before any upload. A Short is not held for the owner's approval. The publish route is `docs/production.md`.

- `render-out/starship-booster-days-from-florida-short.mp4`: 1080x1920, 30 fps, 29.3 s, voice only (-14.9 LUFS).
- `render-out/starship-booster-days-from-florida-thumb.jpg`: frame 0 of the Short (the thumbnail is baked in).
- `script.json`: spoken text (`say`) and captions (`cap`, `/` marks a caption break).
- `voice.py`: Kokoro am_fenrir at speed 1.1 through `video/free_tts.py`.
- `render_short.py`: the cut. Pictures are official SpaceX photos of Booster 24's trip (see `sources.json`);
  they are downloaded to `src/` before a render and are not committed.
- `render-out/shots.json`: shot list with times and what each shot shows; `words_small.json`: word timings.

Spoken text says "thirty-three" and "thirty-nine A"; captions show 33 and 39A.
Before upload: if the barge has already docked at Kennedy, the lines "days away" and "still out at sea" need a re-cut.
