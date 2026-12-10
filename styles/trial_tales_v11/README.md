# Style pack: Trial Tales v11 (owner spec, Dec 9 2026)

New Trial Tales style built from the Dec 9, 2026 channel audit. The old `trial_tales` pack stays as it was; choose
**Trial Tales v11** in H Labs Studio (or `--style trial_tales_v11`) to use this one.

## Every video
| Slot | Time | What |
|---|---|---|
| 1 Logo sting | 0:00-0:03 | `assets/trialtales_gold_gavel_sting.mp4`: the gold-gavel strike + logo from the channel intro, 3.0 s, no title card |
| 2 Hook | 0:03-0:15 | 10-15 s, picked by the hook selector, ends BEFORE the outcome, one callout on the main line, music bed |
| 3 Setup | 0:15-0:33 | AI voice <= 18 s + case card (CHARGE · MAX SENTENCE · HEARING TYPE, dark box, gold top border, logo) |
| 4 Case | 0:33 → | cleaned court footage from the case call: callouts, context overlays, split screen, push-ins, red ring, watermark |
| 5 Bridges | inside the case | AI voice only at a context gap, >= 5 min apart, court audio ducked to -20 dB |
| 6 Outcome | end of case | the full decision line + 2.5 s reaction hold |
| 7 Outro | after the outcome | AI voice <= 15 s: takeaway + "watch this next" |
| 8 End screen | last 20 s | room for YouTube's next-video + subscribe elements (add them in YouTube Studio) |
Several cases in one video: strongest first, slots 3-6 repeat per case with a 2 s logo wipe between, one outro.

## Where the rules live
* `style.json` → `config.v11`: every number of the spec (lengths, words, colours, dB, thumbnail and title limits).
* `ucf/v11.py`: categories, skip list, 0-21 score, same-category joins, ranking (categories alternated), case cleaning
  (dead air / muted mic cut, condition readings trimmed, case ends 2.5 s after the outcome line), hook selector,
  callouts from the transcript, validator rules, QC gates, `ranking.md` / `qc_report.md`.
* `engine/render_v11.py` + `engine/v11_gfx.py`: the renderer (1080p compose → -14 LUFS → 3840x2160 export) and graphics
  (Anton, white caps, ONE yellow word, black 70 % box).
* `prompts/`: master + addendum (case finding, as Trial Tales) and the v11 modules that replace the shared ones
  (`style.json` → `prompt_modules`): scoring, setup / bridge / outro voice, callouts, context overlays, 5 title slots.

## Output per stream
`ranking.md` (spec table), `qc_report.md` (12 gates per video), and per video: `video.mp4` (4K), `thumbnail.jpg`,
`thumbnail_phone_preview.jpg`, `titles.txt` (5, default first), `description.txt`, `overlays.json`, `voice_clips/`.
A video that fails a gate is marked FAIL in `qc_report.md` and `qc.json` (QC CHECK) - fix it before upload.

## How the harder parts work (and their limits)
* **Speaker labels**: phrases (`ucf/speakers.py`) + Zoom's green active-speaker frame tell which tile is the judge and
  which the defendant; split screen only when both are sure. No voice-print model.
* **Mood**: raised voice = loudness 6 dB over the case average; outbursts / crying / walk-outs come from the brain's
  `moments` and drive push-ins and the thumbnail frame.
* **Faces**: MediaPipe (as for every style). Text is placed off faces (lower third → top → 80 % on the freer side).
  Without MediaPipe the text stays in the lower third and the thumbnail gate asks for a manual frame pick.
* **Not automatic**: muting another case heard in the background, a judge face on harsh-sentence thumbnails (added by
  hand), blurring a minor's face (child cases are skipped completely). `blocked_case_ids` is empty for now.
* **Music**: the bed comes from the music folder chosen in Studio (or `assets/music/`); without one there is no bed.
* **4K export** is one extra full-video encode: quick with an NVIDIA GPU (NVENC), slow on CPU only
  (`config.local.json`: `"x264_preset": "veryfast"` helps; `"export_width": 1920, "export_height": 1080` turns 4K off).

## Offline check
`python3 tests/v11_smoke.py` builds a fake Zoom stream, runs cleaning + validator + renderer with a dummy voice and
prints the QC gates (`--4k` for the 4K export).
