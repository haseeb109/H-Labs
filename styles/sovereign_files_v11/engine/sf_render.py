"""Sovereign Files v11 - renderer. A job folder goes in, a finished video comes out.

Job folder (doc section 6):
  source/      the hearing video (+ optional transcript .json/.vtt/.srt; otherwise the shipped Judge Boyd transcript
               is used when the file name carries the YouTube id in [brackets])
  script.txt   the H3 / H4 script with the tags of sf_script.py
  voice/       V01.mp3, V02.mp3 ... one per V block (made here with the Sovereign Files JSF Labs voice when missing)
  broll/       news or public clips, file name = the [BROLL: source] name
  facts.txt    the H2 fact sheet (for the checks)

Order on screen: cold open (raw clip, captions, no music, no logo) -> V1 -> 3 s logo sting -> chapters (2.5 s card from
[LABEL] at a chapter start, narration over stills pushed 100->108 % with a new picture every 6-8 s, courtroom clips full
screen with captions and hard cuts) -> sentence (1 s freeze, red text, low hit) -> end screen.
"""
import json
import math
import random
import re
import shutil
import subprocess
from pathlib import Path

import sf_gfx as G
import sf_script as S

VIDEO_EXT = (".mp4", ".mkv", ".webm", ".mov", ".m4v")
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")


def run(cmd, cwd=None):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, cwd=cwd)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed: " + " ".join(str(c) for c in cmd)[:500] + "\n" + r.stderr[-1500:])
    return r


