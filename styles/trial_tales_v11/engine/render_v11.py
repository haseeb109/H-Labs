"""TRIAL TALES v11 renderer (styles/trial_tales_v11/engine) - owner spec of Dec 9, 2026.

Every video, same order (the first 33 s are fixed so retention can be compared):
  1. LOGO STING   0:00-0:03  3 s gold-gavel sting (made from the channel intro), no title card
  2. HOOK         0:03-0:15  10-15 s, ends before the outcome, ONE callout on the main line, music bed under it
  3. SETUP        0:15-0:33  AI voice (<= 18 s) + case card (CHARGE · MAX SENTENCE · HEARING TYPE) over the blurred case start
  4. CASE         cleaned court footage from the case call: key-phrase callouts + context overlays placed off the faces,
                  split screen (style.json visual.split_screen.mode "always" = judge | defendant for the whole hearing,
                  the competitor look of 2026-12-15; otherwise only while they trade lines), slow push-ins on the
                  visual.slow_zoom.triggers (now only the outcome line, 1.06x), red ring on a new speaker in a wide shot,
                  optional push-in after 20 s without a cut (slow_zoom.static_breaker), watermark top-right
  5. BRIDGES      in-case AI voice only at a context gap (>= 5 min apart, <= 18 s), court audio ducked to -20 dB
  6. OUTCOME      the full decision line + 2.5 s reaction hold (the case range ends there - ucf/v11.clean_case)
     (several cases: 2 s logo wipe, then slots 3-6 again)
  7. OUTRO        AI voice <= 15 s: takeaway + pointer to the next video
  8. END SCREEN   20 s: room for YouTube's next-video + subscribe elements
Composed at 1920x1080 / 30 fps, joined with loudness -14 LUFS, exported at 3840x2160 (spec export).
"""
import importlib.util
import json
import random
import re
import subprocess
import sys
from pathlib import Path

from PIL import Image

from ucf import faces as FC
from ucf import judges as J
from ucf import ov_layout as L
from ucf import speakers as SP
from ucf import timeline as TL
from ucf import tts
from ucf import v11 as V11
from ucf.render import _LOUD, AENC, AUDIO_NORM, TS, court_audio, hwdec, probe_dur, run, run_progress, still, venc
from ucf.render_ov import OVRenderer, _crop_png
from ucf.render_tt import TTRenderer
from ucf.timeutil import concat_line, fmt_dur, fmt_tc, parse_tc


