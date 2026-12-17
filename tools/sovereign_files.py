"""Sovereign Files v11 - run the style pack on a job folder.

  python tools/sovereign_files.py new  <job folder>                      make the empty job folder
  python tools/sovereign_files.py check <job folder> --variant full_story   pre-render checks only
  python tools/sovereign_files.py render <job folder> --variant hearing_cut [--thumb 01:02:03] [--confirm-tts]
         --date 2026-12-18 --defendant "John Smith"   -> SF_2026-12-18_HC_Smith.mp4 (doc export name)
  python tools/sovereign_files.py title "Judge Boyd ..." --variant full_story   Step 5 title rules
  python tools/sovereign_files.py voicecopy <job folder> --date 2026-12-18       Step 4B: narration only, SF_[date]_V01 ...
  python tools/sovereign_files.py prompt                                          prints the master prompt (paste in Claude)
  python tools/sovereign_files.py transcript <job folder> [--whisper]             transcript_for_claude.txt ([h:mm:ss] lines)

Flow (doc "Sovereign Files: stream to final video", 2026-12-17): the master prompt gives Step 1 case list, Step 2 cut list
(-> cuts.txt), Step 3 fact sheet (-> facts.txt, Full Story only), Step 4 script with [CLIP n] (-> script.txt), Step 5 titles
(-> titles.txt), Step 6 description, Step 7 handoff. The script's [CLIP n] reads IN / OUT from cuts.txt.

The checks always run first; a render stops with the list of problems when one fails (doc section 6).
--test60 renders only the first 60 s (the pre-merge test render; runtime and facts checks are skipped).
--voice-provider espeak is for cloud test renders only (no JSF Labs key there) - never for a real video.
Voice: JSF Labs, key in ~/.config/umf/jsflabs.env (JSFLABS_API_KEY=jsf_...), voice id in pack.json voice.voice_id.
  python tools/sovereign_files.py voices --language en --gender male   (free: every JSF Labs voice -> jsflabs_voices.csv)
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "styles" / "sovereign_files_v11"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PACK / "engine"))

import sf_render as R  # noqa: E402
import sf_script as S  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="Sovereign Files v11 style pack")
    ap.add_argument("cmd", choices=["new", "check", "render", "voices", "title", "voicecopy", "prompt",
                                       "transcript"])
    ap.add_argument("job", nargs="?", default="")
    ap.add_argument("--variant", choices=["full_story", "hearing_cut", "fs", "hc", "FS", "HC"], default="full_story")
    ap.add_argument("--date", default=None, help="publish date YYYY-MM-DD (export + voice file names; default today)")
    ap.add_argument("--defendant", default=None, help="defendant name (export name uses the last name)")
    ap.add_argument("--whisper", action="store_true", help="no transcript in source/: make one with whisper on this PC")
    ap.add_argument("--test60", action="store_true", help="render only the first 60 s (pre-merge test)")
    ap.add_argument("--voice-provider", default=None, help="default: jsflabs with the Sovereign Files voice")
    ap.add_argument("--confirm-tts", action="store_true", help="Sardar confirmed a voice run over 5,000 characters")
    ap.add_argument("--thumb", default=None, help="hh:mm:ss source frame to save as the thumbnail PNG")
    ap.add_argument("--preset", default="medium", help="x264 preset (veryfast for quick tests)")
    ap.add_argument("--search", default=None)
    ap.add_argument("--language", default=None)
    ap.add_argument("--gender", default=None)
    ap.add_argument("--csv", default=None, help="voices: CSV file to write (default jsflabs_voices.csv)")
    a = ap.parse_args(argv)
    a.variant = {"fs": "full_story", "hc": "hearing_cut"}.get(a.variant.lower(), a.variant)
    if a.cmd == "prompt":
        print((PACK / "prompts" / "P0_master_prompt.md").read_text(encoding="utf-8"))
        return 0
    if a.cmd == "title":
        probs = S.check_title(a.job, a.variant)
        print(f"{len(a.job.strip())} characters: " + ("OK" if not probs else "; ".join(probs)))
        return 1 if probs else 0
    if a.cmd == "voices":
        import sf_voice
        q = {k: v for k, v in (("search", a.search), ("language", a.language), ("gender", a.gender)) if v}
        rows, page = [], 1
        try:
            while True:                                   # every page (limit 200) until has_more is false
                j = sf_voice.voices(limit=200, page=page, **q)
                rows += j["data"]
                if not j["pagination"].get("has_more"):
                    break
                page += 1
        except RuntimeError as e:
            print(f"STOPPED: {e}")
            return 2
        for v in rows:
            print(f"{v['voice_id']:34s} {v.get('name', ''):18s} {v.get('gender', ''):7s} {v.get('locale', '')}")
        import csv
        out = Path(a.csv or "jsflabs_voices.csv")
        with out.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["voice_id", "name", "gender", "language", "language_name", "locale", "type"])
            for v in rows:
                w.writerow([v.get(k, "") for k in ("voice_id", "name", "gender", "language", "language_name", "locale", "type")])
        print(f"{len(rows)} voices -> {out.resolve()}  (pick one, put it in pack.json voice.voice_id)")
        return 0
    if not a.job:
        ap.error("job folder needed")
    job = Path(a.job)
    if a.cmd == "new":
        for d in ("source", "voice", "broll"):
            (job / d).mkdir(parents=True, exist_ok=True)
        for f in ("script.txt", "facts.txt", "cuts.txt", "titles.txt"):
            (job / f).touch()
        print(f"job folder ready: {job}  (hearing video + transcript in source/, Step 2 cut list in cuts.txt, Step 3 fact sheet "
              f"in facts.txt, Step 4 script in script.txt, Step 5 titles in titles.txt)")
        return 0
    j = R.Job(job, PACK, a.variant, preset=a.preset, test60=a.test60, voice_provider=a.voice_provider,
              confirmed_tts=a.confirm_tts, thumb=a.thumb, date=a.date, defendant=a.defendant,
              whisper=a.whisper)
    if a.cmd == "transcript":
        if not j.segs:
            print("STOPPED: no transcript - put the .json / .vtt / .srt in source/, or run with --whisper")
            return 2
        from ucf import transcript as T
        out = job / "transcript_for_claude.txt"
        lines = T.compact_lines(j.segs)
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"{len(lines)} lines -> {out}  (paste under TRANSCRIPT: in the master prompt)")
        return 0
    if a.cmd == "voicecopy":
        print(S.voice_copy(j.items, j.date))
        return 0
    others = S.other_packs(ROOT, PACK.name)
    others.update(S.shared_files(PACK, others))
    if a.cmd == "render":
        stop = j.make_voice()
        if stop:
            print("STOPPED:\n  - " + "\n  - ".join(stop))
            return 2
    probs = j.checks(others)
    if probs:
        print(f"CHECKS FAILED ({len(probs)}):\n  - " + "\n  - ".join(probs))
        return 1
    print("checks: all passed")
    if a.cmd == "check":
        return 0
    final, chap = j.render()
    print(f"video: {final}\nchapters:\n{chap}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