def dur(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def _ass_time(t):
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def _wrap(text, n):
    lines, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > n:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return lines


class Job:
    def __init__(self, job_dir, pack_dir, variant, *, preset="medium", ui=print, test60=False, voice_provider=None,
                 confirmed_tts=False, thumb=None, date=None, defendant=None, whisper=False):
        self.job = Path(job_dir)
        self.pdir = Path(pack_dir)
        self.pack = json.loads((self.pdir / "pack.json").read_text(encoding="utf-8"))
        if not (self.pack["voice"].get("voice_id") or "").strip():
            # Studio > Settings > Channel voices saves this PC's voice in config.local.json "jsflabs_voices"
            try:
                lc = json.loads((self.pdir.parent.parent / "config.local.json").read_text(encoding="utf-8-sig"))
                v = (lc.get("jsflabs_voices") or {}).get(self.pdir.name)
                if v:
                    self.pack["voice"]["voice_id"] = str(v).strip()
            except (OSError, ValueError, AttributeError):
                pass
        self.variant = variant
        self.v = self.pack["variants"][variant]
        self.t = self.pack["timing"]
        self.au = self.pack["audio"]
        self.preset = preset
        self.ui = ui
        self.test60 = test60
        self.voice_provider = voice_provider
        self.confirmed_tts = confirmed_tts
        self.thumb = thumb
        self.work = self.job / "_work"
        self.work.mkdir(parents=True, exist_ok=True)
        self.gfx = G.Gfx(self.pack, self.pdir, self.work / "gfx")
        self.whoosh, self.hit = G.make_sounds(self.pdir / "assets" / "sounds")
        fd = self.work / "fonts"
        fd.mkdir(exist_ok=True)
        for f in (self.pdir / "assets" / "fonts").glob("*.ttf"):
            if not (fd / f.name).exists():
                shutil.copy2(f, fd / f.name)
        self.music = sorted(p for p in (self.pdir / self.pack["music_folder"]).glob("*") if p.suffix.lower() in AUDIO_EXT)
        self.rng = random.Random(7)
        self.source = self._source()
        self.source_len = dur(self.source) if self.source else None
        self.whisper = whisper
        self.segs = self._transcript()
        txt = (self.job / "script.txt").read_text(encoding="utf-8") if (self.job / "script.txt").exists() else ""
        self.items, self.parse_errors = S.parse(txt)
        if not txt:
            self.parse_errors.append("script.txt missing in the job folder")
        self.facts = (self.job / "facts.txt").read_text(encoding="utf-8") if (self.job / "facts.txt").exists() else ""
        # Step 2 cut list: the script says [CLIP n], cuts.txt has clip n's IN / OUT (doc 2026-12-17)
        ct = (self.job / "cuts.txt").read_text(encoding="utf-8") if (self.job / "cuts.txt").exists() else ""
        self.cuts = S.parse_cuts(ct)
        if any(x["kind"] == "clip_n" for x in self.items):
            self.parse_errors += self.cuts["errors"]
        self.items, errs = S.resolve(self.items, self.cuts, speakers=self.pack["speakers"], segs=self.segs)
        self.parse_errors += errs
        self.date = date or __import__("datetime").date.today().isoformat()
        self.defendant = defendant or ""
        tt = (self.job / "titles.txt").read_text(encoding="utf-8") if (self.job / "titles.txt").exists() else ""
        self.titles = [ln.strip() for ln in tt.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]

    # ------------------------------------------------------------------ inputs
    def _source(self):
        d = self.job / "source"
        vids = sorted(p for p in d.glob("*") if p.suffix.lower() in VIDEO_EXT) if d.exists() else []
        return vids[0] if vids else None

    def _transcript(self):
        import sys
        root = self.pdir.parent.parent
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from ucf import transcript as T
        d = self.job / "source"
        for p in sorted(d.glob("*")) if d.exists() else []:
            if p.suffix.lower() in (".json", ".json3", ".vtt", ".srt"):
                try:
                    return T.normalise(T.load_any(p)) if hasattr(T, "normalise") else T.load_any(p)
                except (ValueError, OSError, KeyError):
                    continue
        if self.source:
            m = re.search(r"\[([A-Za-z0-9_-]{11})\]", self.source.name)
            if m:
                segs = T.bundled(m.group(1))
                if segs:
                    return segs
        if self.source and self.whisper:            # Studio: no transcript file -> make one on this PC, kept in source/
            self.ui("no transcript in source/ - making one with whisper (a long stream takes a while) ...")
            segs = T.whisper_safe(str(self.source), ui=self.ui)
            if segs:
                T.save(segs, d / "transcript.json")
                return segs
        return None

    def voice_files(self):
        out = {}
        for x in self.items:
            if x["kind"] != "v":
                continue
            for name in (f"SF_{self.date}_V{x['n']:02d}", f"V{x['n']:02d}", f"V{x['n']}"):
                f = next((self.job / "voice" / (name + e) for e in AUDIO_EXT if (self.job / "voice" / (name + e)).exists()), None)
                if f:
                    out[x["n"]] = f
                    break
        return out

    def make_voice(self):
        """Missing V blocks -> voice files with the Sovereign Files voice. Over the pack's char limit -> needs --confirm-tts."""
        have = self.voice_files()
        todo = [x for x in self.items if x["kind"] == "v" and x["n"] not in have]
        if not todo:
            return []
        chars = sum(len(x["text"]) for x in todo)
        prov = self.voice_provider or self.pack["voice"]["provider"]
        if prov != "espeak":
            if not (self.pack["voice"].get("voice_id") or "").strip():
                return ["pack.json voice.voice_id is empty - set the Sovereign Files JSF Labs voice id (jsf_...) first"]
            if chars > self.pack["voice"]["confirm_chars"] and not self.confirmed_tts:
                return [f"{chars} characters of voice to make (over {self.pack['voice']['confirm_chars']}) - confirm with "
                        f"Sardar, then run again with --confirm-tts"]
        (self.job / "voice").mkdir(exist_ok=True)
        self.ui(f"voice: {len(todo)} block(s), {chars} characters, provider {prov}")
        for x in todo:
            out = self.job / "voice" / f"SF_{self.date}_V{x['n']:02d}.wav"
            if prov == "espeak":                        # cloud test renders only (no JSF Labs key there)
                run(["espeak-ng", "-v", "en-us", "-s", "165", "-w", self.work / "es.wav", x["text"]])
                run(["ffmpeg", "-y", "-i", self.work / "es.wav", "-ar", "48000", "-ac", "2", out])
            elif prov == "jsflabs":
                import sf_voice
                vc = self.pack["voice"]
                raw, _ = sf_voice.synth(x["text"], vc["voice_id"], self.work / f"jsf_V{x['n']:02d}",
                                        speed=float(vc.get("speed") or 1.0), model=vc.get("model"), ui=self.ui)
                run(["ffmpeg", "-y", "-i", raw, "-ar", "48000", "-ac", "2", out])
            else:
                raise RuntimeError(f"unknown Sovereign Files voice provider {prov!r} (jsflabs, or espeak for cloud tests)")
        return []

    def checks(self, others=None):
        voice = {n: dur(f) for n, f in self.voice_files().items()}
        P = list(self.parse_errors)
        if not self.source:
            P.append("no hearing video in source/")
        if self.segs is None:
            P.append("no transcript: put the hearing's .json / .vtt / .srt in source/ (needed for captions and the checks)")
        for t in self.titles:
            for p in S.check_title(t, self.variant):
                P.append(f"title '{t[:50]}': {p}")
        P += S.check(self.items, variant=self.variant, pack=self.pack, source_len=self.source_len, segs=self.segs,
                     voice=voice, facts=self.facts, other_packs=others, test=self.test60)
        if not self.test60:
            est = S.runtime_estimate(self.items, voice) / 60
            lo, hi = self.v["runtime_min"]
            if not (lo - 0.5 <= est <= hi + 0.5):
                P.append(f"runtime about {est:.1f} min - {self.variant} is {lo}-{hi} min")
        return P

    # ------------------------------------------------------------------ encoding helpers
    def venc(self):
        return ["-c:v", "libx264", "-preset", self.preset, "-crf", "18", "-pix_fmt", "yuv420p", "-r", "30",
                "-video_track_timescale", "30000", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]

    def _music_input(self, d):
        """-> ffmpeg input args for a music bed of d seconds, or None (no Sovereign Files music in the library)."""
        if not self.music:
            return None
        f = self.music[self.rng.randrange(len(self.music))]
        md = dur(f)
        off = self.rng.uniform(0, max(0.0, md - d - 1)) if md > d + 5 else 0.0
        return ["-stream_loop", "-1", "-ss", f"{off:.2f}", "-i", f]

    def _music_level(self):
        return self.au["voice_lufs"] + self.au["music_under_voice_db"]

    # ------------------------------------------------------------------ captions
    def captions(self, a, b, name, key=False):
        c = self.pack["captions"]
        gold = self.pack["palette"]["gold"].lstrip("#")
        gold_ass = f"&H00{gold[4:6]}{gold[2:4]}{gold[0:2]}&"
        head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 2\n\n[V4+ Styles]\n"
                "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
                "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
                "MarginR, MarginV, Encoding\n"
                f"Style: Cap,{self.pack['fonts']['caption_name']},{c['size']},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,"
                f"-1,0,0,0,100,100,0,0,1,{c['outline']},0,2,120,120,{c['margin_v']},1\n\n"
                "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
        ev = []
        first = True
        segs = sorted(self.segs or [], key=lambda s: s["start"])
        for n_, s in enumerate(segs):
            if s["end"] <= a or s["start"] >= b:
                continue
            # rolling auto-captions overlap the next line: show each line only until the next one starts
            end = min(s["end"], segs[n_ + 1]["start"]) if n_ + 1 < len(segs) and segs[n_ + 1]["start"] > s["start"] else s["end"]
            st, en = max(s["start"], a) - a, min(end, b) - a
            clean = re.sub(r"&gt;&gt;|>>|\[[^\]]*\]", " ", s["text"])     # auto-caption speaker marks / [music]
            lines = _wrap(re.sub(r"\s+", " ", clean).strip(), c["chars_per_line"])
            if not lines or en - st < 0.2:
                continue
            chunks = [lines[i:i + c["lines_max"]] for i in range(0, len(lines), c["lines_max"])]
            step = (en - st) / len(chunks)
            for k, ch in enumerate(chunks):
                txt = "\\N".join(ch)
                if key and first:
                    txt = "{\\c" + gold_ass + "}" + txt
                    first = False
                ev.append(f"Dialogue: 0,{_ass_time(st + k * step)},{_ass_time(st + (k + 1) * step)},Cap,,0,0,0,,{txt}")
        p = self.work / name
        p.write_text(head + "\n".join(ev) + "\n", encoding="utf-8")
        return p

    def locate_sentence(self, text, a, b):
        """Source time just after the judge says the [SENTENCE] words inside [a, b] (end of that caption), else b."""
        best = None
        for s in self.segs or []:
            if s["end"] <= a or s["start"] >= b:
                continue
            if S.sentence_found(text, [s], s["start"], s["end"]):
                best = s["end"]
                break
        if best is None:
            win = [s for s in self.segs or [] if a <= s["start"] < b]
            for i in range(len(win)):
                for j in range(i, min(i + 3, len(win))):
                    if S.sentence_found(text, win[i:j + 1], win[i]["start"], win[j]["end"]):
                        best = win[j]["end"]
                        break
                if best is not None:
                    break
        return min(b, best) if best is not None else b

    # ------------------------------------------------------------------ segments
    def seg_clip(self, a, b, out, *, captions=True, speaker=None, key=False, lower=None, blur=()):
        """Courtroom footage [a, b): full screen, original audio, captions, optional speaker tag / key zoom / lower third."""
        d = b - a
        inputs = ["-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", self.source]
        fc = ["[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=black,"
              "fps=30,setsar=1,format=yuv420p[v0]"]
        cur = "v0"
        for k, (x, y) in enumerate(blur):
            fc.append(f"[{cur}]gblur=sigma=40:enable='between(t,{x:.2f},{y:.2f})'[b{k}]")
            cur = f"b{k}"
        if key:
            z, kd = self.t["key_zoom"], self.t["key_zoom_s"]
            fc.append(f"[{cur}]scale=w='2*trunc(960*if(lt(t,{kd}),{z},1))':h='2*trunc(540*if(lt(t,{kd}),{z},1))':eval=frame,"
                      f"crop=1920:1080:(iw-1920)/2:(ih-1080)/2[kz]")
            cur = "kz"
        if captions and self.segs:
            ass = self.captions(a, b, out.stem + ".ass", key=key)
            fc.append(f"[{cur}]ass=filename={ass.name}:fontsdir=fonts[cap]")
            cur = "cap"
        n = 1
        if speaker:
            inputs += ["-i", speaker]
            fc.append(f"[{cur}][{n}:v]overlay=60:50:enable='between(t,0,{self.t['speaker_tag_s']})'[sp]")
            cur, n = "sp", n + 1
        if lower:
            png, w, _h = lower
            sl, ld = self.t["lower_third_slide_s"], self.t["lower_third_s"]
            inputs += ["-i", png]
            fc.append(f"[{cur}][{n}:v]overlay=x='if(lt(t,{sl}),-{w}+({w}+80)*t/{sl},80)':y=820:"
                      f"enable='between(t,0,{ld})'[lt]")
            cur, n = "lt", n + 1
        fc.append(f"[0:a]loudnorm=I={self.au['court_lufs']}:TP=-1.5:LRA=11,aresample=48000,"
                  f"aformat=channel_layouts=stereo,apad,atrim=0:{d:.3f}[a]")
        run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc), "-map", f"[{cur}]", "-map", "[a]",
             "-t", f"{d:.3f}", *self.venc(), out.name], cwd=self.work)
        return out

    def seg_freeze(self, t_src, out, text):
        """1 s freeze on the frame where the sentence is said, red sentence text, low hit."""
        fr = self.work / (out.stem + "_f.png")
        run(["ffmpeg", "-y", "-ss", f"{max(0, t_src - 0.04):.3f}", "-i", self.source, "-frames:v", "1",
             "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2", fr])
        txt = self.gfx.sentence_text(text, out.stem + "_s.png")
        d = self.t["sentence_freeze_s"]
        run(["ffmpeg", "-y", "-loop", "1", "-t", f"{d}", "-i", fr, "-loop", "1", "-t", f"{d}", "-i", txt, "-i", self.hit,
             "-filter_complex", f"[0:v][1:v]overlay=0:0,fps=30,format=yuv420p[v];"
                                f"[2:a]volume={self.au['hit_db']}dB,aresample=48000,apad,atrim=0:{d}[a]",
             "-map", "[v]", "-map", "[a]", "-t", f"{d}", *self.venc(), out])
        return out

    def seg_still(self, png, d, out, music=True, fade=0.3):
        """A full-screen card (chapter card / end screen) for d seconds, music bed or silence."""
        mi = self._music_input(d) if music else None
        inputs = ["-loop", "1", "-t", f"{d:.3f}", "-i", png]
        fc = [f"[0:v]fps=30,format=yuv420p,fade=t=in:st=0:d={fade},fade=t=out:st={d - fade:.3f}:d={fade}[v]"]
        if mi:
            inputs += mi
            fc.append(f"[1:a]loudnorm=I={self._music_level()}:TP=-2,aresample=48000,aformat=channel_layouts=stereo,"
                      f"atrim=0:{d:.3f},afade=t=in:d=0.4,afade=t=out:st={max(0, d - 0.6):.3f}:d=0.6[a]")
        else:
            inputs += ["-f", "lavfi", "-t", f"{d:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
            fc.append("[1:a]anull[a]")
        run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]", "-t", f"{d:.3f}",
             *self.venc(), out])
        return out

    def seg_sting(self, out):
        d = self.t["logo_sting_s"]
        png = self.gfx.logo_frame("logo.png")
        run(["ffmpeg", "-y", "-loop", "1", "-t", f"{d}", "-i", png, "-i", self.whoosh, "-filter_complex",
             f"[0:v]scale=w='2*trunc(960*(1.06-0.06*min(1,t/{d})))':h='2*trunc(540*(1.06-0.06*min(1,t/{d})))':eval=frame,"
             f"crop=1920:1080:(iw-1920)/2:(ih-1080)/2,fps=30,format=yuv420p,fade=t=in:st=0:d=0.4,fade=t=out:st={d - 0.35}:d=0.35[v];"
             f"[1:a]volume={self.au['whoosh_db']}dB,aresample=48000,apad,atrim=0:{d}[a]",
             "-map", "[v]", "-map", "[a]", "-t", f"{d}", *self.venc(), out])
        return out

    def stills_for(self, i):
        """Source times for narration stills: frames from the next clip in the script (else the previous one)."""
        nxt = next((x for x in self.items[i + 1:] if x["kind"] in ("clip", "cold_open")), None)
        prv = next((x for x in reversed(self.items[:i]) if x["kind"] in ("clip", "cold_open")), None)
        c = nxt or prv
        if not c:
            return [self.source_len / 2 if self.source_len else 1.0]
        return [c["a"] + (c["b"] - c["a"]) * f for f in (0.15, 0.5, 0.85, 0.3, 0.7, 0.05, 0.95)]

    def seg_narration(self, x, i, voice, out, *, music=True, lower=None, broll=None):
        """A V block: stills from the hearing (or the b-roll clip) pushed 100->108 %, a new picture every 6-8 s with an
        8-frame cross-dissolve, the Sovereign Files voice, music bed under it."""
        vd = dur(voice)
        d = vd + 0.35
        xf = self.t["crossfade_frames"] / 30.0
        lo, hi = self.t["still_every_s"]
        n = max(1, math.ceil(d / hi)) if d > hi else 1
        while n > 1 and (d + (n - 1) * xf) / n < lo:
            n -= 1
        inputs, fc = [], []
        z0, z1 = self.t["still_push"]
        if broll:
            inputs += ["-stream_loop", "-1", "-i", broll]
            fc.append(f"[0:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,fps=30,setsar=1,"
                      f"trim=0:{d:.3f},setpts=PTS-STARTPTS,format=yuv420p[vv]")
            vin = 1
        else:
            times = self.stills_for(i)
            L = (d + (n - 1) * xf) / n
            for k in range(n):
                t = times[k % len(times)]
                png = self.work / f"{out.stem}_st{k}.png"
                run(["ffmpeg", "-y", "-ss", f"{t:.3f}", "-i", self.source, "-frames:v", "1", "-vf",
                     "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2", png])
                inputs += ["-i", png]
                N = int(round(L * 30))
                fc.append(f"[{k}:v]scale=3840:2160,zoompan=z='{z0}+{z1 - z0}*on/{max(1, N - 1)}':"
                          f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={N}:s=1920x1080:fps=30,setsar=1,format=yuv420p[s{k}]")
            cur = "s0"
            for k in range(1, n):
                off = k * (L - xf)
                fc.append(f"[{cur}][s{k}]xfade=transition=fade:duration={xf:.3f}:offset={off:.3f}[x{k}]")
                cur = f"x{k}"
            fc.append(f"[{cur}]trim=0:{d:.3f},setpts=PTS-STARTPTS[vv]")
            vin = n
        cur = "vv"
        if lower:
            png, w, _h = lower
            sl, ld = self.t["lower_third_slide_s"], self.t["lower_third_s"]
            inputs += ["-i", png]
            fc.append(f"[{cur}][{vin}:v]overlay=x='if(lt(t,{sl}),-{w}+({w}+80)*t/{sl},80)':y=820:"
                      f"enable='between(t,0,{ld})'[lt]")
            cur, vin = "lt", vin + 1
        inputs += ["-i", voice]
        va = vin
        fc.append(f"[{va}:a]loudnorm=I={self.au['voice_lufs']}:TP=-1.5:LRA=11,aresample=48000,"
                  f"aformat=channel_layouts=stereo,apad,atrim=0:{d:.3f}[vo]")
        mi = self._music_input(d) if music else None
        if mi:
            inputs += mi
            fc.append(f"[{va + 1}:a]loudnorm=I={self._music_level()}:TP=-2,aresample=48000,aformat=channel_layouts=stereo,"
                      f"atrim=0:{d:.3f},afade=t=in:d=0.4,afade=t=out:st={max(0, d - 0.5):.3f}:d=0.5[mu];"
                      "[vo][mu]amix=inputs=2:normalize=0:duration=first[a]")
        else:
            fc.append("[vo]anull[a]")
        run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc), "-map", f"[{cur}]", "-map", "[a]",
             "-t", f"{d:.3f}", *self.venc(), out])
        return out

    # ------------------------------------------------------------------ the whole video
    def render(self, out_name=None):
        voice = self.voice_files()
        parts, chapters = [], []
        clock = 0.0
        pending = {"lower": None, "speaker": None, "key": False, "sentence": None, "broll": None}
        blurs = [(x["a"], x["b"]) for x in self.items if x["kind"] == "blur"]
        cards = self.v.get("chapter_cards")
        prev_content = None
        setup_done = False                          # hearing_cut: music only under the setup (V blocks before the 1st clip)
        k = 0

        def add(p, title=None):
            nonlocal clock
            if title:
                chapters.append((clock, title))
            parts.append(p)
            clock += dur(p)

        for i, x in enumerate(self.items):
            if self.test60 and clock >= 60:
                break
            kind = x["kind"]
            k += 1
            stem = self.work / f"p{k:03d}_{kind}.mp4"
            if kind == "label":
                if cards and (prev_content != "v" or not chapters or chapters[-1][1] == "Cold open"):
                    png = self.gfx.chapter_card(x["text"], f"card{k}.png")
                    add(self.seg_still(png, self.t["chapter_card_s"], stem, music=self.v["music"] == "narration"),
                        title=x["text"])
                else:
                    pending["lower"] = self.gfx.lower_third(x["text"], f"lt{k}.png")
                    if not cards and not any(c[1] == "Setup" for c in chapters):
                        chapters.append((clock, "Setup"))
            elif kind == "charge":
                pending["lower"] = self.gfx.lower_third(x["text"], f"lt{k}.png", kind="charge")
            elif kind == "speaker":
                pending["speaker"] = self.gfx.speaker_tag(x["text"], f"sp{k}.png")
            elif kind == "key":
                pending["key"] = True
            elif kind == "sentence":
                pending["sentence"] = x["text"]
            elif kind == "broll":
                f = next((p for p in (self.job / "broll").glob("*") if p.stem.lower() == x["text"].lower()), None) \
                    if (self.job / "broll").exists() else None
                pending["broll"] = f
            elif kind in ("cold_open", "clip"):
                a, b = x["a"], x["b"]
                if self.test60:
                    b = min(b, a + max(3.0, 60 - clock + 1))
                bl = [(max(0, s - a), min(b, e) - a) for s, e in blurs if e > a and s < b]
                if kind == "cold_open":
                    add(self.seg_clip(a, b, stem, blur=bl), title="Cold open")
                else:
                    if not cards and setup_done is False:
                        setup_done = True
                        chapters.append((clock, "The hearing"))
                    sent = pending["sentence"]
                    if sent:
                        ts = self.locate_sentence(sent, a, b)
                        if ts - a >= 0.5:
                            add(self.seg_clip(a, ts, stem, speaker=pending["speaker"], key=pending["key"],
                                              lower=pending["lower"], blur=bl))
                        add(self.seg_freeze(ts, self.work / f"p{k:03d}_freeze.mp4", sent), title="The sentence")
                        if b - ts >= 0.5:
                            bl2 = [(max(0, s - ts), min(b, e) - ts) for s, e in blurs if e > ts and s < b]
                            add(self.seg_clip(ts, b, self.work / f"p{k:03d}_after.mp4", blur=bl2))
                    else:
                        add(self.seg_clip(a, b, stem, speaker=pending["speaker"], key=pending["key"], lower=pending["lower"],
                                          blur=bl))
                    pending.update(lower=None, speaker=None, key=False, sentence=None)
                prev_content = kind
            elif kind == "v":
                vf = voice.get(x["n"])
                if vf is None:
                    raise RuntimeError(f"V{x['n']}: no voice file")
                music = self.v["music"] == "narration" or (self.v["music"] == "setup" and not setup_done)
                add(self.seg_narration(x, i, vf, stem, music=music, lower=pending["lower"], broll=pending["broll"]))
                pending.update(lower=None, broll=None)
                if x["n"] == 1:
                    add(self.seg_sting(self.work / f"p{k:03d}_sting.mp4"))
                prev_content = "v"
            elif kind == "end":
                png = self.gfx.end_screen("end.png")
                add(self.seg_still(png, self.v["end_screen_s"], stem, music=bool(self.music)), title="End")
        name = out_name or S.export_name(self.date, self.variant, self.defendant or self.job.name)
        final = self.job / name
        self._join(parts, final, cut=60.0 if self.test60 else None)
        chap = "\n".join(f"{int(t // 60)}:{int(t % 60):02d} {title}" for t, title in chapters if not self.test60 or t < 60)
        (self.job / (Path(name).stem + "_chapters.txt")).write_text(chap + "\n", encoding="utf-8")
        if self.thumb and self.source:
            run(["ffmpeg", "-y", "-ss", f"{S.sec(self.thumb):.3f}", "-i", self.source, "-frames:v", "1",
                 self.job / (Path(name).stem + "_thumb.png")])
        return final, chap

    def _join(self, parts, final, cut=None):
        lst = self.work / "concat.txt"
        lst.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
        joined = self.work / "joined.mp4"
        run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst.name, "-c", "copy", joined.name], cwd=self.work)
        src = joined
        t = ["-t", f"{cut:.3f}"] if cut else []
        target = self.au["lufs"]
        r = subprocess.run(["ffmpeg", "-hide_banner", "-i", src, *t, "-af",
                            f"loudnorm=I={target}:TP=-1:LRA=11:print_format=json", "-f", "null", "-"],
                           capture_output=True, text=True)
        m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S)
        af = f"loudnorm=I={target}:TP=-1:LRA=11"
        if m:
            j = json.loads(m.group(0))
            af += (f":measured_I={j['input_i']}:measured_TP={j['input_tp']}:measured_LRA={j['input_lra']}"
                   f":measured_thresh={j['input_thresh']}:offset={j['target_offset']}:linear=true")
        run(["ffmpeg", "-y", "-i", src, *t, "-c:v", "copy", "-af", af + ",aresample=48000", "-c:a", "aac", "-b:a", "192k",
             "-movflags", "+faststart", final])
        return final