def _sibling(name):
    key = f"trial_tales_v11_{name}"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, Path(__file__).with_name(f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


G = _sibling("v11_gfx")

W, H = 1920, 1080
CALLOUT_S, CONTEXT_S, POP = 3.5, 4.5, 0.2
ZOOM_AMP, ZOOM_IN, ZOOM_HOLD = 0.15, 4.0, 2.0
STATIC_MAX = 20.0
WIPE_S, END_S = 2.0, 20.0
SPLIT_W = (W - 6) // 2          # 957 + 6 px gold divider + 957
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")


def _ev(v):
    return int(round(v)) & ~1


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


class V11Renderer(OVRenderer):
    GFX_DIR = "_v11_gfx"

    def __init__(self, cfg, sources, root):
        super(TTRenderer, self).__init__(cfg, sources, root)          # Renderer base: encoder, footage log, notes
        self.use_hf = False
        self._layout = {}
        self.overlay_cache = {}
        self.v = V11.conf(cfg)
        self.gdir = self.root / cfg["work_dir"] / self.GFX_DIR
        self.gdir.mkdir(parents=True, exist_ok=True)
        self.lfile = self.gdir / "layout_cache.json"
        try:
            self.lcache = json.loads(self.lfile.read_text())
        except (OSError, ValueError):
            self.lcache = {}
        self.logo_png = self._asset("logo_file")
        wm = self.v.get("visual", {}).get("watermark", {})
        self.wm_png = G.watermark(self.logo_png, self.gdir / "wm.png", wm.get("width_ratio", 0.08), wm.get("opacity", 0.70),
                                  wm.get("corner", "top_right"))
        self.whoosh = self._make_whoosh()
        self.music = self._music_files()
        self.thumb_report = None
        self._segs = None
        self._env = {}
        self._has_audio = {}
        self._roles = {}
        tx = dict(self.v.get("text") or {})
        box = tx.get("box") or {}
        self.look = {"color": tx.get("color", "#FFFFFF"), "accent_color": tx.get("accent_color", "#FFD400"),
                     "padding_px": box.get("padding_px", 18), "opacity": box.get("opacity", 0.70)}

    # ------------------------------------------------------------------ inputs the renderer reads itself
    def segs(self):
        """The stream transcript (speaker labels, outcome line, case-start check)."""
        if self._segs is None:
            p = Path(self.cfg.get("_v11_work") or "") / "transcript.json"
            try:
                self._segs = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []
            except (OSError, ValueError):
                self._segs = []
        return self._segs

    def env(self, path):
        if str(path) not in self._env:
            try:
                self._env[str(path)] = V11.ENV.get("env") if V11.ENV.get("env") is not None else \
                    V11.audio_env(path, self.cfg.get("_v11_work"))
            except Exception:  # noqa - loudness only steers zooms / the QC silence check
                self._env[str(path)] = None
        return self._env[str(path)]

    def _make_whoosh(self):
        out = self.gdir / "soft_whoosh.wav"
        if not out.exists():
            try:
                run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=0.75:c=pink:a=0.6:r=48000",
                     "-af", "highpass=f=350,lowpass=f=3800,afade=t=in:st=0:d=0.32,afade=t=out:st=0.32:d=0.43,"
                            "aformat=sample_fmts=fltp:channel_layouts=stereo", str(out)])
            except RuntimeError:
                return None
        return out

    def _music_files(self):
        dirs = [self.cfg.get("music_folder"), str(self.root / self.cfg.get("style_dir", "") / "assets" / "music")]
        for d in dirs:
            if d and Path(d).expanduser().is_dir():
                fs = sorted(p for p in Path(d).expanduser().rglob("*") if p.suffix.lower() in AUDIO_EXT)
                if fs:
                    return fs
        return []

    def has_audio(self, path):
        k = str(path)
        if k not in self._has_audio:
            r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0",
                                k], capture_output=True, text=True)
            self._has_audio[k] = bool(r.stdout.strip())
        return self._has_audio[k]

    # ------------------------------------------------------------------ faces + speakers
    def face_samples(self, path, a, b):
        """[(t from a, [(x, y, w, h) in 1280x720 reference pixels])] every 2 s; [] when face detection is off."""
        if not FC.available():
            return []
        key = f"faces|{path}|{a:.1f}|{b:.1f}"
        if key in self.lcache:
            return [(t, [tuple(f) for f in fs]) for t, fs in self.lcache[key]]
        det = FC._detector()
        cmd = ["ffmpeg", "-loglevel", "error", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", str(path), "-an",
               "-vf", f"fps=1/2,scale={L.W}:{L.H}:flags=fast_bilinear", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        import numpy as np
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        out, n, size = [], 0, L.W * L.H * 3
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            im = Image.fromarray(np.frombuffer(buf, np.uint8).reshape(L.H, L.W, 3))
            fs = []
            try:
                if not (FC.PRECHECK and FC.no_face_likely(im)):
                    fs = [(x, y, w, h) for x, y, w, h, sc in FC._run(det, im) if sc >= FC.MIN_SCORE]
            except Exception:  # noqa - one bad frame: no faces for it
                fs = []
            out.append((n * 2.0, fs))
            n += 1
        p.wait()
        self.lcache[key] = [[t, [list(f) for f in fs]] for t, fs in out]
        try:
            self.lfile.write_text(json.dumps(self.lcache))
        except OSError:
            pass
        return out

    def speaker_lines(self, a, b):
        """[(start, end, who)] in stream time: JUDGE / DEFENDANT / LAWYER from the transcript (speaker labels)."""
        lines = [(s["start"], s.get("end", s["start"] + 2), s["text"]) for s in self.segs() if a - 1 <= s["start"] <= b]
        return [(s, e, w) for s, e, w, _t in SP.label(lines) if w]

    # ------------------------------------------------------------------ geometry
    @staticmethod
    def _cover(src, dst_w, dst_h, bias=0.18):
        return L.cover_crop(src, (0, 0, dst_w, dst_h), bias=bias)

    @staticmethod
    def _map(face, crop, dst):
        """face (1280 ref px) -> output rect through a cover crop `crop` (ref px) placed at dst (x, y, w, h)."""
        x, y, w, h = face
        cx, cy, cw, ch = crop
        sx, sy = dst[2] / cw, dst[3] / ch
        return (dst[0] + (x - cx) * sx, dst[1] + (y - cy) * sy, w * sx, h * sy)

    @staticmethod
    def _inset(r, px=7):
        """Inside the Zoom tile border (Zoom draws its green active-speaker frame there)."""
        x, y, w, h = r
        return (x + px, y + px, w - 2 * px, h - 2 * px)

    def shot_tiles(self, tpl, act, mode, jt=None, dt=None, faces=None):
        """-> [(src_rect, crop, dst)] for one shot. Split: judge left, defendant right, each crop centred on its face."""
        rects = [self._inset(r) if tpl != "1" else r for r in L.TEMPLATES[tpl]]
        if mode == "split" and jt is not None and dt is not None and max(jt, dt) < len(rects):
            out = []
            for i, x0 in ((jt, 0), (dt, SPLIT_W + 6)):
                crop = list(self._cover(rects[i], SPLIT_W, H))
                rx, ry, rw, rh = rects[i]
                fs = [f for f in faces or [] if rx <= f[0] + f[2] / 2 <= rx + rw and ry <= f[1] + f[3] / 2 <= ry + rh]
                if fs:
                    fx = max(fs, key=lambda f: f[2] * f[3])
                    crop[0] = _clamp(fx[0] + fx[2] / 2 - crop[2] / 2, rx, rx + rw - crop[2])
                out.append((rects[i], tuple(crop), (x0, 0, SPLIT_W, H)))
            return out
        i = act if act is not None and act < len(rects) else L.DEFAULT_ACTIVE.get(str(len(rects)), 0)
        crop = self._cover(rects[i], W, H)
        return [(rects[i], crop, (0, 0, W, H))]

    def faces_out(self, samples, t0, t1, tiles):
        """Face boxes (output px) seen in [t0, t1] (piece time) inside the tiles shown."""
        out = []
        for t, fs in samples:
            if not (t0 - 1.0 <= t <= t1 + 1.0):
                continue
            for f in fs:
                fx, fy = f[0] + f[2] / 2, f[1] + f[3] / 2
                for src, crop, dst in tiles:
                    cx, cy, cw, ch = crop
                    if cx <= fx <= cx + cw and cy <= fy <= cy + ch:
                        out.append(self._map(f, crop, dst))
        return out

    # ------------------------------------------------------------------ one staged piece of court footage
    @staticmethod
    def _need(p):
        """True when part `p` must be (re)made. A part left by a run that was stopped mid-encode has no index and cannot be
        read (2026-12-11 Findley: "cannot read the length of 29_case1_7335.mp4") - it is deleted and made again."""
        p = Path(p)
        if not p.exists():
            return True
        try:
            if p.stat().st_size > 1000 and probe_dur(p) > 0.05:
                return False
        except (OSError, RuntimeError):
            pass
        p.unlink(missing_ok=True)
        return True

    def stage(self, sname, a, b, out, cues=(), zooms=(), rings=(), watermark=True, music_at=None, whoosh=True,
              hook=False, prog_ui=None):
        """Court footage [a, b) of source `sname`, cut into shots (Zoom layout runs x split windows), each one encode.
        cues   : [{"s","e","png","x","y","whoosh"}] piece time
        zooms  : [{"s","e","fx","fy"}] piece time (push-in 1.00 -> 1.15 over 4 s, then held)
        rings  : [{"s","e","png","x","y"}]
        -> (out, report dict)"""
        path, a, b = self.locate(sname, a, b)
        d = b - a
        if d <= 0.05:
            raise RuntimeError(f"empty cut {a}-{b}")
        runs = self.analyse(path, a, b)
        shots = []
        for (t0, t1, lay, tpl, act) in runs:
            for s0, s1, mode, jt, dt in self._split_windows(path, a, t0, t1, tpl, runs):
                if s1 - s0 >= 0.1:
                    shots.append((s0, s1, lay, tpl, act, mode, jt, dt))
        outs = []
        rep = {"shots": len(shots), "split_s": sum(s1 - s0 for s0, s1, *_x in shots if _x[3] == "split")}
        fs = self.face_samples(path, a, b) if any(sh[5] == "split" for sh in shots) else []
        for k, (s0, s1, lay, tpl, act, mode, jt, dt) in enumerate(shots):
            f = out if len(shots) == 1 else Path(str(out).replace(".mp4", f"_s{k}.mp4"))
            if self._need(f):
                near = [x for t, ff in fs if s0 - 2 <= t <= s1 + 2 for x in ff]
                tiles = self.shot_tiles(tpl, act, mode, jt, dt, near)
                self._compose(path, a, s0, s1, tiles, cues, zooms, rings, watermark, f, music_at=music_at, whoosh=whoosh, d_total=d)
            outs.append(f)
        if len(shots) > 1:
            lst = Path(str(out).replace(".mp4", "_list.txt"))
            lst.write_text("".join(concat_line(Path(x)) for x in outs), encoding="utf-8")
            run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", out])
        return out, rep

    def _split_windows(self, path, a, t0, t1, tpl, runs):
        """Split screen while judge and defendant trade lines (within 10 s of each other) and sit in different tiles;
        back to the full frame 4 s after the alternation stops. -> [(s0, s1, mode, judge_tile, defendant_tile)]"""
        sp = (self.v.get("visual") or {}).get("split_screen") or {}
        if not sp.get("enabled", True) or len(L.TEMPLATES[tpl]) < 2:
            return [(t0, t1, "full", None, None)]
        jt, dt = self._tile_roles(path, a, runs, tpl)
        if jt is None or dt is None or jt == dt:
            return [(t0, t1, "full", None, None)]
        if sp.get("mode") == "always":     # competitor look (2026-12-15): judge | defendant for the whole hearing
            return [(t0, t1, "split", jt, dt)]
        win = float(sp.get("speech_window_seconds", 10))
        back = float(sp.get("back_after_seconds", 4))
        lines = [(s - a, e - a, w) for s, e, w in self.speaker_lines(a + t0, a + t1) if w in ("JUDGE", "DEFENDANT")]
        spans = []
        for (s1_, e1_, w1), (s2_, e2_, w2) in zip(lines, lines[1:]):
            if w1 != w2 and s2_ - e1_ <= win:
                spans.append((max(t0, s1_ - 0.3), min(t1, e2_ + back)))
        spans = [(x, y) for x, y in V11.merge_spans(spans) if y - x >= 4.0]
        if not spans:
            return [(t0, t1, "full", None, None)]
        out, cur = [], t0
        for x, y in spans:
            if x - cur >= 1.0:
                out.append((cur, x, "full", None, None))
            else:
                x = cur
            out.append((x, y, "split", jt, dt))
            cur = y
        if t1 - cur >= 0.1:
            if t1 - cur < 1.0 and out:
                out[-1] = (out[-1][0], t1) + out[-1][2:]
            else:
                out.append((cur, t1, "full", None, None))
        return out

    def _tile_roles(self, path, a, runs, tpl):
        """Which Zoom tile is the judge and which the defendant: the tile Zoom marks active (green frame, raw samples - not
        the smoothed runs, which keep the court camera small on purpose) while the transcript says JUDGE / DEFENDANT lines.
        -> (judge_tile, defendant_tile) or (None, None) when unsure."""
        d = runs[-1][1] if runs else 0.0
        key = (str(path), round(a, 1), round(d, 1), tpl)
        if key in self._roles:
            return self._roles[key]
        samples = L.sample(path, a, a + d, self.lcache)
        votes = {"JUDGE": {}, "DEFENDANT": {}}
        lines = self.speaker_lines(a, a + d)
        for t, _lay, tp, act in samples:
            if tp != tpl or act is None:
                continue
            for s, e, w in lines:
                if w in votes and s - 0.5 <= a + t <= e + 0.5:
                    votes[w][act] = votes[w].get(act, 0) + 1
        jt = max(votes["JUDGE"], key=votes["JUDGE"].get) if votes["JUDGE"] else None
        dt = max(votes["DEFENDANT"], key=votes["DEFENDANT"].get) if votes["DEFENDANT"] else None
        res = (jt, dt) if not (jt is None or dt is None or votes["JUDGE"][jt] < 1 or votes["DEFENDANT"][dt] < 1) else (None, None)
        self._roles[key] = res
        return res

    def _zoom_expr(self, zooms, s0, dr):
        """(Z, FX, FY) ffmpeg expressions in shot time t (piece time = t + s0), or None when no push-in touches the shot."""
        zs = [z for z in zooms if z["e"] > s0 and z["s"] < s0 + dr]
        if not zs:
            return None
        amp = min(float((self.v.get("visual") or {}).get("slow_zoom", {}).get("to", 1.15)) - 1.0, 0.20)
        z_e, fx_e, fy_e = "1", "0.5", "0.42"
        for z in sorted(zs, key=lambda z: -z["s"]):
            s, e = z["s"] - s0, z["e"] - s0
            dz = max(3.0, min(5.0, z.get("dz", ZOOM_IN)))
            cond = f"between(t,{s:.3f},{e:.3f})"
            z_e = f"if({cond},1+{amp:.3f}*min(1,(t-({s:.3f}))/{dz:.2f}),{z_e})"
            fx_e = f"if({cond},{_clamp(z['fx'], 0.05, 0.95):.3f},{fx_e})"
            fy_e = f"if({cond},{_clamp(z['fy'], 0.05, 0.95):.3f},{fy_e})"
        return z_e, fx_e, fy_e

    def _compose(self, path, a, s0, s1, tiles, cues, zooms, rings, watermark, out, *, music_at=None, whoosh=True, d_total=0.0):
        dr = s1 - s0
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{a + s0:.3f}", "-t", f"{dr:.3f}", *hwdec(), "-i", str(path)]
        n_in = 1
        fc = []
        nt = len(tiles)
        fc.append("[0:v]fps=30" + (f",split={nt}" + "".join(f"[t{i}]" for i in range(nt)) if nt > 1 else "[t0]"))
        for i, (src, crop, dst) in enumerate(tiles):
            cx, cy, cw, ch = crop
            fc.append(f"[t{i}]crop=w='{cw:.2f}*iw/1280':h='{ch:.2f}*ih/720':x='{cx:.2f}*iw/1280':y='{cy:.2f}*ih/720',"
                      f"scale={dst[2]}:{dst[3]}:flags=lanczos,setsar=1[c{i}]")
        if nt == 2:
            fc.append("[c0]pad=963:1080:0:0:color=0xC9A227[c0p];[c0p][c1]hstack=2[base]")
        else:
            fc.append("[c0]null[base]")
        cur = "base"
        zx = self._zoom_expr(zooms, s0, dr)
        if zx:
            z_e, fx_e, fy_e = zx
            # crop reads the link size once, so x / y are computed from the same zoom expression (frame size = 1920*Z)
            fc.append(f"[{cur}]scale=w='2*trunc(960*({z_e}))':h='2*trunc(540*({z_e}))':eval=frame:flags=bicubic,"
                      f"crop={W}:{H}:x='(2*trunc(960*({z_e}))-{W})*({fx_e})':y='(2*trunc(540*({z_e}))-{H})*({fy_e})'[zm]")
            cur = "zm"
        layers = []
        for ly in list(cues) + list(rings):
            s, e = ly["s"] - s0, ly["e"] - s0
            if e <= 0.05 or s >= dr:
                continue
            layers.append(dict(ly, s=s, e=e))
        if watermark and self.wm_png:
            layers.insert(0, {"png": self.wm_png, "x": 0, "y": 0, "s": -1.0, "e": dr + 1.0, "static": True})
        for ly in layers:
            png, ox, oy = (_crop_png(ly["png"]) if ly.get("static") else (Path(ly["png"]), ly["x"], ly["y"]))
            if ly.get("static"):
                ox, oy = ox + ly.get("x", 0), oy + ly.get("y", 0)
            cmd += ["-i", str(png)]
            j = n_in
            n_in += 1
            s0_, e0_ = max(ly["s"], 0.0), min(ly["e"], dr)
            chain = still(j, dr, f"st{j}", "yuva420p") + f";[st{j}]null"
            if not ly.get("static"):
                if ly["s"] > 0.0:
                    chain += f",fade=t=in:st={s0_:.3f}:d={POP:.2f}:alpha=1"
                if ly["e"] < dr:
                    chain += f",fade=t=out:st={max(s0_, e0_ - POP):.3f}:d={POP:.2f}:alpha=1"
            fc.append(chain + f"[l{j}]")
            fc.append(f"[{cur}][l{j}]overlay=x={int(ox)}:y={int(oy)}:format=auto:enable='between(t,{s0_:.3f},{e0_:.3f})'[o{j}]")
            cur = f"o{j}"
        fc.append(f"[{cur}]format=yuv420p[vout]")
        # audio: cleaned court sound + a soft whoosh under every callout (-18 dB) + the music bed (hook only)
        if self.has_audio(path):
            fc.append(f"[0:a]{court_audio(self.cfg)}[ca]")
        else:
            cmd += ["-f", "lavfi", "-t", f"{dr:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
            fc.append(f"[{n_in}:a]{AUDIO_NORM}[ca]")
            n_in += 1
        mix = ["[ca]"]
        if whoosh and self.whoosh:
            wdb = float((self.v.get("audio") or {}).get("whoosh_db", -18))
            for q, ly in enumerate(c for c in cues if c.get("whoosh") and 0 <= c["s"] - s0 < dr):
                cmd += ["-i", str(self.whoosh)]
                ms = int(max(0.0, ly["s"] - s0) * 1000)
                fc.append(f"[{n_in}:a]adelay={ms}|{ms},volume={wdb}dB,{AUDIO_NORM}[w{q}]")
                mix.append(f"[w{q}]")
                n_in += 1
        if music_at is not None and self.music:
            m_in = self._music_input(cmd, music_at, dr)
            if m_in is not None:
                fc.append(f"[{n_in}:a]{AUDIO_NORM},volume={self._music_db(-26)}dB,afade=t=in:st=0:d=0.6,"
                          f"afade=t=out:st={max(0.0, dr - 1.0):.2f}:d=1.0[mu]")
                mix.append("[mu]")
                n_in += 1
        if len(mix) > 1:
            fc.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=first,{AUDIO_NORM}[aout]")
        else:
            fc.append(f"[ca]anull[aout]")
        cmd += ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]", "-t", f"{dr:.3f}",
                *venc(self.enc), *AENC, *TS, str(out)]
        if dr > 90:
            run_progress(cmd, dr, f"    rendering {Path(out).name}")
        else:
            run(cmd)

    # ------------------------------------------------------------------ music bed
    def _music_db(self, default):
        return float((self.v.get("audio") or {}).get("music_under_voice_db", default))

    def _music_input(self, cmd, at, dur):
        """-stream_loop -1 -ss <offset> -i <track>: one track per video, the bed continues across segments."""
        if not self.music:
            return None
        track = self.music[self._music_pick % len(self.music)]
        try:
            tl = probe_dur(track)
        except Exception:  # noqa - unreadable music file: no bed
            return None
        off = (at % tl) if tl > 1 else 0.0
        cmd += ["-stream_loop", "-1", "-ss", f"{off:.3f}", "-t", f"{dur + 0.5:.3f}", "-i", str(track)]
        return True

    # ------------------------------------------------------------------ AI voice over blurred footage
    def vo_over(self, sname, t, wav, out, *, layers=(), music_at=None, duck=True, lead=None, fade_out=False, tempo=1.0):
        """Blurred, darkened footage from t (whole frame) + AI voice + court sound ducked to -20 dB + music bed (-24 dB)."""
        lead = self.cfg["vo_lead"] if lead is None else lead
        vd = probe_dur(wav) / max(tempo, 0.01)
        dur = vd + lead + self.cfg["vo_tail"]
        path, t, _b = self.locate(sname, max(0.0, t), max(0.0, t) + dur)
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-t", f"{dur:.3f}", *hwdec(), "-i", str(path), "-i", str(wav)]
        n_in = 2
        try:
            r0 = self.analyse(path, t, t + min(dur, 4.0))[0]
            _src, (cx, cy, cw, ch), _dst = self.shot_tiles(r0[3], r0[4], "full")[0]
        except Exception:  # noqa - unknown layout: the whole frame
            cx, cy, cw, ch = 0, 0, 1280, 720
        fc = [f"[0:v]fps=30,crop=w='{cw:.2f}*iw/1280':h='{ch:.2f}*ih/720':x='{cx:.2f}*iw/1280':y='{cy:.2f}*ih/720',"
              "scale=480:270,gblur=sigma=2.8,scale=1920:1080:flags=bicubic,colorchannelmixer=rr=.5:gg=.5:bb=.5,setsar=1[bg]"]
        cur = "bg"
        lys = list(layers) + ([{"png": self.wm_png, "x": 0, "y": 0, "s": 0, "e": dur}] if self.wm_png else [])
        for ly in lys:
            png, ox, oy = _crop_png(ly["png"])
            cmd += ["-i", str(png)]
            j = n_in
            n_in += 1
            chain = still(j, dur, f"st{j}", "yuva420p") + f";[st{j}]null"
            if ly.get("s", 0) > 0:
                chain += f",fade=t=in:st={ly['s']:.2f}:d=0.4:alpha=1"
            fc.append(chain + f"[l{j}]")
            fc.append(f"[{cur}][l{j}]overlay=x={ox}:y={oy}:format=auto[o{j}]")
            cur = f"o{j}"
        vt = f",fade=t=out:st={max(0.0, dur - 0.9):.2f}:d=0.9" if fade_out else ""
        fc.append(f"[{cur}]format=yuv420p{vt}[vout]")
        ms = int(lead * 1000)
        tp = f",atempo={tempo:.3f}" if abs(tempo - 1.0) > 0.005 else ""
        fc.append(f"[1:a]{AUDIO_NORM}{tp},adelay={ms}|{ms},apad[vo]")
        mix = ["[vo]"]
        if duck and self.has_audio(path):
            fc.append(f"[0:a]{court_audio(self.cfg)},volume={float((self.v.get('audio') or {}).get('court_duck_db', -20))}dB[ct]")
            mix.append("[ct]")
        if music_at is not None and self.music and self._music_input(cmd, music_at, dur):
            fc.append(f"[{n_in}:a]{AUDIO_NORM},volume={self._music_db(-24)}dB,afade=t=in:st=0:d=0.8,"
                      f"afade=t=out:st={max(0.0, dur - 1.0):.2f}:d=1.0[mu]")
            mix.append("[mu]")
            n_in += 1
        at = f",afade=t=out:st={max(0.0, dur - 0.9):.2f}:d=0.9" if fade_out else ""
        fc.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=first,{AUDIO_NORM}{at}[aout]")
        run(cmd + ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]", "-t", f"{dur:.3f}",
                   *venc(self.enc), *AENC, *TS, str(out)])
        return out, dur

    def card_still(self, png, dur, out, *, music_at=None, fade_out=False, whoosh=False, slide=False):
        """A full-frame PNG for `dur` s (end screen / logo wipe) with the music bed or silence."""
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(png)]
        n_in = 1
        if slide:      # logo wipe: the panel slides in from the right, holds, leaves to the left
            vf = (f"color=c=black:s={W}x{H}:r=30:d={dur:.3f}[k];" + still(0, dur, "p") +
                  f";[k][p]overlay=x='if(lt(t,0.45),{W}-{W}*t/0.45,if(gt(t,{dur - 0.45:.2f}),-{W}*(t-{dur - 0.45:.2f})/0.45,0))':y=0,"
                  "format=yuv420p[vout]")
        else:
            vt = f",fade=t=out:st={max(0.0, dur - 1.0):.2f}:d=1.0" if fade_out else ""
            vf = still(0, dur, "p") + f";[p]fade=t=in:st=0:d=0.4{vt},format=yuv420p[vout]"
        fc = [vf]
        mix = []
        if music_at is not None and self.music and self._music_input(cmd, music_at, dur):
            fc.append(f"[{n_in}:a]{AUDIO_NORM},volume={self._music_db(-24) + 6:.1f}dB,afade=t=in:st=0:d=0.5,"
                      f"afade=t=out:st={max(0.0, dur - 2.0):.2f}:d=2.0[mu]")
            mix.append("[mu]")
            n_in += 1
        if whoosh and self.whoosh:
            cmd += ["-i", str(self.whoosh)]
            fc.append(f"[{n_in}:a]volume=-12dB,{AUDIO_NORM}[wh]")
            mix.append("[wh]")
            n_in += 1
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        fc.append(f"[{n_in}:a]{AUDIO_NORM}[sil]")
        mix.append("[sil]")
        fc.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=longest,atrim=0:{dur:.3f},{AUDIO_NORM}[aout]")
        run(cmd + ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]", "-t", f"{dur:.3f}",
                   *venc(self.enc), *AENC, *TS, str(out)])
        return out

    # ------------------------------------------------------------------ on-screen text placement
    def place(self, png, w, h, faces):
        """Lower third (centred) -> top -> 80 % on the side with the least face area. -> (x, y, scale, face_hit)."""
        mx, my = 0.05 * W, 0.05 * H

        def hits(x, y, ww, hh):
            area = 0.0
            for fx, fy, fw, fh in faces:
                ix = max(0, min(x + ww, fx + fw + mx) - max(x, fx - mx))
                iy = max(0, min(y + hh, fy + fh + my) - max(y, fy - my))
                area += ix * iy
            return area
        low = ((W - w) // 2, H - 120 - h)
        if not hits(*low, w, h):
            return low[0], low[1], 1.0, False
        top = ((W - w) // 2, 150 if (W - w) // 2 + w > W - 200 else 60)
        if not hits(*top, w, h):
            return top[0], top[1], 1.0, False
        sw, sh = int(w * 0.8), int(h * 0.8)
        opts = [(40, H - 120 - sh), (W - 40 - sw, H - 120 - sh), (40, 150), (W - 40 - sw, 150)]
        best = min(opts, key=lambda xy: hits(xy[0], xy[1], sw, sh))
        return best[0], best[1], 0.8, hits(best[0], best[1], sw, sh) > 0

    # ------------------------------------------------------------------ one video
    def render_video(self, plan, video, outdir, tts_cache, ui=print):
        by_id = {c["id"]: c for c in plan["cases"]}
        outdir = Path(outdir)
        work = outdir / "_work"
        work.mkdir(parents=True, exist_ok=True)
        cfg = self.cfg
        ids = video["case_ids"]
        vc = [by_id[i] for i in ids]
        default_src = plan["source_file"]
        srcname = lambda c: c.get("source_file") or default_src      # noqa: E731
        self._music_pick = int(video.get("n", 0) or 0) + random.Random(str(plan.get("source_file"))).randint(0, 97)
        stats = {"voice_clips": [], "bridge_gaps": [], "case_start_offsets": [], "outcome_hold": [],
                 "overlay_report": {"callouts": 0, "context": 0, "face_hits": 0, "overlaps": 0, "callout_ok": True},
                 "max_silence": 0.0, "max_static": 0.0, "title_card": False, "music_under_court": False}
        segfiles, seg = self._segments()
        texts = {}

        # ---- voices (every clip <= 18 s; the outro <= 15 s)
        ui("  voice (setup / bridges / outro, clips <= 18 s)...")
        brs = {b.get("after_case_id"): b for b in video.get("bridges") or []}
        setup_txt = [(video.get("vo1") or {}).get("text", "")] + [(brs.get(ids[i - 1]) or {}).get("text", "") for i in range(1, len(ids))]
        setup_clips = [tts.synth_clips(t, tts_cache, cfg, ui) if t.strip() else [] for t in setup_txt]
        expl = {}
        for x in video.get("explainers") or []:
            tc = V11._sec(x.get("tc"))
            c = next((c for c in vc if parse_tc(c["in"]) <= (tc or -1) <= parse_tc(c["out"])), None)
            if c and (x.get("text") or "").strip():
                expl.setdefault(c["id"], []).append((tc, tts.synth_clips(x["text"], tts_cache, cfg, ui), x["text"]))
        outro_clips = tts.synth_clips((video.get("vo_final") or {}).get("text", ""), tts_cache, cfg, ui)
        outro_d = sum(probe_dur(w) for w in outro_clips)
        o_max = float((self.v.get("outro") or {}).get("max_seconds", 15))
        tempo = min(1.12, outro_d / (o_max - 0.4)) if outro_d > o_max - 0.4 else 1.0
        for cl in setup_clips + [cl for v_ in expl.values() for _t, cl, _x in v_] + [outro_clips]:
            stats["voice_clips"] += [round(probe_dur(w), 2) for w in cl]

        # ---- 1. logo sting (<= 3 s, no title card)
        p = work / "00_sting.mp4"
        if self._need(p):
            self.ov_sting(p, 3.0)
        seg("sting", p)
        stats["sting_seconds"] = probe_dur(p)
        music_t = [0.0]

        # ---- 2. hook (10-15 s, ends before the outcome, one callout on the main line)
        lead_c = vc[0]
        hk = video.get("hook") or {}
        ha, hb = parse_tc(hk["in"]), parse_tc(hk["out"])
        p = work / "01_hook.mp4"
        if self._need(p):
            ui("  hook...")
            png, w, h = G.text_box(hk.get("headline") or "", (V11.trim_phrase(hk.get("headline") or "")[1] or ""),
                                   self.gdir / f"hook_{video['n']}.png", look=self.look)
            main = next((s["start"] - ha for s in self.segs() if ha <= s["start"] < hb and
                         V11.words_said(hk.get("headline"), [s], s["start"], 1.0) >= 0.5), 0.6)
            main = _clamp(main, 0.3, max(0.3, hb - ha - CALLOUT_S))
            path, a_, _b = self.locate(srcname(lead_c), ha, hb)
            fs = self.face_samples(path, a_, a_ + (hb - ha))
            x, y, sc, hit = self.place(png, w, h, self.faces_out(fs, main, main + CALLOUT_S, self.shot_tiles("1", 0, "full")))
            if sc != 1.0:
                png, w, h = G.text_box(hk.get("headline") or "", V11.trim_phrase(hk.get("headline") or "")[1] or "",
                                       self.gdir / f"hook_{video['n']}_s.png", scale=sc, look=self.look)
            self.stage(srcname(lead_c), ha, hb, p, cues=[{"s": main, "e": main + CALLOUT_S, "png": png, "x": x, "y": y, "whoosh": True}],
                       zooms=[{"s": main, "e": hb - ha, "fx": 0.5, "fy": 0.42}], watermark=False, music_at=music_t[0])
        seg("hook", p, src=srcname(lead_c), a=ha, b=hb)
        stats["hook_seconds"] = probe_dur(p)
        res_words = set()
        for c in vc[:1]:
            res_words = {w for w in re.findall(r"[a-z0-9]+", str((c.get("result") or {}).get("sentence", "")).lower()) if len(w) > 3}
        hook_txt = " ".join(s["text"] for s in self.segs() if ha <= s["start"] < hb).lower()
        stats["hook_outcome_words"] = sorted(res_words & set(re.findall(r"[a-z0-9]+", hook_txt))) if \
            len(res_words & set(re.findall(r"[a-z0-9]+", hook_txt))) >= 2 or V11.OUTCOME.search(hook_txt) else []
        music_t[0] += stats["hook_seconds"]

        # ---- on-screen text of the whole video (stream time), placed per piece below
        callouts = V11.plan_callouts(video, vc, self.segs(), self.env(self.src(default_src)["path"]) if self.segs() else None, cfg)
        context = V11.plan_context(video, vc, self.segs(), cfg)
        cues_log = []
        k = 2
        prev_expl_out = None
        for i, c in enumerate(vc):
            sname = srcname(c)
            cid = c["id"]
            # ---- 3. setup voice + case card
            types = c.get("case_types") or []
            labels = [V11.CASE_TYPES.get(x, "") for x in types if V11.CASE_TYPES.get(x)]
            hearing = next((x for x in labels if x.lower() != str(c.get("facing") or "").strip().lower()), "") or \
                (labels[0] if labels else "HEARING")
            if hearing.lower() == str(c.get("facing") or "").strip().lower():
                hearing = " · ".join(labels[1:]) or ""
            card = G.case_card([c.get("charge") or "", c.get("facing") or "", hearing], self.logo_png, self.gdir / f"card_{cid}.png")
            a_in = parse_tc(c["in"])
            for q, w in enumerate(setup_clips[i]):
                p = work / f"{k:02d}_setup{cid}_{q}.mp4"
                if self._need(p):
                    ui(f"  setup voice + case card: case {cid}")
                    self.vo_over(sname, a_in, w, p, layers=[{"png": card, "s": 0.0}], music_at=music_t[0])
                seg("setup", p, case_id=cid, src=sname, a=a_in, b=a_in + probe_dur(p), text=setup_txt[i] if q == 0 else "")
                music_t[0] += probe_dur(p)
                k += 1
            # ---- 4. the case, cut at its explainers
            parts = TL.case_parts(c, cfg["cut_pad_out"])
            if parts:
                parts[0] = (max(0.0, parts[0][0] - cfg["cut_pad_in"]), parts[0][1])
            stops = sorted(expl.get(cid, []), key=lambda x: x[0])
            pieces = []
            for pa, pb in parts:
                cur = pa
                for tc, cl, tx in stops:
                    if cur - 1.0 <= tc < pb and not any(x[0] == "explainer" and x[1] == tc for x in pieces):
                        if tc - cur >= 1.0:
                            pieces.append(("case", cur, tc))
                            cur = tc
                        pieces.append(("explainer", cur, cl, tx))
                pieces.append(("case", cur, pb))
            # case start check (QC): the call-out within 2 s of the first frame
            rx = J.start_re(cfg)
            first = parts[0][0] if parts else a_in
            call = next((s["start"] for s in self.segs() if a_in - 3 <= s["start"] <= a_in + 30 and
                         (rx.search(s["text"]) or re.search(self.v.get("case_rules", {}).get("start_marker_regex", r"(?i)\bcalling\b"), s["text"]))), None)
            stats["case_start_offsets"].append(None if call is None else round(abs(call - first), 2))
            oe = V11.outcome_end(c, self.segs())
            stats["outcome_hold"].append(None if oe is None else round(parse_tc(c["out"]) - oe, 2))
            path0 = self.src(sname)["path"]
            env = self.env(path0)
            moments = [V11._sec(m.get("tc")) for m in video.get("moments") or []
                       if isinstance(m, dict) and m.get("kind") in ("outburst", "crying", "shouting", "walk_out", "outcome")]
            seen_who = set()
            for pc in pieces:
                if pc[0] == "explainer":
                    _k, tc, cl, tx = pc
                    for q, w in enumerate(cl):
                        p = work / f"{k:02d}_expl{cid}_{int(tc)}_{q}.mp4"
                        if self._need(p):
                            ui(f"  explainer voice at {fmt_tc(tc, False)}")
                            kick = G.kicker("What you need to know", self.gdir / "kicker.png")
                            self.vo_over(sname, tc, w, p, layers=[{"png": kick, "s": 0.2}], music_at=music_t[0])
                        seg("explainer", p, case_id=cid, src=sname, a=tc, b=tc, text=tx if q == 0 else "")
                        k += 1
                    continue
                _k, pa, pb = pc
                p = work / f"{k:02d}_case{cid}_{int(pa)}.mp4"
                cues, zooms, rings, rep = self._piece_layers(c, sname, pa, pb, callouts, context, moments, oe, seen_who, video["n"])
                cues_log += rep["log"]
                for key in ("face_hits", "overlaps"):
                    stats["overlay_report"][key] += rep[key]
                stats["max_static"] = max(stats["max_static"], rep["max_static"])
                stats["max_silence"] = max(stats["max_silence"], self._max_silence(env, pa, pb, oe))
                if self._need(p):
                    ui(f"  case {cid}: {fmt_dur(pb - pa)} ({len(cues)} text, {len(zooms)} push-ins)")
                    self.stage(sname, pa, pb, p, cues=cues, zooms=zooms, rings=rings, watermark=True)
                seg("case", p, case_id=cid, src=sname, a=pa, b=pb)
                k += 1
            # ---- logo wipe between cases
            if i < len(vc) - 1:
                p = work / f"{k:02d}_wipe{cid}.mp4"
                if self._need(p):
                    self.card_still(G.wipe_panel(self.logo_png, self.gdir / "wipe.png"), WIPE_S, p, whoosh=True, slide=True)
                seg("wipe", p)
                k += 1
        n_call = sum(1 for x in cues_log if x["kind"] == "callout")
        stats["overlay_report"]["callouts"] = n_call
        stats["overlay_report"]["context"] = sum(1 for x in cues_log if x["kind"] != "callout")
        case_secs = sum(TL.case_len(c) for c in vc)
        stats["overlay_report"]["callout_ok"] = n_call >= int(case_secs // 300)
        # explainer spacing (output time) for the voice gate
        rows_tmp = self._timeline_rows(segfiles)
        ex_t = [r["start"] for r in rows_tmp if r["kind"] == "explainer" and r.get("text")]
        stats["bridge_gaps"] = [round(b - a, 1) for a, b in zip(ex_t, ex_t[1:])]

        # ---- 7. outro (<= 15 s) over the end of the last case
        last = vc[-1]
        lo = parse_tc(last["out"])
        for q, w in enumerate(outro_clips):
            p = work / f"{k:02d}_outro_{q}.mp4"
            dur_ = probe_dur(w) / tempo + cfg["vo_lead"] + cfg["vo_tail"]
            if self._need(p):
                ui("  outro voice...")
                self.vo_over(srcname(last), max(parse_tc(last["in"]), lo - dur_ - 1.0), w, p, music_at=music_t[0], tempo=tempo)
            seg("vo_final", p, case_id=last["id"], src=srcname(last), a=lo - dur_, b=lo,
                text=(video.get("vo_final") or {}).get("text", "") if q == 0 else "")
            k += 1
        # ---- 8. end screen (20 s)
        p = work / f"{k:02d}_end.mp4"
        if self._need(p):
            self.card_still(G.end_screen(self.logo_png, self.gdir / "end.png"), float(self.v.get("end_screen_seconds", END_S)), p,
                            music_at=music_t[0], fade_out=True)
        seg("end", p)

        rows = self._timeline_rows(segfiles)
        final = self._join(work, segfiles, outdir, ui)
        tl = self._tl(rows)
        self._footage_log(video, rows, default_src)
        try:
            (outdir / "voice_clips").mkdir(exist_ok=True)
            import shutil
            for n_, w in enumerate([w for cl in setup_clips for w in cl] + [w for v_ in expl.values() for _t, cl, _x in v_ for w in cl]
                                   + outro_clips, 1):
                shutil.copy(w, outdir / "voice_clips" / f"{n_:02d}_{Path(w).name}")
        except OSError:
            pass
        stats["cues"] = cues_log
        durs = {"hook": stats["hook_seconds"], "intro": stats["sting_seconds"],
                "final": sum(r["dur"] for r in rows if r["kind"] == "vo_final")}
        return {"final": final, "timeline": tl, "rows": rows, "durs": durs, "measured_total": probe_dur(final), "work": work,
                "ai_clips": stats["voice_clips"], "v11": stats}

    # ------------------------------------------------------------------ the text / push-ins / rings of one piece
    def _piece_layers(self, c, sname, pa, pb, callouts, context, moments, oe, seen_who, vn):
        """-> (cues, zooms, rings, report) in piece time for the court footage [pa, pb)."""
        path, a, b = self.locate(sname, pa, pb)
        d = pb - pa
        runs = self.analyse(path, a, b)
        fs = self.face_samples(path, a, b)

        def tiles_at(t):
            for t0, t1, lay, tpl, act in runs:
                if t0 <= t < t1 + 1e-6:
                    return self.shot_tiles(tpl, act, "full")
            return self.shot_tiles("1", 0, "full")
        rep = {"face_hits": 0, "overlaps": 0, "log": [], "max_static": 0.0}
        cues = []
        busy = []
        # callouts first (they beat context overlays)
        for x in callouts:
            if x.get("case_id") != c["id"] or not (pa <= x["tc"] < pb - 1.0):
                continue
            s = x["tc"] - pa
            e = min(d, s + CALLOUT_S)
            png, w, h = G.text_box(x["text"], x["accent"], self.gdir / f"co_{vn}_{int(x['tc'] * 10)}.png", look=self.look)
            xx, yy, sc, hit = self.place(png, w, h, self.faces_out(fs, s, e, tiles_at(s)))
            if sc != 1.0:
                png, w, h = G.text_box(x["text"], x["accent"], self.gdir / f"co_{vn}_{int(x['tc'] * 10)}_s.png", scale=sc, look=self.look)
            rep["face_hits"] += int(hit)
            cues.append({"s": s, "e": e, "png": png, "x": xx, "y": yy, "whoosh": True})
            busy.append((s, e))
            rep["log"].append({"kind": "callout", "start_src": fmt_tc(x["tc"], False), "seconds": round(e - s, 2), "text": x["text"],
                               "accent": x["accent"], "position": [int(xx), int(yy), int(w), int(h)], "face_overlap": bool(hit)})
        for x in context:
            if x.get("case_id") != c["id"] or not (pa <= x["tc"] < pb - 1.0):
                continue
            s = x["tc"] - pa
            e = min(d, s + CONTEXT_S)
            for bs, be in sorted(busy):                  # never two at once: move after the callout, else drop
                if s < be + 0.3 and e > bs - 0.3:
                    s = be + 0.4
                    e = min(d, s + CONTEXT_S)
            if e - s < 2.5 or any(s < be and e > bs for bs, be in busy):
                continue
            png, w, h = G.text_box(x["text"], "", self.gdir / f"cx_{vn}_{int(x['tc'] * 10)}.png", scale=0.85, look=self.look)
            xx, yy, sc, hit = self.place(png, w, h, self.faces_out(fs, s, e, tiles_at(s)))
            if sc != 1.0:
                png, w, h = G.text_box(x["text"], "", self.gdir / f"cx_{vn}_{int(x['tc'] * 10)}_s.png", scale=0.85 * sc, look=self.look)
            rep["face_hits"] += int(hit)
            cues.append({"s": s, "e": e, "png": png, "x": xx, "y": yy, "whoosh": False})
            busy.append((s, e))
            rep["log"].append({"kind": x.get("kind", "fact"), "start_src": fmt_tc(pa + s, False), "seconds": round(e - s, 2),
                               "text": x["text"], "position": [int(xx), int(yy), int(w), int(h)], "face_overlap": bool(hit)})
        # push-ins: callout lines, the outcome line, outbursts / crying; then the 20-second static-shot breaker
        sz = (self.v.get("visual") or {}).get("slow_zoom") or {}
        tw = set(sz.get("triggers") or ("callout", "outcome", "moments"))
        trig = [cu["s"] for cu in cues if cu.get("whoosh")] if "callout" in tw else []
        if oe is not None and "outcome" in tw:
            ol = next((s["start"] for s in reversed(self.segs()) if s["start"] <= oe - 0.5 and s["start"] >= pa), None)
            if ol is not None and pa <= ol < pb:
                trig.append(ol - pa)
        if "moments" in tw:
            trig += [m - pa for m in moments if m is not None and pa <= m < pb]
        zooms = []
        for t in sorted(trig):
            if zooms and t < zooms[-1]["e"] + 1.0:
                continue
            fx, fy = self._focus(fs, t, tiles_at(t))
            zooms.append({"s": t, "e": min(d, t + ZOOM_IN + ZOOM_HOLD), "fx": fx, "fy": fy})
        cuts = sorted({0.0, d} | {r[0] for r in runs} | {r[1] for r in runs})
        events = sorted(set(cuts + [z["s"] for z in zooms] + [cu["s"] for cu in cues]))
        added = sz.get("static_breaker", True)       # off = no push-in every 20 s (competitor look: steady split screen)
        while added:
            added = False
            for e0, e1 in zip(events, events[1:]):
                if e1 - e0 > STATIC_MAX:
                    t = e0 + STATIC_MAX - 2.0
                    fx, fy = self._focus(fs, t, tiles_at(t))
                    zooms.append({"s": t, "e": min(d, t + ZOOM_IN + ZOOM_HOLD), "fx": fx, "fy": fy})
                    events = sorted(set(events + [t]))
                    added = True
                    break
        zooms.sort(key=lambda z: z["s"])
        rep["max_static"] = max((e1 - e0 for e0, e1 in zip(events, events[1:])), default=0.0)
        # red ring: the first line of a new speaker in a wide shot (one face box seen there)
        rings = []
        for s_, e_, who in self.speaker_lines(pa, pb):
            if who in seen_who or len(rings) >= 2:
                continue
            seen_who.add(who)
            t = s_ - pa
            if t < 0 or t > d - 2.5:
                continue
            tl_ = tiles_at(t)
            fo = self.faces_out(fs, t, t + 2.5, tl_)
            wide = len(fo) >= 1 and all(f[3] < H * 0.22 for f in fo)
            if not wide:
                continue
            fx, fy, fw, fh = max(fo, key=lambda f: f[2] * f[3])
            pr = G.ring(fw * 1.5, fh * 1.6, self.gdir / f"ring_{vn}_{int(s_)}.png",
                        (self.v.get("visual") or {}).get("highlight_circle", {}).get("color", "#E10600"))
            rings.append({"s": t, "e": t + float((self.v.get("visual") or {}).get("highlight_circle", {}).get("seconds", 2.5)),
                          "png": pr, "x": int(fx - fw * 0.25 - 16), "y": int(fy - fh * 0.3 - 16)})
        return cues, zooms, rings, rep

    def _focus(self, fs, t, tiles):
        fo = self.faces_out(fs, t, t + 3.0, tiles)
        if not fo:
            return 0.5, 0.42
        fx, fy, fw, fh = max(fo, key=lambda f: f[2] * f[3])
        return _clamp((fx + fw / 2) / W, 0.1, 0.9), _clamp((fy + fh / 2) / H, 0.15, 0.85)

    def _max_silence(self, env, pa, pb, oe):
        """Longest stretch under the speech floor inside a kept piece (the outcome's reaction hold does not count)."""
        if env is None or not len(env):
            return 0.0
        thr = V11._speech_floor(env, pa, pb)
        hold_from = oe if oe is not None else pb
        best, run_s = 0.0, None
        i0, i1 = int(pa / V11.HOP), min(int(min(pb, hold_from) / V11.HOP), len(env))
        for i in range(i0, i1 + 1):
            q = i < i1 and env[i] < thr
            if q and run_s is None:
                run_s = i
            elif not q and run_s is not None:
                best = max(best, (i - run_s) * V11.HOP)
                run_s = None
        return round(best, 1)

    # ------------------------------------------------------------------ timeline + join (4K export)
    @staticmethod
    def _tl(rows):
        segs = []
        for r in rows:
            sg = {"kind": r["kind"], "start": r["start"], "dur": r["dur"]}
            if r.get("case_id") is not None:
                sg["case_id"] = r["case_id"]
            if r["kind"] == "case":
                sg["parts"] = [(r["a"], r["a"] + r["dur"])]
            if r.get("text"):
                sg["text"] = r["text"]
            segs.append(sg)
        return {"segments": segs, "total": sum(r["dur"] for r in rows), "seams": [r["start"] for r in rows if r["kind"] == "wipe"]}

    def _join(self, work, segfiles, outdir, ui):
        ui("  joining + loudness (-14 LUFS)...")
        lst = work / "concat.txt"
        lst.write_text("".join(concat_line(p) for _, p, _ in segfiles), encoding="utf-8")
        hd = work / "joined_1080.mp4"
        self._join_limited(lst, hd)
        final = Path(outdir) / "video.mp4"
        ew, eh = int(self.cfg.get("export_width", 3840)), int(self.cfg.get("export_height", 2160))
        if (ew, eh) == (W, H):
            hd.replace(final)
        else:
            ui(f"  export {ew}x{eh}...")
            d = probe_dur(hd)
            run_progress(["ffmpeg", "-y", "-loglevel", "error", *hwdec(), "-i", str(hd),
                          "-vf", f"scale={ew}:{eh}:flags=lanczos,unsharp=5:5:0.35:5:5:0.0,format=yuv420p",
                          *venc(self.enc), "-c:a", "copy", "-movflags", "+faststart", str(final)], d, "    export 4K")
            known = _LOUD.get(str(hd.resolve()))
            if known:
                st = final.stat()
                _LOUD[str(final.resolve())] = (known[0], known[1], st.st_size, st.st_mtime)
            hd.unlink(missing_ok=True)
        return final

    def _join_limited(self, lst, out):
        """join_segments + a true-peak limiter after loudnorm: one-pass loudnorm over-amplifies its first 3 s (the sting
        peaked at +3 dBFS on the smoke test). Video copied; loudness measured in the same pass for QC."""
        cmd = ["ffmpeg", "-y", "-hide_banner", "-nostats", "-loglevel", "info", "-f", "concat", "-safe", "0", "-i", str(lst),
               "-c:v", "copy", "-af", f"loudnorm=I={self.cfg['loudness_lufs']}:TP=-1.5:LRA=11,alimiter=limit=0.84:level=disabled,"
                                      "ebur128=peak=true:framelog=verbose", *AENC, "-movflags", "+faststart", str(out)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("ffmpeg failed:\n" + " ".join(cmd)[:600] + "\n" + (r.stderr or "")[-1800:])
        m = re.findall(r"\bI:\s+(-?\d+\.\d+) LUFS", r.stderr)
        tp = re.findall(r"Peak:\s+(-?\d+\.\d+) dBFS", r.stderr)
        if m:
            st = Path(out).stat()
            _LOUD[str(Path(out).resolve())] = (float(m[-1]), float(tp[-1]) if tp else None, st.st_size, st.st_mtime)
        return out

    # ------------------------------------------------------------------ thumbnail (real frame, spec section 9)
    def thumbnail(self, plan, video, outdir):
        by_id = {c["id"]: c for c in plan["cases"]}
        vc = [by_id[i] for i in video["case_ids"]]
        th = video.get("thumbnail") or {}
        c = vc[0]
        sname = c.get("source_file") or plan["source_file"]
        cdir = Path(outdir) / "thumbnail_candidates"
        cdir.mkdir(parents=True, exist_ok=True)
        hk = video.get("hook") or {}
        wins = []
        for a_, b_ in ((th.get("window_in"), th.get("window_out")), (hk.get("in"), hk.get("out"))):
            if V11._sec(a_) is not None and V11._sec(b_) is not None:
                wins.append((V11._sec(a_), V11._sec(b_)))
        oe = V11.outcome_end(c, self.segs())
        if oe is not None:
            wins.append((max(parse_tc(c["in"]), oe - 6.0), min(parse_tc(c["out"]), oe + 2.5)))
        for m in video.get("moments") or []:
            t = V11._sec((m or {}).get("tc"))
            if t is not None:
                wins.append((t, t + 2.0))
        times = sorted({round(a_ + (b_ - a_) * f, 2) for a_, b_ in wins for f in (0.15, 0.5, 0.85)})[:24]
        from ucf import cards
        best = None
        jt = dt = None
        for t in times:
            path, t0, _b = self.locate(sname, t, t + 0.1)
            raw = cdir / f"raw_{fmt_tc(t).replace(':', '-')}.png"
            run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t0:.2f}", "-i", str(path), "-frames:v", "1",
                 "-vf", f"scale={L.W}:{L.H}:flags=lanczos", str(raw)])
            fs = FC.detect(raw)
            if not fs:
                sc = cards.sharpness(raw) * 0.2
                cand = (sc, raw, None, t)
            else:
                f = fs[0]
                sc = cards.sharpness(raw) * (0.3 + f["h"] * 3.0) * f["score"]
                cand = (sc, raw, f, t)
            if best is None or cand[0] > best[0]:
                best = cand
        if best is None:
            raise RuntimeError("no frame for the thumbnail")
        _sc, raw, face, t = best
        im = Image.open(raw).convert("RGB")
        Wf, Hf = im.size
        note = []
        if face:
            fh = face["h"] * Hf
            want = 0.47                                       # face height 40-55 % of the thumbnail
            ch = min(Hf, fh / want)
            cw = min(Wf, ch * 16 / 9)
            ch = cw * 9 / 16
            fx = (face["x"] + face["w"] / 2) * Wf
            fy = (face["y"] + face["h"] / 2) * Hf
            x0 = _clamp(fx - cw * 0.42, 0, Wf - cw)
            y0 = _clamp(fy - ch * 0.58, 0, Hf - ch)
            im = im.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch))).resize((1280, 720), Image.LANCZOS)
            k = 720 / ch
            fb = ((face["x"] * Wf - x0) * k, (face["y"] * Hf - y0) * k, (face["x"] * Wf - x0 + face["w"] * Wf) * k,
                  (face["y"] * Hf - y0 + fh) * k)
            ratio = (fb[3] - fb[1]) / 720
        else:
            im = im.resize((1280, 720), Image.LANCZOS)
            fb, ratio = None, 0.0
            note.append("no face found - pick a frame from thumbnail_candidates")
        im = G.grade(im)
        if th.get("judge_face") and c.get("category") == "harsh_sentence":
            note.append("judge face: add from this case's footage by hand if wanted (the defendant frame is the main picture)")
        im, tbox = G.thumb_text(im, th.get("text", ""), th.get("gold_word", ""), fb)
        if fb:
            im = G.pointer(im, fb, "circle" if th.get("pointer") == "circle" else "arrow", tbox)
        out = Path(outdir) / "thumbnail.jpg"
        q = 92
        while True:
            im.convert("RGB").save(out, quality=q)
            if out.stat().st_size <= int((self.v.get("thumbnail") or {}).get("max_bytes", 2_000_000)) or q <= 60:
                break
            q -= 6
        im.convert("RGB").resize((320, 180), Image.LANCZOS).save(Path(outdir) / "thumbnail_phone_preview.jpg", quality=88)
        words = [w for w in (th.get("text") or "").split() if w.strip()]
        lo, hi = (self.v.get("thumbnail") or {}).get("face_height") or [0.40, 0.55]
        ok = 3 <= len(words) <= 4 and fb is not None and lo - 0.03 <= ratio <= hi + 0.03 and "*" not in (th.get("text") or "")
        self.thumb_report = {"ok": ok, "note": f"{len(words)} words, 1 line, face {ratio * 100:.0f}% of the height"
                             + (", " + "; ".join(note) if note else "")}
        return out
