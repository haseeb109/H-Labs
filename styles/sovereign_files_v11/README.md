# Sovereign Files v11

Own pack for the Sovereign Files channel. Nothing here is shared with Trial Tales or any other pack
(the checks refuse a shared colour, font, sound, music file or voice id).

- `pack.json` (not `style.json`): this pack does not show in the stream style lists or the case pipeline.
- Palette: navy `#0F1B2D`, gold `#D1A93A`, white, red `#C8102E` (the doc's `#C9A227` / `#D7263D` were taken by other packs).
- Fonts: Barlow Condensed (labels, cards), Lato (captions). OFL licences in `assets/fonts/`.
- Sounds: `assets/sounds/sf_whoosh.wav`, `sf_hit.wav`, made by `sf_gfx.make_sounds()`.
- Music: put SF-only tracks in `music/` (plays only under narration).
- Voice: JSF Labs (https://www.jsflabs.io/docs/api/text-to-speech). Key: Studio > Settings > API keys (same JSF Labs key as
  every channel), file `~/.config/umf/jsflabs.env` as
  `JSFLABS_API_KEY=jsf_...` (never in the repo or chat). Voice: Studio > Settings > Channel voices > Sovereign Files v11
  (or `voice.voice_id` in `pack.json`), an SF-only voice
  (`jsf_default_...` or a cloned `jsf_...`); find one with `python tools/sovereign_files.py voices --language en --gender male`.
  Over 5,000 characters needs `--confirm-tts` (ask Sardar first).

## Job folder

```
job/
  script.txt        Step 4 script: V blocks + tags (prompts/P0 master prompt, or P3A / P3B)
  cuts.txt          Step 2 CUT LIST + REMOVE list as Claude gives them ([CLIP n] reads IN / OUT from here)
  titles.txt        Step 5 titles, one a line (checked against the title rules)
  facts.txt         facts LABEL / CHARGE lines must come from
  source/           hearing video + transcript (.json/.vtt/.srt), or "[videoId]" in the file name
  voice/            V01.mp3 ... (made by render if missing)
  broll/            files named in [BROLL: ...]
```

Flow, rules and QC: `prompts/GUIDELINES.md` (doc "Sovereign Files: stream to final video", 2026-12-17).

## Commands

```
python tools/sovereign_files.py new    <job>
python tools/sovereign_files.py check  <job> --variant full_story|hearing_cut
python tools/sovereign_files.py render <job> --variant full_story --test60     # 60 s test
python tools/sovereign_files.py render <job> --variant hc --date 2026-12-18 --defendant "John Smith" --confirm-tts
python tools/sovereign_files.py prompt                     # master prompt for Claude (Steps 1-7, NEXT)
python tools/sovereign_files.py title "Judge Boyd ..." --variant fs
python tools/sovereign_files.py voicecopy <job> --date 2026-12-18
```

## Script tags

`V1 ...` (45 words max, voice 15-18 s) · `[CLIP n]` (cut list) · `[COLD OPEN a to b]` · `[CLIP a to b]` · `[LABEL: Month Year, Place]` ·
`[CHARGE: charge, statute]` · `[SPEAKER: NAME]` · `[KEY]` (115% zoom 1 s + gold caption) ·
`[SENTENCE: text]` (1 s freeze, red text, hit) · `[BROLL: source]` · `[BLUR a to b: what]` · `[END]`

Variants: `full_story` 35-45 min (cold open 20-30 s, end screen 15 s) · `hearing_cut` 8-12 min (cold open 10-20 s, end screen 10 s).
