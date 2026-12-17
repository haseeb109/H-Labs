# Sovereign Files: final channel guidelines (doc 2026-12-17)

Source: "Sovereign Files: stream to final video (editor's easy plan)". The look (colours, fonts, captions, logo) is in
`pack.json` and the README; this page is the flow and the rules.

## Already decided

| Item | Decision |
|---|---|
| Formats | A. Full Story (FS) and B. Hearing Cut (HC) |
| Full Story | 35 to 45 min, narration 2,000 to 3,000 words, cold open 20 to 30 s, chapter cards |
| Hearing Cut | 8 to 12 min, narration 300 to 600 words, cold open 10 to 20 s, V1 hook 25 words or fewer |
| Cases per video | exactly 1. Multi-case videos are the Trial Tales (20-30 min) and Justice Served (50-70 min) lanes |
| Cases per week | 7: 4 Full Story + 3 Hearing Cut (1 a day, until the Dec 30 check) |
| Cases from one stream | up to 2 for SF (1 HC + 1 FS candidate); log the other good cases in the master sheet |
| Same case again | never on SF; on another of our channels only after 14 days, with a new format, title, thumbnail, opening |

## Categories (share of uploads)

C1 Liar caught 30% · C2 Huge sentence 25% · C3 Begged for mercy 15% · C4 Evidence on video 10% · C5 Redemption 10% ·
C6 Argues the law 10% (max 1 a week). Reject: minor defendant, a child victim's details, no decision, under 3 min of
usable hearing, private details that cannot be blurred.

## The flow (one Claude chat: `python tools/sovereign_files.py prompt` prints the master prompt, then type NEXT)

| Step | Output | Job folder file |
|---|---|---|
| 0 | transcript with timestamps (no timestamps = no cut list) | `source/` |
| 1 | case list, scores, the 2 picks | (master sheet) |
| 2 | CUT LIST (clip, IN, OUT, who, first/last words, use) + REMOVE list | `cuts.txt` (paste the tables) |
| 3 | fact sheet with sources (Full Story only) | `facts.txt` |
| 4 | script with `V` blocks and `[CLIP n]`, runtime check, voice copy | `script.txt` |
| 5 | 3 titles + 2 thumbnail briefs | `titles.txt` (one title a line) |
| 6 | description, chapters, tags | - |
| 7 | editor handoff sheet | - |

Commands in the chat: NEXT · PICK 4 HC / PICK 4 FS · REDO · CUTS · STATUS.
A Hearing Cut takes about 1 day; start a Full Story 3 to 4 days before its publish date.

## What the tool checks (`check` / `render`)

- `[CLIP n]` reads IN / OUT from `cuts.txt`; the first clip is the cold open; REMOVE stretches inside a clip are cut out.
- Hearing clips in the order they happened. Cold open inside its band and starting on speech.
- V blocks 45 words or fewer (voice 18 s max); narration words inside the format's band; HC hook 25 words or fewer.
- `[SENTENCE]` text matches what the judge says; LABEL / CHARGE facts in `facts.txt`.
- Titles: "Judge Boyd" in the first 45 characters, 55-80 characters, one CAPS word at most, "(Full Story)" at the end only
  on a Full Story, never Walk Free / Cocky / TEARS / RIPS / INSANE / Sovereign Citizen.
- Order on screen: cold open (raw clip, captions, no music) -> V1 hook -> 3 s gold-on-navy sting. Gold speaker tags.
- Music only under narration, 20 to 26 dB below the voice. Mix -14 LUFS. End screen 15 s (FS).
- Export 1920x1080, 30 fps, `SF_[YYYY-MM-DD]_[HC or FS]_[defendant last name].mp4` (`--date`, `--defendant`).
- Voice files `SF_[date]_V01 ...` (JSF Labs, Sovereign Files voice only). Over 5,000 characters: ask Sardar, then `--confirm-tts`.

## Editor rules the tool cannot see

Blur minors, non-public victims, addresses, phone numbers and number plates (`[BLUR a to b: what]`). Never change what was
said and never join lines from different moments. Transcript times can be a few seconds off: add 1 s before each IN and
after each OUT and check by ear.

## QC before publishing

- The case is locked in the master sheet and was not used on our channels in the last 14 days.
- One case only, runtime inside its band.
- The title follows the rules above, and its promise happens in the video.
- Every narrated fact is in the transcript or the fact sheet.
- Blur done, loudness checked.
- Not the same category as yesterday's video.
- Scheduled at the channel's fixed hour.
