#!/usr/bin/env python3
"""H Labs self-test matrix - 10 checks, run before any delivery:  python3 tests/run_tests.py
   --quick   skip the long end-to-end render (test 10)

1  environment      ffmpeg/vp9/videotoolbox/ffprobe/node/hyperframes/venv deps
2  imports          every pipeline module imports clean
3  transcript       fixture loads + monotonic + whisper smoke on generated speech
4  scan             rule-0 scan finds the CR call-outs in the fixture transcript
5  validator good   the known-good Rendon plan passes with 0 errors
6  validator bad    a deliberately broken plan is blocked with the expected errors
7  vo splitter      sentence-aligned clips all <= 18 s; plan bridge/closing texts clean
8  brain plumbing   prompt build + mock provider + JSON repair loop (no network)
9  renderer units   sources.json mapping, layout detection, overlay, dummy TTS
10 end-to-end       full run_stream.py render -> video + metadata + QC ok
"""
import json
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ucf.timeutil import parse_tc
QUICK = "--quick" in sys.argv

FIX = ROOT / "tests" / "fixtures" / "rv_clips"
NEXLEV = ROOT / "tests" / "lVQ79x0Hd_w_nexlev.json"
PLAN_FILE = ROOT / "tests" / "rendon_2025-05-09_plan.json"
STREAM_LEN = 3 * 3600 + 23
SNAME = "lVQ79x0Hd_w.mp4"

RESULTS = []


def check(n, name, fn):
    t0 = time.time()
    try:
        detail = fn() or ""
        RESULTS.append((n, name, True, detail, time.time() - t0))
        print(f"  PASS  {n:>2} {name}  {detail}  ({time.time() - t0:.1f}s)")
    except Exception as e:  # noqa: BLE001
        RESULTS.append((n, name, False, f"{e}", time.time() - t0))
        print(f"  FAIL  {n:>2} {name}  ->  {e}")
        traceback.print_exc(limit=3)


def t1_environment():
    import ucf.hf as hf
    for tool in ("ffmpeg", "ffprobe", "node"):
        assert shutil.which(tool), f"{tool} not on PATH"
    r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
    assert "libvpx-vp9" in r.stdout, "ffmpeg has no libvpx-vp9 (alpha WebM overlays need it)"
    hw = {"darwin": "h264_videotoolbox", "win32": "h264_nvenc", "linux": "h264_nvenc"}.get(sys.platform, "")
    if hw and hw not in r.stdout:
        hw = ""   # no hw encoder on this box is fine - libx264 (software) always works
    import yt_dlp, PIL, numpy  # noqa: F401
    import faster_whisper  # noqa: F401
    assert hf.available(), "HyperFrames/headless Chrome not available (PNG fallback would kick in)"
    return f"vp9+hf ok, hw encoder: {hw or 'libx264 (software)'}"


def t2_imports():
    import importlib
    mods = ["run_stream", "ucf.config", "ucf.brain", "ucf.scan", "ucf.transcript", "ucf.validate",
            "ucf.timeline", "ucf.vo", "ucf.tts", "ucf.hf", "ucf.render_tt", "ucf.render", "ucf.cards",
            "ucf.sheets", "ucf.download", "ucf.timeutil"]
    for m in mods:
        importlib.import_module(m)
    return f"{len(mods)} modules"


def _load_segs():
    from ucf import transcript
    return transcript.load_any(str(NEXLEV))


def t3_transcript():
    from ucf import transcript
    segs = _load_segs()
    assert len(segs) > 500, f"only {len(segs)} segments"
    assert all(segs[i]["start"] <= segs[i + 1]["start"] for i in range(len(segs) - 1)), "times not monotonic"
    text = " ".join(s["text"].lower() for s in segs)
    assert "cr2071" in text or "2071" in text, "Maldonado cause number not in transcript"
    lines = transcript.compact_lines(segs)
    assert lines and "[0:13" in "".join(lines[:200]), "compact_lines lost the timecodes"
    # whisper smoke on speech we generate locally: macOS `say`, Windows SAPI, then transcribe
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        wav = td / "s.wav"
        line = "The court is calling cause number 2024 CR2071, state versus Hank Maldonado."
        if sys.platform == "darwin":
            r = subprocess.run(["say", "-o", str(wav), "--data-format=LEI16@16000", line],
                               capture_output=True, text=True)
        else:
            ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  f"$s.SetOutputToWaveFile('{wav.as_posix()}'); $s.Speak('{line}'); $s.Dispose()")
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
        assert wav.exists() and wav.stat().st_size > 20000, f"local TTS failed: {r.stderr[:200]}"
        got = transcript.whisper_transcribe(wav, "tiny.en" if sys.platform == "darwin" else "base.en")
    g = " ".join(s["text"] for s in got).lower()
    assert "2071" in g, f"whisper missed the case number, heard: {g[:160]}"
    return f"{len(segs)} segs, whisper heard the CR number"


def t4_scan():
    from ucf import scan
    segs = _load_segs()
    rep = scan.report(segs, STREAM_LEN)
    txt = scan.report_text(rep)
    assert rep["clusters"], "no case-start clusters found"
    mald = [c for c in rep["clusters"] if abs(c["t"] - (13 * 60 + 25)) < 90]
    assert mald, f"Maldonado call-out (~0:13:25) not clustered; clusters at {[round(c['t']) for c in rep['clusters']][:12]}"
    assert any("calling" in p for p in mald[0]["phrases"]), f"cluster near 13:25 lacks a call-out phrase: {mald[0]['phrases']}"
    assert "0:13:2" in txt, "scan text lost the 13:2x timecode"
    return f"{len(rep['clusters'])} clusters, {len(rep['dead_air'])} dead-air"


def _cfg():
    from ucf import config
    return config.load()


def _test_cfg():
    """The Rendon fixture is a v9-shaped plan at 28:35. Tests exercise the validator's logic, not the
    owner's current band or the v10 field set, so pin the legacy band + title system here."""
    cfg = _cfg()
    cfg["runtime_min"], cfg["runtime_max"] = 20 * 60, 30 * 60
    cfg["title_system"] = "v9"
    return cfg


def t5_validator_good():
    from ucf import validate as VAL
    plan = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
    errs, warns = VAL.validate(plan, STREAM_LEN, _load_segs(), _test_cfg())
    assert not errs, f"known-good plan rejected: {errs[:5]}"
    return f"0 errors, {len(warns)} warnings"


def t6_validator_bad():
    from ucf import validate as VAL
    plan = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
    plan["videos"][0]["hook"]["in"] = "0:55:00"                 # hook outside the back 60%
    plan["videos"][0]["bridges"][0]["text"] = " ".join(["word"] * 60)   # 60 words vs 35-40
    plan["videos"][0]["title"] = "A Title Without The Dash And Caps"
    errs, _ = VAL.validate(plan, STREAM_LEN, _load_segs(), _cfg())
    joined = " | ".join(errs)
    assert len(errs) >= 3, f"expected >=3 blockers, got {len(errs)}: {errs}"
    for needle in ("hook", "bridge", "title"):
        assert needle in joined.lower(), f"validator did not flag {needle}: {joined[:300]}"
    return f"{len(errs)} errors correctly raised (hook/bridge/title)"


def t7_vo_splitter():
    from ucf import vo
    plan = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
    v = plan["videos"][0]
    long_text = " ".join(["The court moves to the next hearing and the gallery settles down."] * 8)
    clips = vo.split_clips(long_text)
    for c in clips:
        assert vo.est_seconds(c) <= 18.0, f"clip over 18s: {vo.est_seconds(c):.1f}"
    assert vo.est_seconds(" ".join(clips)) >= vo.est_seconds(long_text) * 0.9, "splitter lost text"
    for c in clips:
        issues = vo.clip_issues(c) if hasattr(vo, "clip_issues") else []
        assert not issues, f"clip issues: {issues}"
    bridge = v["bridges"][0]["text"]
    assert 35 <= vo.n_words(bridge) <= 40, "fixture bridge word count drifted"
    finals = vo.split_clips(v["vo_final"]["text"])
    assert len(finals) >= 2 and all(vo.est_seconds(c) <= 18.0 for c in finals), "closing text does not split <=18s"
    return f"{len(clips)} + {len(finals)} clips all <=18s"


def t8_brain_plumbing():
    from ucf import brain
    from ucf.config import style_path
    cfg = _test_cfg()
    inputs = {"source_file": SNAME, "stream_length": "3:00:23", "channel_name": "Trial Tales"}
    master = style_path(cfg, cfg.get("_prompt_master", "prompts/master_v9.md"))
    lines = [l for l in master.read_text(encoding="utf-8").splitlines()[:3]]
    prompt = brain.build_prompt(inputs, "SCAN TEXT PLACEHOLDER", lines, [], cfg)
    assert "OWNER OVERRIDES" in prompt and SNAME in prompt, "prompt template incomplete"
    # mock provider replays the known-good plan -> parse + validate must pass
    cfg["brain"] = "mock"
    cfg["mock_reply_file"] = str(PLAN_FILE)
    plan, errs, _ = brain.make_plan(prompt, STREAM_LEN, _load_segs(), cfg)
    assert plan and not errs, f"mock brain plan rejected: {errs[:3]}"
    # repair loop: round 1 broken JSON, round 2 the good plan
    calls = {"n": 0}

    def fake_stream(msgs, cfg2, on_text=None):
        calls["n"] += 1
        return "{not json" if calls["n"] == 1 else PLAN_FILE.read_text(encoding="utf-8")

    real_stream = brain._stream_any
    brain._stream_any = fake_stream
    try:
        plan2, errs2, _ = brain.make_plan(prompt, STREAM_LEN, _load_segs(), cfg)
    finally:
        brain._stream_any = real_stream          # later tests (12) use the real mock provider
    assert calls["n"] == 2 and not errs2, f"repair loop failed after {calls['n']} rounds: {errs2[:3]}"
    # report 13 (2026-12-15): "cases": [1, 2] (ids, not objects) is sent back, not a crash
    calls["n"] = 0

    def ids_stream(msgs, cfg2, on_text=None):
        calls["n"] += 1
        return '{"cases": [1, 2], "videos": [], "gaps": []}' if calls["n"] == 1 else PLAN_FILE.read_text(encoding="utf-8")

    brain._stream_any = ids_stream
    try:
        plan3, errs3, _ = brain.make_plan(prompt, STREAM_LEN, _load_segs(), cfg)
    finally:
        brain._stream_any = real_stream
    assert calls["n"] == 2 and not errs3, f"ids-only cases not repaired: {errs3[:3]}"
    # provider registry sanity
    assert set(brain.PROVIDERS) == {"anthropic", "deepseek", "openai", "hive"}
    return "mock plan ok + 1 repair round + 4 providers registered"


def t16_overlay_burn():
    """Burn one card on a dark 4 s clip and read the pixels: the card must be VISIBLE mid-way
    (before the -loop 1 fix every burned card was fully transparent)."""
    import tempfile
    import numpy as np
    from PIL import Image
    from ucf import config
    from ucf.render_tt import TTRenderer
    cfg = config.load()
    rn = TTRenderer(cfg, {}, ROOT)
    d = Path(tempfile.mkdtemp())
    base = d / "base.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x101010:s=1920x1080:r=30:d=10",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "10", "-c:v", "libx264", "-pix_fmt",
                    "yuv420p", "-c:a", "aac", str(base)], check=True)
    # two cards: the second one starts later (each card stream is shifted to its own start, 2026-11-15)
    out = rn._burn_overlays(base, [(1.0, 3.5, {"kind": "fact", "text": "Visible test card"}),
                                   (6.0, 8.5, {"kind": "fact", "text": "Second test card"})], d, ui=lambda *a: None)
    probe = []
    for t in (0.3, 2.0, 4.5, 7.0, 9.5):
        jpg = d / f"f{t}.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", str(out), "-frames:v", "1", str(jpg)],
                       check=True)
        a = np.asarray(Image.open(jpg).convert("L"))[870:950, 120:700]
        probe.append(float(a.mean()))
    assert probe[0] < 40, f"card visible before its start (mean {probe[0]:.0f})"
    assert probe[1] > 120, f"card NOT visible while scheduled (mean {probe[1]:.0f}) - overlay burn is broken"
    assert probe[2] < 40 and probe[4] < 40, f"a card stays on after its end ({probe})"
    assert probe[3] > 120, f"the second card (6.0-8.5) is NOT visible (mean {probe[3]:.0f})"
    from ucf.render import probe_dur
    assert abs(probe_dur(out) - 10.0) < 0.2, f"overlay burn changed the video length: {probe_dur(out)}"
    # a long card keeps all its words (<= 2 lines) and stays inside the safe band
    from ucf.render_tt import OVERLAY_Y
    long_png = d / "long.png"
    rn._overlay_card_png("coming_up", "Coming up: the judge explains why smashing the phone doesn't erase the "
                         "video at all today", long_png)
    w, h = Image.open(long_png).size
    assert OVERLAY_Y + h <= 1040 and 54 + w <= 1866, f"card {w}x{h} escapes the safe band"
    return f"card brightness {[round(x) for x in probe]} (off/on/off/on/off); long card {w}x{h} fits"


def t17_zoom_layouts():
    """Layout classifier on drawn 64x36 frames + every strip branch at 360p and 720p -> a 1920x540 strip.
    (Before: the 3-tile crop used 1280x720 pixel numbers, so 360p downloads repeated tiles; 2x2 and
    full-screen solo layouts were not known at all.)"""
    import numpy as np
    from ucf import config
    from ucf.render_tt import TTRenderer, classify_layout, LAYOUTS
    def frame(kind):
        f = np.zeros((36, 64), np.uint8)
        if kind == "2up":
            f[9:27, :] = 120
        elif kind == "solo":
            f[:, :] = 110
        else:
            f[0:18, :] = 170                       # court | judge row on top
            if kind == "full3":
                f[18:36, 26:38] = 90               # one participant picture, centred
            else:
                f[18:36, 10:22] = 90               # two participant pictures, one per lower tile
                f[18:36, 43:55] = 90
        return f
    for kind in LAYOUTS:
        got = classify_layout(frame(kind))
        assert got == kind, f"drawn {kind} frame classified as {got}"
    rn = TTRenderer(config.load(), {}, ROOT)
    for w, h in ((640, 360), (1280, 720)):
        for kind in LAYOUTS:
            chain = rn.strip_chain("0:v", "out", [(0.0, 1.0, kind)])
            r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=s={w}x{h}:d=1:r=30",
                                "-filter_complex", chain, "-map", "[out]", "-frames:v", "1", "-f", "rawvideo",
                                "-pix_fmt", "gray", "-"], capture_output=True)
            assert r.returncode == 0, f"{kind} @ {w}x{h}: ffmpeg failed: {r.stderr.decode()[-300:]}"
            assert len(r.stdout) == 1920 * 540, f"{kind} @ {w}x{h}: strip is {len(r.stdout)} px, not 1920x540"
    # a cut that switches layouts builds one chain with every branch
    mixed = rn.strip_chain("0:v", "out", [(0, 5, "2up"), (5, 9, "grid4"), (9, 14, "full3"), (14, 20, "solo")])
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:d=20:r=30",
                        "-filter_complex", mixed, "-map", "[out]", "-f", "null", "-"], capture_output=True)
    assert r.returncode == 0, f"mixed-layout chain failed: {r.stderr.decode()[-300:]}"
    return "4 layouts classified; every strip branch 1920x540 at 360p + 720p; mixed chain ok"


def t18_audio_cleanup():
    """Court clean-up chain runs; on real court audio (fixture) it evens out loud vs quiet speech."""
    import numpy as np
    from ucf.render import court_audio
    assert court_audio({"audio_cleanup": False}).startswith("aresample"), "audio_cleanup=false must skip the chain"
    clip = FIX / "r6.mp4"
    inp = ["-i", str(clip), "-t", "120"] if clip.exists() else ["-f", "lavfi", "-i", "sine=f=220:d=3"]

    def levels(af):
        r = subprocess.run(["ffmpeg", "-v", "error", *inp, "-vn", "-af", af + ",aresample=16000", "-ac", "1",
                            "-f", "f32le", "-"], capture_output=True)
        assert r.returncode == 0, f"chain failed: {r.stderr.decode()[-300:]}"
        x = np.frombuffer(r.stdout, np.float32)
        db = 20 * np.log10(np.sqrt((x[: len(x) // 1600 * 1600].reshape(-1, 1600) ** 2).mean(1)) + 1e-9)
        return float(np.percentile(db, 90) - np.percentile(db, 50))
    raw, clean = levels("anull"), levels(court_audio({"audio_cleanup": True}))
    if not clip.exists():
        return "chain runs; speech-spread check SKIPPED (fixture clip missing)"
    assert clean < raw - 1.0, f"speech level spread not reduced: {raw:.1f} dB -> {clean:.1f} dB"
    return f"court speech level spread (p90-p50) {raw:.1f} dB -> {clean:.1f} dB"


def t19_captions():
    """Chunking, no caption inside a blocked window, and (if libass ffmpeg exists) text really burned in."""
    import tempfile
    import numpy as np
    from PIL import Image
    from ucf import captions as CAP
    words = [(0.0, 0.3, "Your"), (0.3, 0.6, "BAC"), (0.6, 0.9, "was"), (0.9, 1.3, "0.317."),
             (2.5, 2.8, "Nearly"), (2.8, 3.1, "four"), (3.1, 3.4, "times"), (3.4, 3.8, "over")]
    ch = CAP.chunk_words(words)
    assert [len(c) for c in ch] == [4, 4], f"chunks {[len(c) for c in ch]}"
    d = Path(tempfile.mkdtemp())
    n = CAP.build_ass(words, [(2.4, 4.0)], d / "c.ass")
    body = (d / "c.ass").read_text()
    assert n == 4 and "NEARLY" not in body, "caption shown inside a blocked window"
    # no two caption events on screen at once (a chunk ends before the next one starts)
    ov = [(0.0, 0.3, "A"), (0.3, 0.5, "B."), (0.55, 0.9, "C"), (0.9, 1.2, "D")]
    CAP.build_ass(ov, [], d / "o.ass")
    import re as _re
    ev = sorted((float(m[0]) * 3600 + float(m[1]) * 60 + float(m[2]), float(m[3]) * 3600 + float(m[4]) * 60 + float(m[5]))
                for m in _re.findall(r"Dialogue: 0,(\d+):(\d+):([\d.]+),(\d+):(\d+):([\d.]+)", (d / "o.ass").read_text()))
    assert all(ev[i][1] <= ev[i + 1][0] + 1e-6 for i in range(len(ev) - 1)), f"overlapping caption events: {ev}"
    assert "\\c&H0032B4F0&" in body, "spoken word not highlighted"
    ff = CAP.libass_ffmpeg({})
    if not ff:
        return f"chunks + blocks ok; burn-in SKIPPED (no libass ffmpeg - brew install ffmpeg-full)"
    base = d / "base.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x101010:s=1920x1080:r=30:d=2",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(base)], check=True)
    subprocess.run([ff, "-v", "error", "-y", "-i", str(base), "-vf", CAP.subtitles_filter(d / "c.ass"),
                    str(d / "cap.mp4")], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "0.7", "-i", str(d / "cap.mp4"), "-frames:v", "1",
                    str(d / "f.png")], check=True)
    band = np.asarray(Image.open(d / "f.png").convert("L"))[880:1030, 300:1620]
    assert band.max() > 200, "no caption text in the band under the strip"
    return f"chunks + blocks ok; burned with {Path(ff).parent.parent.name}"


def t20_faces():
    """Text placement + face crop maths always; real MediaPipe detection on a fixture frame when available."""
    import tempfile
    from ucf import faces as FC
    assert FC.text_placement([{"x": .4, "y": .1, "w": .2, "h": .3, "score": .9}], "top") == "bottom"
    assert FC.text_placement([{"x": .4, "y": .45, "w": .2, "h": .3, "score": .9}], "top") == "top"
    assert FC.text_placement([], "top") == "top"
    x0, y0, w, h = FC.face_crop_box({"x": .9, "y": .1, "w": .1, "h": .2, "score": 1}, 640, 360)
    assert x0 + w <= 640 and y0 + h <= 360 and x0 >= 0 and y0 >= 0 and abs(w / h - 16 / 9) < 0.02, (x0, y0, w, h)

    # cheap pre-check (saves a mediapipe pass on frames that cannot hold a face): skip a flat / colourless frame,
    # never skip a frame with a skin-coloured patch in it, and fall through when the frame has no colour to judge
    import numpy as np
    from PIL import Image
    blue = np.zeros((720, 1280, 3), "uint8")
    blue[:, :, 2] = 180                                                  # a colourful frame with no skin anywhere
    assert FC.no_face_likely(Image.fromarray(blue)) is True
    assert FC.no_face_likely(Image.fromarray(np.zeros((720, 1280, 3), "uint8"))) is True, "black frame"
    for skin in ((228, 178, 142), (150, 104, 74), (92, 62, 44), (255, 219, 186)):     # light to dark skin tones
        f = blue.copy()
        f[280:400, 560:680] = skin                                       # a 120 px face-sized patch
        assert FC.no_face_likely(Image.fromarray(f)) is False, f"skin tone {skin} would skip mediapipe"
    grey = np.dstack([np.tile(np.linspace(0, 255, 1280, dtype="uint8"), (720, 1))] * 3)
    assert FC.no_face_likely(Image.fromarray(grey)) is False, "no colour at all -> unsure -> mediapipe decides"
    # the pre-check can be switched off per PC (config.local.json "face_precheck": false -> HL_FACE_PRECHECK=0), because it
    # also drops mediapipe's own false hits on skin-free tiles and that is a judgement about the footage
    tmp20 = Path(tempfile.mkdtemp())
    try:
        Image.fromarray(np.zeros((720, 1280, 3), "uint8")).save(tmp20 / "flat.png")
        seen, det_was, run_was, pre_was = [], FC._detector, FC._run, FC.PRECHECK
        FC._detector, FC._run = lambda: ("fake", object()), lambda d, im, scale=1.0: seen.append(1) or []
        try:
            for on, want in ((True, False), (False, True)):
                FC.PRECHECK, seen[:] = on, []
                FC.detect(tmp20 / "flat.png")
                assert bool(seen) is want, f"face_precheck={on}: detector called {bool(seen)}"
        finally:
            FC._detector, FC._run, FC.PRECHECK = det_was, run_was, pre_was
    finally:
        shutil.rmtree(tmp20, ignore_errors=True)

    if not FC.available():
        return "placement + crop maths ok; detection SKIPPED (mediapipe not installed)"
    clip = FIX / "r6.mp4"          # judge on camera at 150 s (r1 opens on a dark judge tile)
    if not clip.exists():
        return "placement + crop maths ok; detection SKIPPED (fixture clip missing)"
    import tempfile
    png = Path(tempfile.mkdtemp()) / "judge.png"
    from ucf import config
    from ucf.render_tt import TTRenderer, THUMB_CROP
    layout = TTRenderer(config.load(), {}, ROOT).layout_at(clip, 150)       # the judge tile moves with the layout
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "150", "-i", str(clip), "-frames:v", "1",
                    "-vf", f"crop={THUMB_CROP[layout]}", str(png)], check=True)
    fs = FC.detect(png)
    assert fs and fs[0]["score"] > 0.5, f"no face found in the judge tile: {fs}"
    return f"placement + crop maths ok; judge face found (score {fs[0]['score']:.2f}, h {fs[0]['h']:.2f})"


def t15_hive_and_fallback():
    """Hive (OpenAI-dialect) SSE parsing, rejected-param retry, provider cfg switch and the Pass A
    fallback path - all offline with a fake urlopen."""
    import importlib
    import io
    import os
    import urllib.error
    import urllib.request
    from ucf import brain, mode_all
    importlib.reload(brain)                       # t8 monkeypatches brain._stream_any
    importlib.reload(mode_all)
    os.environ.setdefault("HIVE_API_KEY", "test")
    cfg = _test_cfg()
    h = brain.cfg_for(cfg, "hive")
    assert h["brain"] == "hive" and h["model"].startswith("deepseek-ai/") and int(h["max_tokens"]) == 64000, h
    assert brain.cfg_for(cfg, "anthropic")["model"].startswith("claude-"), "anthropic model not restored"

    def sse(chunks, finish="stop", usage=None):
        ev = [{"choices": [{"delta": {"reasoning_content": "thinking..."}}]}]
        ev += [{"choices": [{"delta": {"content": c}}]} for c in chunks]
        ev += [{"choices": [{"delta": {}, "finish_reason": finish}],
                "usage": usage or {"prompt_tokens": 1000, "completion_tokens": 500,
                                   "prompt_tokens_details": {"cached_tokens": 200}}}]
        return [("data: " + json.dumps(e) + "\n").encode() for e in ev] + [b"data: [DONE]\n"]

    class R(list):
        def __enter__(self): return self
        def __exit__(self, *a): pass

    seen = []
    script = []

    def fake(req, timeout=None):
        body = json.loads(req.data)
        seen.append(body)
        kind = script.pop(0)
        if kind == "400_format":
            raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(b"response_format not supported"))
        return R(kind)

    real = urllib.request.urlopen
    urllib.request.urlopen = fake
    try:
        brain.USAGE.clear()
        script[:] = [sse(['{"ok":', ' 1}'])]
        txt = brain._stream_any([{"role": "user", "content": "x"}], dict(h))
        assert txt == '{"ok": 1}', txt
        assert seen[-1]["model"] == h["model"] and seen[-1]["response_format"] == {"type": "json_object"}
        assert len(brain.USAGE) == 1 and brain.USAGE[0]["cost"] is not None, "usage not recorded once with a price"
        # rejected param -> dropped and retried once, then remembered
        script[:] = ["400_format", sse(['{"ok": 2}'])]
        assert brain._stream_any([{"role": "user", "content": "x"}], dict(h)) == '{"ok": 2}'
        assert "response_format" not in seen[-1], "rejected param was not dropped"
        brain._DROPPED.clear()
        # empty reply / cut-off reply -> BrainStop
        for chunks, fin in (([], "stop"), (['{"a"'], "length")):
            script[:] = [sse(chunks, fin)]
            try:
                brain._stream_any([{"role": "user", "content": "x"}], dict(h))
                raise AssertionError("BrainStop expected")
            except brain.BrainStop:
                pass
        # Pass A: hive returns nothing -> with a fallback the loop hands over instead of stopping the run
        ca = dict(h, brain_fallback="anthropic", max_repair_rounds=0, brain_attempts=1)
        script[:] = [sse([])]
        plan, errs = mode_all._pass_a_loop(ca, "prompt", STREAM_LEN, _load_segs(), lambda *a: None, None)
        assert plan is None and errs and "hive" in errs[0], errs
        # ... and the fallback provider's loop produces the plan (mock replays the known-good plan)
        cm = dict(_test_cfg(), brain="mock", mock_reply_file=str(PLAN_FILE), max_repair_rounds=0)
        plan, errs = mode_all._pass_a_loop(cm, "prompt", STREAM_LEN, _load_segs(), lambda *a: None, None, tag="fb_")
        assert plan and not errs, errs[:3]
        # without a fallback the same empty reply stops the run (old behaviour)
        script[:] = [sse([])]
        try:
            mode_all._pass_a_loop(dict(h, brain_fallback="", max_repair_rounds=0, brain_attempts=1), "prompt", STREAM_LEN,
                                  _load_segs(), lambda *a: None, None)
            raise AssertionError("BrainStop expected without fallback")
        except brain.BrainStop:
            pass
    finally:
        urllib.request.urlopen = real
        brain.USAGE.clear()                      # fake calls must not show up as spend
    return "hive SSE + usage + param-drop retry + BrainStop + Pass A fallback hand-over"


def t9_renderer_units():
    if not (FIX / "r1.mp4").exists():
        return "SKIPPED (test clips tests/fixtures/rv_clips are not in the repo - Mac dev machine only)"
    r = subprocess.run([sys.executable, str(ROOT / "tests" / "make_sources.py")],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, f"make_sources failed: {r.stdout[-300:]} {r.stderr[-300:]}"
    from ucf import config, tts
    from ucf.render_tt import TTRenderer
    cfg = config.load()
    cfg["tts_order"] = ["dummy"]
    sources = json.loads((ROOT / "state" / "sources.json").read_text(encoding="utf-8"))
    rn = TTRenderer(cfg, sources, ROOT)
    f, a, b = rn.locate(SNAME, 2 * 3600 + 21 * 60 + 54, 2 * 3600 + 22 * 60 + 7)   # hook window
    assert Path(f).exists(), "hook window did not resolve to a fixture clip"
    runs = rn.layout_runs(f, a, b)
    from ucf.render_tt import LAYOUTS
    assert runs and all(cl in LAYOUTS for _, _, cl in runs), f"bad layout runs: {runs}"
    work = ROOT / "work" / "_selftest"
    work.mkdir(parents=True, exist_ok=True)
    ov = work / "ov_test.webm"
    out = rn.overlay("case_started", "", 4.2, work)
    assert Path(out).exists() and Path(out).stat().st_size > 5000, f"overlay missing: {out}"
    wavs = tts.synth_clips("A club owner says one knee stopped a shooting, but the state says he never "
                           "mentioned a gun until a video surfaced. The jury returns Monday.", work / "tts", cfg)
    assert wavs and all(tts.dur(w) <= 18.5 for w in wavs), "dummy TTS clip over limit"
    return f"locate+layout({runs[0][2]})+overlay+tts ok"


def t11_title_validator_v10():
    from ucf import validate_v10 as V10, config
    # number normaliser (test-plan 12.1 #3)
    for text, want in (("thirteen", {13}), ("$30,000", {30000}), ("30K", {30000}), ("30 thousand", {30000}),
                       ("two thousand nineteen", {2019}), ("2019", {2019}), ("11 years", {11})):
        got = V10.extract_numbers(text)
        assert got == want, f"extract_numbers({text!r}) = {got}, want {want}"
    # title table (12.1 #2) - good and bad, every rule family
    cfg = _test_cfg()
    from ucf.config import style_path
    banks = V10.parse_banks(style_path(cfg, cfg["_title_rules"]).read_text(encoding="utf-8"))
    case_text = ("the court is calling 2024 cr2071 state versus hank maldonado. you entered a plea of guilty. "
                 "i am going to sentence you to eleven months in the state jail facility. you failed to appear "
                 "for your sentencing hearing on thirteen occasions. good luck to you sir.")
    case = {"id": 9, "name": "Hank Maldonado", "in": "0:13:25", "out": "0:20:23"}
    def run(titles):
        E = []
        V10.check_titles_v10({"n": 1, "titles": titles, "thumbnail": {"text": "Z"}}, case, case_text,
                             "Judge Boyd", banks, E, [])
        return E
    J = "Judge Boyd"
    good = [
        {"style": "karma", "text": "He Skipped His Own Sentencing 13 Times — " + J + " REFUSES To Blink", "ctr_rank": 1},
        {"style": "quote", "text": "\"I Was Terrified Of Prison\" — " + J + " SHUTS DOWN The Excuse", "ctr_rank": 2},
        {"style": "number", "text": "13 Failed Court Dates Later — " + J + " Reads The Record OUT Loud", "ctr_rank": 3},
        {"style": "twist", "text": "Everyone Expected Mercy — Until " + J + " Pulled His 2011 Record", "ctr_rank": 4},
        {"style": "human", "text": "He Begs " + J + " For One More Chance — The Courtroom Falls SILENT", "ctr_rank": 5},
    ]
    # note: individual titles may still carry T-xx issues (lengths etc.) - we assert SPECIFIC rules fire
    errs = run([dict(t) for t in good])
    assert not any("T-09" in e or "T-03" in e for e in errs), errs
    allE = "\n".join(errs)
    bad = good[0]["text"]
    dup = [dict(t) for t in good]
    dup[1] = dict(dup[1], text=bad)                       # duplicate title -> T-09
    e2 = run(dup)
    assert any("T-09" in x for x in e2), e2
    t_judge = [dict(t) for t in good]
    t_judge[0] = dict(t_judge[0], text="Judge Boyd Skipped Court 13 Times — Judge Boyd REFUSES To Blink")
    assert any("T-03" in x for x in run(t_judge)), "T-03 judge twice"
    t_caps = [dict(t) for t in good]
    t_caps[0] = dict(t_caps[0], text="He Skipped His Own Sentencing 13 Times — " + J + " Refuses To Blink")
    assert any("T-04" in x for x in run(t_caps)), "T-04 no caps"
    t_colon = [dict(t) for t in good]
    t_colon[0] = dict(t_colon[0], text="He Skipped Sentencing: 13 Times — " + J + " REFUSES To Blink")
    assert any("T-05" in x for x in run(t_colon)), "T-05 colon"
    t_verdict = [dict(t) for t in good]
    t_verdict[0] = dict(t_verdict[0], text="He Skipped Court 13 Times — " + J + " Sentenced Him To 11 Years")
    assert any("T-06" in x for x in run(t_verdict)), "T-06 verdict reveal"
    t_number = [dict(t) for t in good]
    t_number[2] = dict(t_number[2], style="number", text="99 Failed Court Dates Later — " + J + " READS The Record")
    assert any("T-07" in x for x in run(t_number)), "T-07 invented number"
    t_surname = [dict(t) for t in good]
    t_surname[0] = dict(t_surname[0], text="Maldonado Skipped Court 13 Times — " + J + " REFUSES To Blink")
    assert any("T-12" in x for x in run(t_surname)), "T-12 surname"
    t_short = [dict(t) for t in good]
    t_short[4] = dict(t_short[4], text="Too Short — " + J + " Cries", style="human")
    assert any("T-02" in x for x in run(t_short)), "T-02 length"
    return "number normaliser + 8 title rule families"


def _t12_fixtures():
    """Mock docket shared by t12 (mode all) and t44 (as-is): segs, compact lines, 3 cases, Pass A reply, Pass B maker."""
    from ucf import transcript

    def S(a, b, text):
        return {"start": float(a), "end": float(b), "text": text}

    segs = []
    segs += [S(600, 604, "All right. Court is calling 2024 CR0001, state versus John Testor."),
             S(604, 610, "Are you Mr. Testor? Yes ma'am. How do you plead?"),
             S(960, 966, "I was terrified of prison, that is the honest truth."),
             S(966, 972, "You were on probation for the same charge from 2019."),
             S(1080, 1086, "I sentence you to time served on both counts."),
             S(1140, 1146, "You failed to appear on thirteen occasions.")]
    segs += [S(1146, 1150, "Good luck to you sir, you are free to go.")]
    segs += [S(1800, 1804, "Calling 2024 CR0002, state versus Mary Plead. Parties announce."),
             S(2100, 2106, "You have six warrants from 2011 and you still did not come to court."),
             S(2280, 2286, "The court finds you guilty on both files."),
             S(2340, 2344, "You will be taken into custody. Thank you, counsel.")]
    segs += [S(3000, 3004, "Calling 2024 CR0003, cause number 2024 CR0003, reset only."),
             S(3020, 3024, "We will reset this matter to December first.")]
    lines = transcript.compact_lines(segs)

    def phases(c_in, ruling, wrap, call_ev):
        return [{"phase": "call", "tc": c_in, "evidence": call_ev},
                {"phase": "ruling", "tc": ruling, "evidence": "the court finds"},
                {"phase": "wrap_up", "tc": wrap, "evidence": "free to go"}]

    caseA = {"id": 1, "name": "John Testor", "cause_no": "2024 CR0001", "in": "0:10:00", "out": "0:19:30",
             "status": "used", "charge": "Failure to appear", "facing": "Up to 1 year",
             "question": "Will thirteen skipped court dates send him to jail?", "monetisation": "OK",
             "ruling_tc": "0:18:00", "result": {"sentence": "Time served", "conditions": "Released"},
             "interrupted": False, "segments": None, "ruling_deferred": False,
             "phases": phases("0:10:00", "0:18:00", "0:19:00", "court is calling 2024 CR0001"),
             "boundary": {"out_evidence": "free to go"},
             "virality": {"factors": {"judge_confrontation": 15, "emotion": 8, "surprise_ruling": 12,
                                      "numbers": 9, "topic_click": 10, "completeness": 10, "av_quality": 4},
                          "why": "Thirteen skipped dates and a 2019 file the judge opens on the spot"},
             "overlays": [{"tc": "0:11:30", "kind": "fact", "text": "He missed court thirteen times before today",
                           "dur": 7, "ref_tc": None, "evidence": "thirteen occasions"},
                          {"tc": "0:15:00", "kind": "coming_up", "text": "Coming up: the judge opens the 2019 file",
                           "dur": 7, "ref_tc": "0:16:30", "evidence": "from 2019"}]}
    caseB = dict(caseA, id=2, name="Mary Plead", cause_no="2024 CR0002", in_="0:30:00", **{"in": "0:30:00"})
    caseB = {"id": 2, "name": "Mary Plead", "cause_no": "2024 CR0002", "in": "0:30:00", "out": "0:39:30",
             "status": "used", "charge": "Failure to appear x2", "facing": "County jail",
             "question": "Will six warrants follow her into the courtroom?", "monetisation": "OK",
             "ruling_tc": "0:38:00", "result": {"sentence": "Guilty on both files", "conditions": "Custody"},
             "interrupted": False, "segments": None, "ruling_deferred": False,
             "phases": phases("0:30:00", "0:38:00", "0:39:00", "calling 2024 CR0002"),
             "boundary": {"out_evidence": "taken into custody"},
             "virality": {"factors": {"judge_confrontation": 12, "emotion": 6, "surprise_ruling": 8,
                                      "numbers": 7, "topic_click": 8, "completeness": 10, "av_quality": 4},
                          "why": "Six warrants read out loud one after another"},
             "overlays": [{"tc": "0:35:10", "kind": "coming_up", "text": "Coming up: the judge reads both warrants",
                           "dur": 7, "ref_tc": "0:36:30", "evidence": "six warrants from 2011"}]}
    caseC = {"id": 3, "name": "Reset Only", "cause_no": "2024 CR0003", "in": "0:50:00", "out": "0:51:00",
             "status": "skipped", "reject_reason": "under 8:00", "charge": "Reset", "facing": "None",
             "question": "Reset?", "ruling_tc": "0:50:40", "result": {"sentence": "Reset", "conditions": "None"},
             "phases": phases("0:50:00", "0:50:40", "0:50:55", "calling 2024 CR0003")}
    passA = {"schema": "v10", "judge_name": "Judge Test", "cases": [caseA, caseB, caseC], "videos": [],
             "gaps": [{"in": "0:00:00", "out": "0:10:00", "kind": "NON-CASE", "label": "pre-roll"},
                      {"in": "0:19:30", "out": "0:30:00", "kind": "NON-CASE", "label": "attorney talk"},
                      {"in": "0:39:30", "out": "0:50:00", "kind": "NON-CASE", "label": "attorney talk"},
                      {"in": "0:51:00", "out": "0:55:00", "kind": "NON-CASE", "label": "jurors excused"}],
             "source_file": "mock.mp4", "stream_length": "0:55:00"}

    def video_obj(case, n, name_bits, crime_num):
        J = "Judge Test"
        return {"case_ids": [case["id"]], "bridges": [], "rank": n, "n": n,
                "hook": {"in": "0:16:00", "out": "0:16:12", "spoken": "", "headline": "Thirteen Skipped Dates"} if case["id"] == 1
                        else {"in": "0:35:00", "out": "0:35:12", "spoken": "", "headline": "Six Warrants Read Out"},
                "intro_seconds": 7.47, "vo1": {"text": ""},
                "vo_final": {"text": "Two hearings, one long morning. One defendant skipped court " + crime_num +
                          " times and asked the court for one more chance. The judge opened an old file instead "
                          "and read it out loud, line by line, in front of everyone. Fair or too harsh, or exactly "
                          "right? Tell us below, and subscribe for the next hearing."},
                "quiz": {"question": "What landed this defendant in court?", "options": {"A": "Skipped court", "B": "Jury duty", "C": "Parking"},
                         "answer": "A  Skipped court"},
                "titles": ([
                    {"style": "karma", "text": f"6 Warrants And She Still Showed No Fear — {J} REFUSES To Blink",
                     "primary": True, "primary_why": "the warrant stack is the shock", "ctr_rank": 1},
                    {"style": "quote", "text": f"\"You Have Six Warrants From 2011\" — {J} SHOCKED Everyone Again", "ctr_rank": 2},
                    {"style": "number", "text": f"6 Warrants From 2011 Were Waiting — {J} RIPS Open The Entire File In Court", "ctr_rank": 3},
                    {"style": "twist", "text": f"Everyone Thought She'd Walk Free — Until {J} SHOCKED The Court", "ctr_rank": 4},
                    {"style": "human", "text": f"Her Mother Begs {J} For Mercy — The Whole Courtroom Went SILENT", "ctr_rank": 5}]
                    if case["id"] == 2 else [
                    {"style": "karma", "text": f"He Skipped His Court Dates {crime_num} Times — {J} REFUSES To Blink",
                     "primary": True, "primary_why": "strongest number plus a hard refusal", "ctr_rank": 1},
                    {"style": "quote", "text": f"\"I Was Terrified Of Prison\" — {J} SHUTS DOWN That Excuse In Court", "ctr_rank": 2},
                    {"style": "number", "text": f"{crime_num} Failed Court Dates Later — {J} RIPS Open The Entire Old File", "ctr_rank": 3},
                    {"style": "twist", "text": f"Everyone Thought He'd Walk Free — Until {J} SHOCKED The Court", "ctr_rank": 4},
                    {"style": "human", "text": f"His Mother Begs {J} For Mercy — The Whole Courtroom Went SILENT", "ctr_rank": 5}]),
                "thumbnail": ({"window_in": "0:36:00", "window_out": "0:36:04", "look_for": "the reaction",
                               "text": "NO MORE CHANCES", "gold_word": "CHANCES", "placement": "top"}
                              if case["id"] == 2 else
                              {"window_in": "0:17:00", "window_out": "0:17:19", "look_for": "the reaction",
                               "text": "HE WAS TERRIFIED", "gold_word": "TERRIFIED", "placement": "top"}),
                "description": {"first_line": "What happens after thirteen skipped court dates?",
                                "what_happens": "The defendant returns to court after failing to appear again and again. The judge opens an old file and reads it out loud before deciding.",
                                "search_question": "What happens if you skip court in Texas?",
                                "answer": "Skipping court in Texas can lead to a warrant, a revoked bond and extra charges. At the hearing the judge hears why the date was missed and can continue probation, add conditions or revoke it entirely. In this docket the court read an older file out loud before ruling, which is why the number of missed dates mattered so much. This is a summary of one hearing, not legal advice.",
                                "related_question": "Was the judge fair? Tell us below."},
                "chapters": ([{"tc": case["in"], "label": "The hearing begins"},
                              {"tc": "0:35:30", "label": "Six warrants read out"},
                              {"tc": "0:38:00", "label": "The ruling"},
                              {"tc": "0:38:40", "label": "Taken into custody"}] if case["id"] == 2 else
                             [{"tc": case["in"], "label": "The hearing begins"},
                              {"tc": "0:15:30", "label": "Terrified of prison"},
                              {"tc": "0:16:30", "label": "The old file opens"},
                              {"tc": "0:17:30", "label": "Facing the court"}]),
                "tags": ["court", "judge", "hearing", "skipped court", "failure to appear", "courtroom",
                         "real court", "texas court", "sentencing", "docket"],
                "pinned_comment": "Fair or too harsh? Tell us below.",
                "community_post": "New hearing out now: thirteen skipped dates and an old file read out loud. Was the judge fair? Tell us what you think below.",
                "publish": {"slot": "9am ET"}, "verdict_pending": False, "followup_owed": None,
                "overlays": case.get("overlays", [])}
    return segs, lines, caseA, caseB, caseC, passA, video_obj


def t12_mode_all_orchestration():
    """12.1 #8: two-pass mock brain, mode all - 2 cases >= 8:00 + 1 short -> 2 ranked videos,
    ranking files, title/backup script-filled, carry-forward untouched."""
    import json as _json
    import os
    import tempfile
    from ucf import mode_all, config as CFG

    segs, lines, caseA, caseB, caseC, passA, video_obj = _t12_fixtures()
    tmp = Path(tempfile.mkdtemp())
    cfg = CFG.load(style="trial_tales")
    cfg.update({"brain": "mock", "mode": "all", "title_system": "v10", "_mode_source": "cli",
                "max_repair_rounds": 0, "_source_file": "mock.mp4"})
    cfg["mock_passA_replies"] = [str(tmp / "a.json")]
    cfg["mock_passB_replies"] = [str(tmp / "b1.json"), str(tmp / "b2.json")]
    (tmp / "a.json").write_text(_json.dumps(passA), encoding="utf-8")
    (tmp / "b1.json").write_text(_json.dumps({"video": video_obj(caseA, 1, "a", "13")}), encoding="utf-8")
    (tmp / "b2.json").write_text(_json.dumps({"video": video_obj(caseB, 2, "b", "6")}), encoding="utf-8")

    work = tmp / "work"
    work.mkdir()
    plan, errs = mode_all.build_plan(segs, lines, "SCAN", 3300, cfg, print, work)
    assert not errs, f"build_plan errors: {errs[:6]}"
    assert len(plan["videos"]) == 2, f"expected 2 videos, got {len(plan['videos'])}"
    assert [v["rank"] for v in plan["videos"]] == [1, 2]
    assert plan["videos"][0]["title"], "title script-filled from primary"
    assert plan["videos"][0]["backup_title"], "backup script-filled"
    skipped = [c for c in plan["cases"] if c["status"] == "skipped"]
    assert [c["id"] for c in skipped] == [3], skipped
    assert plan.get("carry_forward", None) is None
    mode_all.write_ranking(plan, work, cfg, "mock")
    assert (work / "ranking.md").exists() and (work / "ranking.csv").exists()
    assert "Thirteen" in (work / "ranking.md").read_text(encoding="utf-8") or "13" in (work / "ranking.md").read_text(encoding="utf-8")

    # same stream, Pass B on a live-style brain: the cases are packaged AT THE SAME TIME, with the same result as one by one
    import threading
    from ucf import brain as B
    live, peak, lock = [0], [0], threading.Lock()
    replies = {1: _json.dumps({"video": video_obj(caseA, 1, "a", "13")}), 2: _json.dumps({"video": video_obj(caseB, 2, "b", "6")})}

    def fake(msgs, c, save=None, on_text=None):
        if c.get("brain") == "mock":                # Pass A still replays the saved mock reply
            return orig(msgs, c, save, on_text)
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.4)
        with lock:
            live[0] -= 1
        return replies[2 if "Mary Plead" in msgs[0]["content"] else 1]
    cfg2 = dict(cfg, brain_pass_b="hive", brain_parallel_b=3, mock_passA_replies=[str(tmp / "a.json")])
    orig = B.stream_and_save
    B.stream_and_save = fake
    try:
        plan2, errs2 = mode_all.build_plan(segs, lines, "SCAN", 3300, cfg2, lambda *m: None, work)
    finally:
        B.stream_and_save = orig
    assert not errs2, errs2[:4]
    assert peak[0] == 2, f"both cases should be packaged at the same time (peak {peak[0]})"
    assert [(v["rank"], v["title"]) for v in plan2["videos"]] == [(v["rank"], v["title"]) for v in plan["videos"]], \
        "parallel Pass B must give the same videos as one by one"
    if os.environ.get("HL_DUMP_T12"):
        Path(os.environ["HL_DUMP_T12"]).write_text(_json.dumps({"plan": plan2, "segs": segs}), encoding="utf-8")
    return "2 ranked videos, skipped list, ranking.md/csv, script-filled titles; Pass B in parallel = same videos"


def t13_boundary_engine():
    """12.1 #6: synthetic signals - lawyer swap ignored, ruling floor held, wrap-up snap, next-call pull."""
    from ucf import boundary as BD
    cfg = {"mode": "all", "boundary": {"enabled": True, "window_s": 120, "ocr": "off",
                                       "weights": {"next_call": 3.0, "wrap_up": 2.0, "tile_count": 1.5,
                                                   "tile_label": 1.5, "last_name": 1.0, "silence": 1.0,
                                                   "before_ruling": -4.0, "call_inside": -5.0}}}
    case = {"id": 1, "name": "John Testor", "in": "0:10:00", "out": "0:19:30", "status": "used",
            "ruling_deferred": False,
            "phases": [{"phase": "call", "tc": "0:10:00", "evidence": "calling"},
                       {"phase": "ruling", "tc": "0:18:00", "evidence": "I sentence you"},
                       {"phase": "wrap_up", "tc": "0:19:00", "evidence": "good luck"}]}

    def mk_ev(wrap, calls, tiles, silence):
        return {"wrap_up": wrap, "call_outs": calls, "silence": silence, "tile_events": tiles,
                "video_available": False, "windows_done": ["all"]}

    # (a) lawyer swap mid-case must NOT move OUT before the ruling
    ev = mk_ev([{"tc": 1140.0, "phrase": "good luck"}], [], [{"tc": 840.0, "from": 3, "to": 2}], [])
    r = BD.refine_case(dict(case), ev, None, cfg)
    assert r and parse_tc(r[1]) >= 1083, f"OUT moved before ruling: {r}"
    # (b) wrap-up snap: OUT snaps to just after the wrap-up phrase
    ev = mk_ev([{"tc": 1150.0, "phrase": "you're free to go"}],
               [{"tc": 1172.0, "phrase": "calling cr0002"}], [], [])
    r = BD.refine_case(dict(case), ev, None, cfg, next_in=1175.0)
    assert r and 1149 <= parse_tc(r[1]) <= 1156, f"wrap-up snap off: {r}"
    # (c) next call-out pulls OUT to just before it, never past it
    ev = mk_ev([{"tc": 1080.0, "phrase": "good luck"}],
               [{"tc": 1170.0, "phrase": "court is calling cr0009"}], [], [])
    r = BD.refine_case(dict(case), ev, None, cfg, next_in=1172.0)
    assert r and parse_tc(r[1]) <= 1171.9 and parse_tc(r[1]) >= 1140, f"next-call pull off: {r}"
    # (d) confidence + signals recorded
    ev = mk_ev([{"tc": 1150.0, "phrase": "good luck"}], [{"tc": 1172.0, "phrase": "calling cr0002"}], [], [])
    c2 = dict(case)
    BD.refine_case(c2, ev, None, cfg, next_in=1175.0)
    assert "boundary" in c2 and c2["boundary"]["confidence"] >= 0 and c2["boundary"]["signals"]
    return "swap ignored, ruling floor, snap, next-call pull, confidence"


def t14_overlay_sched():
    """12.1 #4 + #5: scheduler spacing/head-tail/conflicts + safe-zone geometry for every layout."""
    from ucf import overlay_sched as OS
    # geometry: card rect inside safe zone, clear of footage, for both looks
    for look in ("tt", "ov"):
        for text in ("short fact", "a much longer fact line that wraps onto a second line for sure"):
            r = OS.card_rect(look, text)
            OS.assert_safe(look, r)
    try:
        OS.assert_safe("tt", (0, 300, 900, 500))          # squarely over the footage strip
        raise SystemExit("safe-zone assertion did not fire")
    except ValueError:
        pass
    # scheduler: head/tail exclusion, busy conflict shift, min gap
    cfg = {"overlays": {"enabled": True, "every_s": 270, "min_gap_s": 180, "skip_head_s": 40,
                        "skip_tail_s": 30, "dur_s": 7.0, "max_words": 20}}
    case = {"id": 1, "in": "0:10:00", "out": "0:19:30", "overlays": [
        {"tc": "0:11:00", "kind": "fact", "text": "fact one"},
        {"tc": "0:16:00", "kind": "coming_up", "text": "coming up", "ref_tc": "0:18:30"}]}
    # 10-min case mapped 1:1 onto a 700 s video starting at output 0 (case fills the video body)
    src_to_out = lambda tc: tc - 600 + 30.0            # case starts at output 0:30 (after hook+intro)
    out = OS.schedule(case, src_to_out, 700, [(30.0, 35.0)], cfg)
    assert out, "scheduler returned nothing"
    for i, (s, e, o) in enumerate(out):
        assert 40 <= s and e <= 700 - 30, f"head/tail violated: {s}-{e}"
        if i:
            assert s - out[i - 1][1] >= 179, f"min gap violated at {s}"
    kinds = [o["kind"] for _, _, o in out]
    assert "coming_up" in kinds, kinds
    # ref_tc too close -> coming_up dropped
    case2 = {"id": 1, "in": "0:10:00", "out": "0:19:30", "overlays": [
        {"tc": "0:15:00", "kind": "coming_up", "text": "soon", "ref_tc": "0:15:20"}]}
    assert OS.schedule(case2, src_to_out, 700, [], cfg) == []
    return "geometry + spacing + conflicts + coming_up window"


def t18_regressions():
    """Fixes from the 2026-10-25 code study: validator json import, boundary ruling floor vs wrap-up snap,
    boundary empty wrap list, TTS cache per provider, mode all hands the video to the boundary engine."""
    import copy
    import inspect
    from ucf import boundary as BD, config as CFG, tts as TTS, validate as VAL
    import run_stream
    cfg = CFG.load(style="trial_tales")
    CFG.apply_mode(cfg, "30")
    # 1. a dict community_post without "text" must not crash the validator
    plan = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
    plan["videos"][0]["community_post"] = {"body": "Who was right?"}
    VAL.validate(plan, STREAM_LEN, None, cfg)
    # 2. wrap-up snap never moves OUT before the ruling floor
    case = {"id": 1, "name": "Test Case", "in": "0:10:00", "out": "0:20:00",
            "phases": [{"phase": "ruling", "tc": "0:19:00"}]}
    ev = {"call_outs": [], "wrap_up": [{"tc": parse_tc("0:18:55"), "phrase": "anything further"}],
          "ruling": [], "silence": [], "tile_events": [], "video_available": False}
    _old, new, _c = BD.refine_case(case, ev, None, cfg)
    assert parse_tc(new) >= parse_tc("0:19:03"), f"OUT {new} cuts the ruling at 0:19:00"
    # 2b. the snap keeps the whole wrap-up line (lands after its END, not its start)
    case = {"id": 1, "name": "Test Case", "in": "0:10:00", "out": "0:20:00", "phases": []}
    ev["wrap_up"] = [{"tc": parse_tc("0:19:40"), "end": parse_tc("0:19:45"), "phrase": "good luck"}]
    _old, new, _c = BD.refine_case(case, ev, None, cfg)
    assert parse_tc(new) >= parse_tc("0:19:45"), f"OUT {new} cuts the wrap-up line (ends 0:19:45)"
    # 3. every wrap-up past the window: no crash
    case = {"id": 1, "name": "Test Case", "in": "0:10:00", "out": "0:20:00", "phases": []}
    ev["wrap_up"] = [{"tc": parse_tc("0:20:20"), "phrase": "good luck"}]
    BD.refine_case(case, ev, None, cfg, next_in=parse_tc("0:20:10"))
    # 4. a backup voice is never reused once the first provider works again
    made = []
    saved = dict(TTS.PROVIDERS)
    try:
        def down(text, out, c, tmp):
            raise RuntimeError("ai33 down")

        def up(text, out, c, tmp):
            made.append("ai33")
            TTS._dummy(text, out, c, tmp)
        tc = {"tts_order": ["ai33", "dummy"], "ai33_voice": "v"}
        with tempfile.TemporaryDirectory() as td:
            TTS.PROVIDERS["ai33"] = down
            w1 = TTS.synth("A short test line for the cache.", td, tc)
            TTS.PROVIDERS["ai33"] = up
            w2 = TTS.synth("A short test line for the cache.", td, tc)
            assert made == ["ai33"] and w1 != w2, "fallback voice was reused after ai33 came back"
            assert TTS.synth("A short test line for the cache.", td, tc) == w2 and made == ["ai33"], "ai33 cache miss"
    finally:
        TTS.PROVIDERS.update(saved)
    # 5. mode all passes the video file + scan to build_plan
    src = inspect.getsource(run_stream.stage_plan)
    assert "video_path=R.video_path" in src and "scan_rep=R.rep" in src, "mode all does not hand the video to build_plan"
    return "validator json, ruling floor, whole wrap-up line, empty wrap, tts cache per provider, mode-all video hand-over"


def t10_end_to_end():
    if not (FIX / "r1.mp4").exists():
        return "SKIPPED (test clips tests/fixtures/rv_clips are not in the repo - Mac dev machine only)"
    out_root = ROOT / "output"
    for old in out_root.glob("2026-*_lVQ79x0Hd_w*"):
        shutil.rmtree(old)                     # cached parts would fake a pass
    for old in (ROOT / "work" / "lVQ79x0Hd_w").glob("*.mp4"):
        old.unlink()
    # Same idea as _test_cfg(): the fixture is a v9 plan of 28:35, so pin the legacy band + title system instead
    # of reading the owner's live config.json (its 50-70 min rule made this test fail regardless of the code).
    owner = json.loads((ROOT / "config.json").read_text(encoding="utf-8")) if (ROOT / "config.json").exists() else {}
    tcfg = ROOT / "work" / "_selftest" / "e2e_config.json"
    tcfg.parent.mkdir(parents=True, exist_ok=True)
    tcfg.write_text(json.dumps(dict(owner, runtime_min=20 * 60, runtime_max=30 * 60, title_system="v9"), indent=1),
                    encoding="utf-8")
    cmd = [sys.executable, str(ROOT / "run_stream.py"), "--config", str(tcfg),
           "--video-file", str(FIX / "r1.mp4"), "--stream-id", "lVQ79x0Hd_w",
           "--stream-length", "3:00:23", "--transcript-file", str(NEXLEV),
           "--plan", str(PLAN_FILE), "--brain", "manual", "--tts", "dummy", "--confirm-tts"]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=2400)
    assert r.returncode == 0, f"run_stream exited {r.returncode}:\n...{r.stdout[-1500:]}\n{r.stderr[-500:]}"
    folders = list(out_root.glob("2026-*_lVQ79x0Hd_w_*/Video_01_*"))
    assert folders, f"no video folder:\n{r.stdout[-800:]}"
    d = folders[0]
    qc = json.loads((d / "qc.json").read_text(encoding="utf-8"))
    assert qc.get("ok") is True, f"QC not ok: {json.dumps(qc)[:400]}"
    vid = d / "video.mp4"
    assert vid.exists() and vid.stat().st_size > 20_000_000, "video.mp4 missing/too small"
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "default=nw=1:nk=1", str(vid)], capture_output=True, text=True).stdout)
    assert 1500 <= dur <= 1950, f"video duration {dur/60:.1f} min outside the 25-32.5 min band"
    md = (d / "metadata.txt").read_text(encoding="utf-8")
    assert "GUN" in md and "chapters" in md.lower(), "metadata missing title/chapters"
    rows = (d / "footage_log.csv").read_text(encoding="utf-8").strip().splitlines()
    assert len(rows) > 5 and "youtu.be" in " ".join(rows), "footage log incomplete"
    assert (d / "contact_sheet.jpg").exists(), "no contact sheet"
    return f"{dur/60:.1f} min, QC ok, {len(rows)-1} footage rows"


def t22_watermark():
    """Anti-copy watermark: text PNG, filter graph, a real 12 s clip gets a visible, moving, 25% watermark; audio + length unchanged."""
    import numpy as np
    from PIL import Image
    from ucf import config, watermark as WM
    from ucf.render import probe_dur as probe
    tmp = Path(tempfile.mkdtemp(prefix="wmtest_"))
    try:
        png = tmp / "wm.png"
        w, h = WM.render_text_png("Trial Tales", png, 34)
        assert 100 < w < 400 and 30 < h < 90, f"text png size {w}x{h}"
        assert "geq=" in WM.filter_graph() and "overlay=" in WM.filter_graph()
        src = tmp / "src.mp4"
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x303030:s=1920x1080:r=30:d=12",
                            "-f", "lavfi", "-i", "sine=f=440:d=12", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-300:]
        cfg = dict(config.load(style="trial_tales"))
        assert cfg["watermark"] is True and WM.text_for(cfg) == "Trial Tales", "default must be ON with the channel name"
        dst = tmp / "wm.mp4"
        shutil.copy(src, dst)
        assert WM.apply_in_place(dst, dict(cfg, watermark_every=4.0), "teststream:1", "libx264", lambda *_: None) == "Trial Tales"
        d0, d1 = probe(src), probe(dst)
        assert abs(d0 - d1) < 0.2, f"length changed {d0} -> {d1}"
        a1 = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(dst)],
                            capture_output=True, text=True).stdout.strip()
        assert a1 == "aac", f"audio not copied: {a1!r}"
        spots = []
        for t in (2.0, 6.0, 10.0):                  # the middle of three different 4 s slots (fully faded in)
            f = tmp / f"f{int(t)}.png"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(dst), "-frames:v", "1", str(f)], check=True)
            im = np.asarray(Image.open(f).convert("L")).astype(int)
            ys, xs = np.where(im > 0x30 + 12)       # brighter than the 0x30 background = watermark pixels
            assert len(xs) > 40, f"no watermark visible at {t}s"
            spots.append((int(xs.mean()) // 100, int(ys.mean()) // 100))
            peak = im.max()
            assert peak < 0x30 + 100, f"watermark too strong ({peak}) - should be ~25%"
        assert len(set(spots)) >= 2, f"watermark never moved: {spots}"
        # switch off
        assert WM.apply_in_place(dst, dict(cfg, watermark=False), "x", "libx264", lambda *_: None) is None
        return f"visible at 3 times, moved {spots}, audio copied, length {d1:.1f}s"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t23_brain_retry():
    """Hive-only: a repair round that fails (runaway reply) is capped, then a FRESH conversation on the same brain succeeds."""
    from ucf import brain as B, config, mode_all as MA
    assert config.DEFAULTS["brain_fallback"] == "" and json.loads((ROOT / "config.json").read_text(encoding="utf-8")).get("brain_fallback", "") == "", \
        "Claude fallback must be OFF"
    calls = []
    seq = [('{"cases": []}', None), (None, B.BrainStop("hit max_tokens")), ('{"cases": [1]}', None)]

    def fake(msgs, cfg, save=None, on_text=None):
        txt, exc = seq[len(calls)]
        calls.append(cfg.get("max_tokens"))
        if exc:
            raise exc
        return txt
    orig_s, orig_v = B.stream_and_save, MA.VAL.validate
    B.stream_and_save = fake
    MA.VAL.validate = lambda plan, sl, segs, cfg: (["bad item"] if plan.get("cases") == [] else [], [])
    try:
        plan, errs = MA._pass_a_loop({"brain": "hive", "max_repair_rounds": 2, "max_tokens": 64000, "brain_attempts": 2,
                                      "brain_fallback": ""}, "p", 100, [], lambda *a: None, None)
    finally:
        B.stream_and_save, MA.VAL.validate = orig_s, orig_v
    assert plan == {"cases": [1]} and not errs, (plan, errs)
    assert len(calls) == 3, f"expected 3 calls (round1, failed repair, fresh attempt), got {len(calls)}"
    assert calls[1] < 64000 and calls[2] == 64000, f"repair round must be capped, fresh attempt not: {calls}"
    return f"capped repair round ({calls[1]} tokens), fresh attempt on the same brain passed, fallback is off"


def t24_download_fallback():
    """A failing first download strategy (YouTube changed a client) falls through to the next one and succeeds."""
    import tempfile
    from ucf import download
    tmp = Path(tempfile.mkdtemp(prefix="dltest_"))
    seen = []
    real = subprocess.run

    def fake(cmd, *a, **k):
        if "--help" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="--remote-components", stderr="")
        if cmd[0] == "ffprobe":                     # the quality line printed after a download
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")
        seen.append(" ".join(map(str, cmd)))
        ok = len(seen) >= 3                         # 1st and 2nd strategy fail, the 3rd works
        if ok:
            (tmp / "source.mp4").write_bytes(b"0" * 11_000_000)
        return subprocess.CompletedProcess(cmd, 0 if ok else 1, stdout="", stderr="")
    download._HELP.clear()
    subprocess.run = fake
    real_online, download.online = download.online, (lambda *a, **k: True)     # a failed try here is YouTube, not the internet
    try:
        out = download.fetch_video("https://youtu.be/x", "x", tmp, {"max_height": 1080, "yt_dlp_extra_args": ["--extractor-args", "youtube:player_client=tv,android"]})
    finally:
        subprocess.run, download.online = real, real_online
        shutil.rmtree(tmp, ignore_errors=True)
    assert len(seen) == 3, seen
    assert "player_client=tv,android" in seen[0] and "player_client=tv,android" not in seen[1], "2nd try must not reuse the configured clients"
    assert "web_safari" in seen[2]
    return "3 strategies: configured -> default clients -> tv+web_safari; the 3rd succeeded"


def t26_pass_a_salvage():
    """Repair cap counts the thinking tokens; a case the brain cannot fix is set aside instead of failing the stream; C-04 says where."""
    from ucf import brain as B, mode_all as MA, validate as VAL
    big = MA._repair_cfg({"max_tokens": 64000}, "x" * 6000, 1, prev_out=20794)
    assert big["max_tokens"] >= 27000, f"cap must follow the real output tokens (thinking model): {big['max_tokens']}"
    plan = {"cases": [{"id": "1", "name": "A", "status": "used", "in": "0:00:00", "out": "0:10:00"},
                      {"id": "5", "name": "B", "status": "used", "in": "0:10:00", "out": "0:20:00"}]}
    orig = VAL.validate
    VAL.validate = lambda p, sl, segs, cfg: ([f"case {c['id']} ({c['name']}): C-04 x" for c in p["cases"]
                                              if c["id"] == "5" and c["status"] == "used"], [])
    try:
        saved = MA._salvage_cases(plan, ["case 5 (B): C-04 x"], 1200, [], {}, lambda *a: None)
        assert saved and saved["cases"][1]["status"] == "skipped" and saved["cases"][1]["needs_review"], saved
        assert saved["cases"][0]["status"] == "used" and plan["cases"][1]["status"] == "used", "other case kept, input untouched"
        assert MA._salvage_cases(plan, ["Pass A: not valid JSON"], 1200, [], {}, lambda *a: None) is None, "stream-level error: no salvage"
    finally:
        VAL.validate = orig
    segs = [{"start": 5, "text": "calling CR2469 State versus A"}, {"start": 400, "text": "the court is calling cause number 12"}]
    c = {"id": "1", "name": "A", "status": "used", "in": "0:00:00", "out": "0:12:00"}
    e = [x for x in VAL.validate({"cases": [c]}, 1200, segs, {"mode": "all", "title_system": "old"})[0] if "C-04" in x]
    assert e and "at 6:40" in e[0] and "recall_ok" in e[0], e
    c["recall_ok"] = ["6:40"]
    e = [x for x in VAL.validate({"cases": [c]}, 1200, segs, {"mode": "all", "title_system": "old"})[0] if "C-04" in x]
    assert not e, e
    return "cap 1.3x real output tokens, unfixable case set aside (rest kept), C-04 names the time + recall_ok works"


def t27_processing_time():
    """End-of-run PROCESSING TIME block (total + per stage) and the one-line-per-run history CSV."""
    import csv as _csv
    from ucf import runclock as C
    C.reset()
    C.T["start"] -= 4000
    C.stage("download")
    C.T["cur_t"] -= 600
    C.stage("brain (plan)")
    C.T["cur_t"] -= 130
    out = C.lines(stream_len=5160, videos=2)
    assert out[0].startswith("PROCESSING TIME  1h 06m") and any("download" in x and "10m 00s" in x for x in out), out
    assert any("per video" in x for x in out) and C.T["printed"], out
    tmp = Path(tempfile.mkdtemp())
    try:
        C.history(tmp / "h.csv", stream_id="a", videos=2)
        C.history(tmp / "h.csv", stream_id="b", videos=1, cost_usd=0.04)
        rows = list(_csv.DictReader((tmp / "h.csv").open(encoding="utf-8")))
        assert [r["stream_id"] for r in rows] == ["a", "b"] and rows[1]["cost_usd"] == "0.04", rows
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return f"{out[0].strip()} | per-stage lines + history csv ok"


def t28_finish():
    """End of run: cleanup deletes only the downloaded stream + render temp files (never videos, voice cache, own file); upload list."""
    from ucf import config, finish as F
    assert config.DEFAULTS["cleanup_after_run"] == "always", "cleanup must run by default (no question)"
    tmp = Path(tempfile.mkdtemp())
    try:
        work, out = tmp / "work" / "sid", tmp / "out" / "run"
        for f, n in ((work / "source.mp4", 5000), (work / "transcript.json", 10), (work / "tts" / "a.mp3", 300),
                     (out / "01_A" / "video.mp4", 900), (out / "01_A" / "thumbnail.jpg", 50), (out / "01_A" / "_work" / "c1.mp4", 700),
                     (out / "02_B" / "_work" / "c1.mp4", 400)):          # 02_B has no video.mp4 -> its temp files stay
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x" * n)
        names = sorted(str(p.relative_to(tmp)) for p, _, _ in F.cleanup_candidates(work, out))
        assert names == [str(Path("out/run/01_A/_work")), str(Path("work/sid/source.mp4"))], names
        assert not F.cleanup_candidates(work, out, own_video_file=work / "source.mp4")[0][0].name.startswith("source"), "own file kept"
        freed = F.cleanup({"cleanup_after_run": "always"}, work, out, None, lambda *a: None)
        assert freed == 5700 and (out / "01_A" / "video.mp4").exists() and (work / "tts" / "a.mp3").exists() \
            and (work / "transcript.json").exists() and (out / "02_B" / "_work").exists() and not (work / "source.mp4").exists()
        assert F.cleanup({"cleanup_after_run": "never"}, work, out, None) == 0
        plan = {"cases": [{"name": "Z", "in": "1:00:00", "out": "1:10:00", "needs_review": True, "reject_reason": "C-04"}]}
        ul = F.upload_list(plan, [(2, "02_B", 700, False, {"rank": 2, "title": "T2"}, {"note": "loud"}),
                                  (1, "01_A", 900, True, {"rank": 1, "title": "T1", "backup_title": "B1"}, {})], out)
        txt = ul.read_text(encoding="utf-8")
        assert txt.index("01_A") < txt.index("02_B") and "T1" in txt and "QC CHECK - loud" in txt and "NEEDS REVIEW" in txt, txt
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "cleanup frees stream + render temp only (videos, voice cache, transcript kept); upload list ranked + review list"


def t29_download_quality():
    """Stream download picks the HIGHEST-bitrate 720p (VP9 1.7 Mbps), not the starved H.264 one (0.47 Mbps); AV1 is skipped."""
    from ucf import config, download as D
    fm = lambda i, ext, vc, ac, h, tbr: {"format_id": i, "url": "https://x/" + i, "ext": ext, "vcodec": vc, "acodec": ac, "height": h,
                                         "width": h * 16 // 9 if h else None, "tbr": tbr, "protocol": "https"}   # noqa: E731
    info = {"id": "t", "title": "t", "extractor": "youtube", "extractor_key": "Youtube", "webpage_url": "https://www.youtube.com/watch?v=t",
            "formats": [fm("140", "m4a", "none", "mp4a.40.2", None, 129), fm("136", "mp4", "avc1.4d401f", "none", 720, 473),
                        fm("609", "mp4", "vp09.00.31.08", "none", 720, 1677), fm("399", "mp4", "av01.0.05M.08", "none", 720, 2100),
                        fm("135", "mp4", "avc1.4d401e", "none", 480, 250)]}
    tmp = Path(tempfile.mkdtemp())
    try:
        (tmp / "info.json").write_text(json.dumps(info), encoding="utf-8")
        cfg = config.load()
        r = subprocess.run([sys.executable, "-m", "yt_dlp", "--load-info-json", str(tmp / "info.json"), "-S", cfg["download_sort"],
                            "-f", D.video_format(cfg), "--print", "format_id"], capture_output=True, text=True)
        got = (r.stdout.strip().splitlines() or [r.stderr[-200:]])[-1]
        assert got == "609+140", f"picked {got} (expected the 1.7 Mbps VP9 609 + audio 140)"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=3", "-c:v", "libx264",
                        "-b:v", "400k", str(tmp / "low.mp4")], check=True)
        line, low = D.describe(tmp / "low.mp4")
        assert low and "low bitrate" in line, line
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # a refused full-quality download is not retried by every queued job of the same stream (2026-11-25: ~5 min each)
    import run_stream as RS
    tmp = Path(tempfile.mkdtemp())
    try:
        assert RS._upgrade_failed_age(tmp) is None
        RS._upgrade_failed(tmp, "The page needs to be reloaded.")
        assert 0 <= RS._upgrade_failed_age(tmp) < 0.1
        (tmp / "upgrade_failed.json").write_text(json.dumps({"at": time.time() - 7 * 3600, "why": "x"}))
        assert RS._upgrade_failed_age(tmp) is None, "after 6 h the better copy is tried again"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "picks 609+140 (VP9 1.7 Mbps) over 136 (H.264 0.47 Mbps), AV1 skipped; low-bitrate source is flagged; failed upgrade not retried for 6 h"


def t30_windows_run_fixes():
    """2026-11-01 run: shared surname is not 'another person'; a 360p cached download is spotted; a 360p download makes the
    next strategy try for 720p; the thumbnail temp png is closed before it is deleted."""
    from ucf import download as D, validate as VAL
    mk = lambda cid, name: {"id": cid, "name": name}                                      # noqa: E731
    cases = [mk(2, "Leila Vasquez"), mk(7, "Marco Antonio Moreno Vasquez"), mk(16, "Unnamed female defendant"),
             mk(18, "Kevin Rodriguez (counsel appointment)")]
    low = "the defendant vasquez told the court he was sorry. subscribe for the next hearing."
    mine = {t for c in cases if c["id"] == 7 for t in VAL._clean_name(c["name"]).split()}
    hits = [c["name"] for c in cases if c["id"] != 7 and VAL.names_other(low, c["name"], mine)]
    assert not hits, f"false 'not in this video' hits: {hits}"
    assert VAL.names_other("then kevin rodriguez walked in", "Kevin Rodriguez (counsel appointment)", mine), "a real other name still counts"
    assert VAL.names_other("leila vasquez was next", "Leila Vasquez", mine), "the other person's full name still counts"
    assert "rodriguez" in VAL._clean_name("Kevin Rodriguez (counsel appointment)") and "counsel" not in VAL._clean_name("Kevin Rodriguez (counsel appointment)")
    tmp = Path(tempfile.mkdtemp())
    real = subprocess.run
    try:
        real(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=3", "-c:v", "libx264", "-b:v", "180k",
              str(tmp / "s360.mp4")], check=True)
        real(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=3", "-c:v", "libx264", "-b:v", "1600k",
              str(tmp / "s720.mp4")], check=True)
        meta = {"best_height": 720, "best_kbps": 1677}
        assert "360p" in D.worse_than_available(tmp / "s360.mp4", meta)
        assert D.worse_than_available(tmp / "s720.mp4", meta) == ""
        work, n = tmp / "w", [0]
        work.mkdir()

        def fake(cmd, *a, **k):
            if cmd[0] != "ffprobe" and "--help" not in cmd and ("yt-dlp" in " ".join(map(str, cmd[:3])) or "yt_dlp" in " ".join(map(str, cmd[:3]))):
                n[0] += 1                                   # 1st strategy only gets 360p, 2nd gets 720p
                shutil.copy(tmp / ("s360.mp4" if n[0] == 1 else "s720.mp4"), work / "source.mp4")
                with (work / "source.mp4").open("ab") as f:
                    f.write(b"\0" * 11_000_000)
                return subprocess.CompletedProcess(cmd, 0, stdout="--remote-components", stderr="")
            return real(cmd, *a, **k)
        D._HELP.clear()
        subprocess.run = fake
        try:
            out = D.fetch_video("https://youtu.be/x", "x", work, {"max_height": 1080}, meta)
        finally:
            subprocess.run = real
        assert n[0] == 2 and D.probe_video(out)[0] == 720 and not (work / "source_low.mp4").exists(), (n, D.probe_video(out))
        from ucf import faces as FC
        if FC.available():
            png = tmp / "t.png"
            real(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1", "-frames:v", "1", str(png)], check=True)
            FC.detect(png)
            png.unlink()                                    # Windows: fails if detect() left the file open
    finally:
        subprocess.run = real
        shutil.rmtree(tmp, ignore_errors=True)
    return "shared surname / generic words not flagged; 360p cache spotted; 360p download -> next strategy got 720p"


def t31_load_limits():
    """CPU no longer at 100%: x264 gets a thread cap (75% of cores by default), the run lowers its own priority."""
    import os
    from ucf import load as LD, render
    n = os.cpu_count() or 4
    assert LD.cpu_threads({}) == max(2, int(n * 0.75)) and LD.cpu_threads({"cpu_threads": "all"}) == n and LD.cpu_threads({"cpu_threads": 1}) == 1
    render.pick_encoder({"encoder": "libx264", "cpu_threads": 2})
    v = render.venc("libx264")
    assert v[v.index("-threads") + 1] == "2", v
    assert "-threads" not in render.venc("h264_nvenc"), "GPU encoder: no CPU thread option"
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from ucf import load; "
                        "print(load.lower_priority({}) or 'unchanged')", str(ROOT)], capture_output=True, text=True)
    assert r.stdout.strip() == "below_normal", r.stdout + r.stderr
    render.pick_encoder({"encoder": "libx264"})
    return f"x264 threads capped ({LD.cpu_threads({})} of {n}), priority below_normal"


def t32_clips_only():
    """Clips only: hook (10-20 s) + case, brain removes + transcript dead air cut, frame-accurate H.264, editor guide with clip times."""
    from ucf import clips as CL, config, render
    tmp = Path(tempfile.mkdtemp())
    try:
        src = tmp / "src.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=200", "-f", "lavfi",
                        "-i", "sine=f=440:d=200", "-c:v", "libx264", "-preset", "ultrafast", "-g", "150", "-c:a", "aac", "-shortest",
                        str(src)], check=True)
        segs = [{"start": float(t), "end": float(t) + 4.0, "text": "words"} for t in range(10, 60, 4)] + \
               [{"start": float(t), "end": float(t) + 4.0, "text": "words"} for t in range(90, 200, 4)]      # silence 62-90
        case = {"id": 1, "name": "Jane Roe", "in": "0:00:10", "out": "0:03:00", "charge": "Theft", "question": "Jail?",
                "removes": [{"in": "0:01:40", "out": "0:01:50"}],
                "overlays": [{"tc": "0:01:20", "kind": "fact", "text": "She had three priors", "dur": 7},
                             {"tc": "0:01:10", "kind": "coming_up", "text": "Coming up: the ruling", "dur": 6}]}
        video = {"n": 1, "rank": 1, "case_ids": [1], "hook": {"in": "0:02:00", "out": "0:02:05", "headline": "SHE LAUGHED"},
                 "vo_final": {"text": "One hearing, one hard lesson. Fair or too harsh? Tell us below and subscribe for the next one."},
                 "titles": [{"style": "karma", "text": "She Laughed In Court", "primary": True}], "thumbnail": {"text": "SHE LAUGHED",
                 "gold_word": "LAUGHED", "window_in": "0:02:01", "window_out": "0:02:03"},
                 "description": {"first_line": "What happens next?", "what_happens": "A hearing."},
                 "chapters": [{"tc": "0:00:10", "label": "Start"}, {"tc": "0:02:30", "label": "Ruling"}], "tags": ["court"]}
        cfg = dict(config.load(), clips_dead_air_s=10, clips_dead_air_pad=0.7)
        enc = render.pick_encoder(dict(cfg, encoder="libx264", x264_preset="ultrafast"))     # test speed only
        res = CL.make({"cases": [case], "source_file": "src.mp4"}, video, case, segs, src, tmp / "out", cfg, enc, lambda *a: None)
        hook = 10.0                                                         # 5 s hook stretched to the 10 s minimum
        expect = hook + (170 - 10 - (90 - 0.7 - (62 + 0.7)))                # case 10-180 minus brain remove 10 s, minus the gap
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height:format=duration", "-of", "json",
                            str(res["final"])], capture_output=True, text=True)
        info = json.loads(r.stdout)
        dur = float(info["format"]["duration"])
        assert abs(dur - expect) < 0.25 and abs(res["total"] - expect) < 0.05, (dur, res["total"], expect)
        v = [st for st in info["streams"] if st.get("codec_name") == "h264"][0]
        assert (v["width"], v["height"]) == (640, 360), "native resolution, no upscale"
        g = (tmp / "out" / "EDITOR_GUIDE.txt").read_text(encoding="utf-8")
        for need in ("HOOK TITLE", "SHE LAUGHED", "She had three priors", "SUBSCRIBE CTA", "VO 1 - closing narration",
                     "She Laughed In Court", "removed 1:03-1:29", "removed 1:40-1:50"):
            assert need in g, f"guide misses {need!r}"
        # both overlays sat in the cut silence -> both land after it, one after the other (never stacked)
        assert "1:03-1:09" in g and "1:11-1:18" in g, g
        assert list((tmp / "out").glob("thumbnail_frame_*.jpg")), "thumbnail frames"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return f"clip {dur:.1f}s = 10 s hook + case minus brain remove + dead air; H.264 640x360 native; guide with overlays/CTA/VO/titles"


def t33_run_smoke():
    """run_stream.py really starts (a whole-run crash at the first line once slipped through: os shadowed in main)."""
    tmp = Path(tempfile.mkdtemp())
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x180:d=20", "-f", "lavfi",
                        "-i", "sine=d=20", "-shortest", str(tmp / "t.mp4")], check=True)
        (tmp / "tr.json").write_text(json.dumps([{"start": 0, "end": 5, "text": "calling CR1234 state versus test"},
                                                  {"start": 5, "end": 20, "text": "hello court"}]), encoding="utf-8")
        sid = "smoketest_" + tmp.name[-6:]
        for m in ("all", "clips"):
            r = subprocess.run([sys.executable, str(ROOT / "run_stream.py"), "--video-file", str(tmp / "t.mp4"), "--stream-id", sid,
                                "--transcript-file", str(tmp / "tr.json"), "--stage", "scan", "--mode", m],
                               capture_output=True, text=True, cwd=ROOT, timeout=120)
            assert r.returncode == 0 and "stopped after scan" in r.stdout, (m, r.stdout[-600:] + r.stderr[-1500:])
    finally:
        shutil.rmtree(ROOT / "work" / sid, ignore_errors=True)
        src = ROOT / "state" / "sources.json"
        try:                                                      # leave no trace of the smoke run in the sources map
            d = json.loads(src.read_text(encoding="utf-8"))
            if d.pop(f"{sid}.mp4", None) is not None:
                src.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)
    return "run_stream starts and stops cleanly in mode all + clips"


def t34_bulk_queue():
    """Bulk queue: links run one after the other, a failure does not stop the queue, the queue file empties, failed links are kept."""
    sys.path.insert(0, str(ROOT / "tools"))
    import launcher as LA
    answers = iter(["https://youtu.be/AAA https://youtu.be/BBB", "https://youtu.be/CCC", "", ""])
    ran = []
    orig = (LA.ask, LA.subprocess.run, LA.pick_run, LA.QUEUE)
    tmp = Path(tempfile.mkdtemp())

    seen_cmds = []

    def fake_run(cmd, *a, **k):
        ran.append(cmd[2])
        seen_cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, 1 if "BBB" in cmd[2] else 0)
    LA.ask = lambda prompt, default="": next(answers, default)
    LA.subprocess.run = fake_run
    LA.pick_run = lambda: ("trial_tales", "clips")      # never touches the PC's own .style / .mode choices
    LA.QUEUE = tmp / "queue.txt"
    failed_file = ROOT / "state" / "queue_failed.txt"
    had_failed = failed_file.exists()
    try:
        import ucf.finish as F
        n0, o0 = F.notify, F.open_folder
        F.notify, F.open_folder = (lambda *a, **k: None), (lambda *a, **k: None)
        LA.bulk()
        F.notify, F.open_folder = n0, o0
        assert [u.rsplit("/", 1)[1] for u in ran] == ["AAA", "BBB", "CCC"], ran
        assert all("--mode" in c and c[c.index("--mode") + 1] == "clips" for c in seen_cmds), "every queued stream gets the chosen mode"
        assert not LA.QUEUE.exists(), "queue file must be gone when the queue is done"
        assert "BBB" in failed_file.read_text(encoding="utf-8")
    finally:
        LA.ask, LA.subprocess.run, LA.pick_run, LA.QUEUE = orig
        if not had_failed:
            failed_file.unlink(missing_ok=True)
        shutil.rmtree(tmp, ignore_errors=True)
    return "3 links in order, the failed one noted and the queue went on, queue file cleared"


def t35_render_cache():
    """A re-render after an update must not reuse stale pieces (the removed Justice Served frame came back from an old 00_hook)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("rs_mod", ROOT / "run_stream.py")
    rs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rs)
    from ucf import config
    cfg = config.load(style="justice_served")
    tmp = Path(tempfile.mkdtemp())
    try:
        (tmp / "_work").mkdir()
        (tmp / "_work" / "00_hook.mp4").write_bytes(b"old")            # piece from an older version (no stamp)
        v, cs = {"n": 1, "hook": {"in": "0:01:00"}}, [{"id": 1}]
        rs.fresh_render_cache(tmp, cfg, v, cs)
        assert not (tmp / "_work" / "00_hook.mp4").exists(), "unstamped old pieces must be dropped"
        (tmp / "_work" / "00_hook.mp4").write_bytes(b"new")
        rs.fresh_render_cache(tmp, cfg, v, cs)
        assert (tmp / "_work" / "00_hook.mp4").exists(), "same code + plan: pieces are reused"
        rs.fresh_render_cache(tmp, cfg, dict(v, hook={"in": "0:02:00"}), cs)
        assert not (tmp / "_work" / "00_hook.mp4").exists(), "changed plan: pieces dropped"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "stale render pieces dropped after a code / style / plan change, reused otherwise"


def t36_template_menu():
    """Template menu: a template = fully edited videos (then the mode question); the extra last entry = CLIPS ONLY for a chosen
    channel. A remembered 'clips' choice can no longer turn a Court Beacon run into clips (bug 2026-11-02)."""
    sys.path.insert(0, str(ROOT / "tools"))
    import launcher as LA
    st = LA.styles()
    cb = next(i for i, (sid, _) in enumerate(st, 1) if sid == "court_beacon")
    saved = {f: (ROOT / f).read_text(encoding="utf-8") if (ROOT / f).exists() else None for f in (".style", ".mode", ".output")}
    orig = LA.ask
    try:
        for answers, want in (([str(cb), "3"], ("court_beacon", "all")),                 # template + mode
                              ([str(len(st) + 1), str(cb)], ("court_beacon", "clips")),  # clips only, for Court Beacon
                              ([str(cb), ""], ("court_beacon", "all"))):                 # after clips: a template is a template again
            it = iter(answers)
            LA.ask = lambda prompt, default="", it=it: next(it, "") or default
            got = LA.pick_run()
            assert got == want, (answers, got, want)
    finally:
        LA.ask = orig
        for f, v in saved.items():
            if v is None:
                (ROOT / f).unlink(missing_ok=True)
            else:
                (ROOT / f).write_text(v, encoding="utf-8")
    return "template -> edited videos + mode; last entry -> clips only for a chosen channel; no sticky clips"


def t38_long_docket_autofix():
    """3-hour docket (BTI5Ydgo7-E, 2026-11-03): overlaps + unexplained holes are fixed by the script, not by repair rounds;
    a repair round sends only the latest plan (the growing conversation overflowed the model)."""
    from ucf import mode_all as MA
    from ucf.timeutil import parse_tc, fmt_tc

    def fake_validate(plan, sl, segs, cfg):                        # the two stream-level rules, same messages as validate.py
        E, sp = [], sorted((parse_tc(c["in"]), parse_tc(c["out"]), c["id"]) for c in plan["cases"])
        for (a1, b1, i1), (a2, b2, i2) in zip(sp, sp[1:]):
            if a2 < b1 - 1:
                E.append(f"cases {i1} and {i2} overlap ({fmt_tc(a2)} < {fmt_tc(b1)})")
        allsp = sorted([(a, b) for a, b, _ in sp] + [(parse_tc(g["in"]), parse_tc(g["out"])) for g in plan.get("gaps", [])])
        cur = 0.0
        for a, b in allsp + [(sl, sl)]:
            if a - cur > 180:
                E.append(f"coverage: {fmt_tc(cur)}-{fmt_tc(a)} (x) is neither a case nor a classified GAP (...)")
            cur = max(cur, b)
        return E, []
    plan = {"cases": [{"id": 1, "name": "A", "status": "used", "in": "0:00:00", "out": "0:40:00"},
                      {"id": 2, "name": "B", "status": "used", "in": "0:30:00", "out": "0:45:00"},      # overlaps A
                      {"id": 3, "name": "B again", "status": "used", "in": "0:30:30", "out": "0:35:00"},  # duplicate call-out
                      {"id": 4, "name": "C", "status": "used", "in": "0:55:00", "out": "1:00:00"}],   # 10-min hole before
            "gaps": []}
    orig = MA.VAL.validate
    MA.VAL.validate = fake_validate
    try:
        errs = fake_validate(plan, 3600, [], {})[0]
        fixed, e2 = MA._autofix(plan, errs, 3600, [], {}, lambda *a: None)
    finally:
        MA.VAL.validate = orig
    assert errs and not e2, (errs, e2)
    by = {c["id"]: c for c in fixed["cases"]}
    assert by[1]["out"] == "0:30:00" and 3 not in by and fixed["gaps"][0]["kind"] == "NON-CASE", fixed
    assert plan["cases"][0]["out"] == "0:40:00", "the original plan is not changed"
    import inspect
    src = inspect.getsource(MA._pass_a_once)
    assert "msgs_a = [msgs_a[0]" in src and "msgs_a +=" not in src, "repair rounds must send only the latest plan"
    return "overlap trimmed, duplicate dropped, hole classified - 0 errors left for Hive; repairs send only the latest plan"


def t39_network_and_failed_video():
    """2026-11-05: an ai33 timeout killed a whole Trial Tales run. Now a read is retried after a network error, and a video
    that still fails is reported while the next one is made (run_stream keeps the stream for a --only rerun)."""
    import importlib.util
    import os
    import urllib.error
    os.environ.setdefault("AI33_API_KEY", "test")
    spec = importlib.util.spec_from_file_location("ai33_t", ROOT / "tools" / "ai33_tts.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    calls = []

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"status": "done"}'

    def fake_open(req, timeout=0):
        calls.append(1)
        if len(calls) < 3:
            raise urllib.error.URLError(TimeoutError("WinError 10060"))
        return R()
    m.urllib.request.urlopen, real = fake_open, m.urllib.request.urlopen
    m.time.sleep, real_sleep = (lambda s: None), m.time.sleep
    try:
        got = m.req("/v1/task/x")
    finally:
        m.urllib.request.urlopen, m.time.sleep = real, real_sleep
    assert got == {"status": "done"} and len(calls) == 3, (got, calls)
    src = (ROOT / "run_stream.py").read_text(encoding="utf-8")
    assert "failed_videos.append" in src and "going on with the next video" in src and "kept for the rerun" in src
    return "ai33 read retried after 2 timeouts; a failing video is reported and the run goes on"


def t40_judge_neutral():
    """Owner rule 2026-11-13: voice-over and on-screen text say "the judge", never a judge's name; titles keep the name."""
    from ucf.judge_neutral import judge_names, neutralize
    names = judge_names("Judge Boyd", "THURS., OCT 15, 2026/JUDGE STEPHANIE BOYD/187TH DISTRICT COURT/AFTERNOON DOCKET")
    plan = {"judge_name": "Judge Boyd",
            "videos": [{"hook": {"headline": "JUDGE BOYD SAYS NO", "spoken": ""}, "vo1": {"text": ""},
                        "vo_final": {"text": "Judge Boyd read his record. Boyd's ruling? Subscribe for more."},
                        "bridges": [{"text": "Then Judge Stephanie Boyd turned to the next file."}],
                        "quiz": {"question": "What did Judge Boyd decide?", "options": {"A": "Boyd denied it"}, "answer": "A"},
                        "titles": [{"text": "He Lied — Judge Boyd REFUSES"}], "title": "He Lied — Judge Boyd REFUSES"}],
            "cases": [{"question": "Will Judge Boyd believe him?", "overlays": [{"text": "Judge Boyd asked about 2019", "evidence": "Judge Boyd"}],
                       "phases": [{"evidence": "judge boyd calls the case"}]}]}
    n = neutralize(plan, names)
    v, c = plan["videos"][0], plan["cases"][0]
    assert v["hook"]["headline"] == "THE JUDGE SAYS NO", v["hook"]
    assert v["vo_final"]["text"] == "The judge read his record. The judge's ruling? Subscribe for more.", v["vo_final"]
    assert v["bridges"][0]["text"] == "Then the judge turned to the next file."
    assert "Boyd" not in v["quiz"]["question"] + v["quiz"]["options"]["A"] and "Boyd" not in c["question"]
    assert c["overlays"][0]["text"] == "The judge asked about 2019"
    assert "Boyd" in v["title"] and "Boyd" in v["titles"][0]["text"], "titles keep the judge's name"
    assert c["overlays"][0]["evidence"] == "Judge Boyd" and "boyd" in c["phases"][0]["evidence"], "transcript evidence stays verbatim"
    for st in ("court_beacon", "justice_served", "overruled", "trial_tales"):
        txt = (ROOT / "styles" / st / "style.json").read_text(encoding="utf-8") + (ROOT / "styles" / st / "prompts" / "master_v9.md").read_text(encoding="utf-8")
        assert "Judge Stephanie Boyd ·" not in txt and "NEVER NAME THE JUDGE" in txt, st
    return f"{n} texts neutral ('the judge'), titles + transcript evidence unchanged, prompts + court lines without the name"


def t41_min_720p():
    """Owner rule 2026-11-15: never below 720p. The format filter asks for 720p+, a 360p-only download is refused, and the
    stream info keeps trying clients until one lists 720p."""
    from ucf import download as D
    cfg = {"max_height": 1080, "min_height": 720}
    fmt = D.video_format(cfg)
    assert fmt.count("[height>=720]") == 4, fmt
    tmp = Path(tempfile.mkdtemp())
    real = subprocess.run
    try:
        real(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=3", "-c:v", "libx264",
              str(tmp / "s360.mp4")], check=True)
        work = tmp / "w"
        work.mkdir()

        def fake(cmd, *a, **k):                   # every strategy only gets 360p
            if cmd[0] != "ffprobe" and "--help" not in cmd and ("yt-dlp" in " ".join(map(str, cmd[:3])) or "yt_dlp" in " ".join(map(str, cmd[:3]))):
                shutil.copy(tmp / "s360.mp4", work / "source.mp4")
                with (work / "source.mp4").open("ab") as f:
                    f.write(b"\0" * 11_000_000)
                return subprocess.CompletedProcess(cmd, 0, stdout="--remote-components", stderr="")
            return real(cmd, *a, **k)
        D._HELP.clear()
        subprocess.run = fake
        real_online, D.online = D.online, (lambda *a, **k: True)
        try:
            D.fetch_video("https://youtu.be/x", "x", work, cfg, {"best_height": 720, "best_kbps": 1600})
            raise AssertionError("a 360p-only download must be refused")
        except RuntimeError as e:
            assert "720p" in str(e) and not (work / "source.mp4").exists(), (str(e), list(work.iterdir()))
        finally:
            subprocess.run, D.online = real, real_online
        # info(): the first client lists only 360p, the second 720p -> 720p is what counts
        lists = [{"id": "x", "formats": [{"vcodec": "avc1", "height": 360, "tbr": 300}]},
                 {"id": "x", "formats": [{"vcodec": "vp9", "height": 720, "tbr": 1600}, {"vcodec": "avc1", "height": 360, "tbr": 300}]}]
        n = [0]

        def fake_j(cmd, *a, **k):
            if "-J" in cmd:
                d = lists[min(n[0], 1)]
                n[0] += 1
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(d), stderr="")
            if "--help" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            return real(cmd, *a, **k)
        subprocess.run = fake_j
        try:
            m = D.info("https://youtu.be/x", cfg)
        finally:
            subprocess.run = real
        assert m["best_height"] == 720 and n[0] == 2, (m, n)
    finally:
        subprocess.run = real
        shutil.rmtree(tmp, ignore_errors=True)
    return "format asks 720p+, a 360p-only download is refused, info tries the next client until 720p is listed"


def t42_studio():
    """H Labs Studio: a queued job is run, its @@stage / @@videos / progress / ALL DONE / VIDEO FAILED lines become live
    state (partial -> retry only the failed video), and the web API serves state, styles, library and refuses paths
    outside output/."""
    import importlib.util
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    spec = importlib.util.spec_from_file_location("hl_studio", ROOT / "tools" / "studio" / "server.py")
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    tmp = Path(tempfile.mkdtemp())
    S.STATE, S.QFILE, S.OUT = tmp / "state", tmp / "state" / "q.json", tmp / "output"
    script = tmp / "fake_run.py"
    script.write_text("\n".join([
        "print('stream: Judge Court Day  (2:10:00, id abc)')", "print('@@stage download')",
        "print('[download]  42.0% of 1.2GiB at 5MiB/s ETA 03:10')", "print('@@stage brain (plan)')",
        "print('@@videos 3')", "print('@@stage video 2 render')",
        "print('  video 2:  57%  1:00 of 2:00  speed 2.0x  ~1m left')",
        "print('  VIDEO 3 FAILED: ai33 timeout - going on with the next')", "print('ALL DONE -> " + str(tmp / "output" / "run1").replace("\\", "/") + "')"]),
        encoding="utf-8")
    seen = []
    st = S.Studio(command=lambda j: (seen.append(list(j.get("only") or [])), [sys.executable, str(script)])[1], autostart=False)
    try:
        jid = st.add(["https://youtu.be/abc"], "trial_tales", "all", {"voice": True})[0]
        j = st._job(jid)
        assert st._command(j)[-1] == "--queued" or "--confirm-tts" in st._command(j), st._command(j)
        st._run(j)
        assert j["status"] == "partial" and j["failed_videos"] == [3], (j["status"], j["failed_videos"], j["log"])
        assert j["title"] == "Judge Court Day" and j["stream_len"] == 7800 and j["videos_total"] == 3 and j["video_now"] == 2, j
        assert j["out_dir"].endswith("run1") and "ai33 timeout" in j["error"], j
        st.retry(jid)
        assert j["status"] == "queued" and j["only"] == [3] and "--only" in st._command(j), j
        st._run(j)
        assert seen[-1] == [3], seen
        # web API
        run = S.OUT / "run1" / "01_video"
        run.mkdir(parents=True)
        (run / "video_plan.json").write_text(json.dumps({"video": {"titles": [{"text": "Title A", "primary": True}]}}), encoding="utf-8")
        (run / "video.mp4").write_bytes(b"\0" * 100)
        (run / "metadata.txt").write_text("desc", encoding="utf-8")
        (run.parent / "ranking.md").write_text("style: trial_tales — mode: all\n", encoding="utf-8")
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(st))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            get = lambda u: json.loads(urllib.request.urlopen(base + u, timeout=10).read())
            assert get("/api/ping")["app"] == "hlabs-studio"
            snap = get("/api/state")
            assert snap["jobs"][0]["id"] == jid and "stats" in snap, snap.keys()
            assert any(s["id"] == "trial_tales" for s in get("/api/styles"))
            lib = get("/api/library")
            assert lib and lib[0]["videos"][0]["title"] == "Title A", lib
            assert get("/api/text?rel=run1/01_video/metadata.txt")["text"] == "desc"
            try:
                urllib.request.urlopen(base + "/files/..%2F..%2Fstate%2Fq.json", timeout=10)
                raise AssertionError("a path outside output/ must be refused")
            except urllib.error.HTTPError as e:
                assert e.code in (403, 404), e.code
            html = urllib.request.urlopen(base + "/", timeout=10).read().decode()
            assert "app.js" in html
            req = urllib.request.Request(base + "/api/jobs", data=json.dumps({"urls": ["https://youtu.be/x2"], "style": "overruled",
                                         "mode": "clips", "options": {}}).encode(), headers={"Content-Type": "application/json"})
            assert len(json.loads(urllib.request.urlopen(req, timeout=10).read())["added"]) == 1
            assert "--confirm-tts" not in st._command(st.jobs[-1])   # clips make no AI voice
            for hdrs in ({"Content-Type": "text/plain"}, {"Content-Type": "application/json", "Origin": "https://evil.example"}):
                bad = urllib.request.Request(base + "/api/stop", data=b"{}", headers=hdrs)
                try:
                    urllib.request.urlopen(bad, timeout=10)
                    raise AssertionError(f"a request from another site must be refused: {hdrs}")
                except urllib.error.HTTPError as e:
                    assert e.code == 403, e.code
            evil = urllib.request.Request(base + "/api/state", headers={"Host": "evil.example"})
            try:
                urllib.request.urlopen(evil, timeout=10)
                raise AssertionError("a foreign Host (DNS rebinding) must be refused")
            except urllib.error.HTTPError as e:
                assert e.code == 403, e.code
            loc = st.add([r"D:\Streams\case one"], "overruled", "all", {"min_case": "5"})[0]
            cmd = st._command(st._job(loc))
            assert cmd[2:4] == ["--local", r"D:\Streams\case one"] and cmd[cmd.index("--min-case") + 1] == "5", cmd
            # one stream queued in two styles: the first run keeps the download for the second (no second download)
            a1, a2 = st.add(["https://youtu.be/same1"], "case_file_doc", "all", {}) + st.add(["https://youtu.be/same1"], "verdict_first", "all", {})
            assert "--keep-source" in st._command(st._job(a1)), "the same stream waits again: keep its download"
            st._job(a1)["status"] = "done"
            assert "--keep-source" not in st._command(st._job(a2)), "the last job of that stream cleans up as usual"
        finally:
            httpd.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "queue runs a job, reads stage/progress/failed-video lines, retries only the failed video; API + path guard OK"


def t43_whisper_crash_fallback():
    """2026-11-15 (new PC): whisper crashed with 0xC0000005 (old Microsoft C++ runtime under onnxruntime). whisper_safe tries
    again without the onnxruntime voice filter; when every try crashes the error names the runtime and Setup.bat."""
    from ucf import transcript as T
    real = subprocess.run
    calls = []

    def fake(ok_when_no_vad):
        def run(cmd, *a, **k):
            if cmd[1] != "-c":
                return real(cmd, *a, **k)
            calls.append((cmd[7], cmd[9]))
            if ok_when_no_vad and cmd[9] == "0":
                Path(cmd[8]).write_text(json.dumps([{"start": 0, "end": 1, "text": "hi"}]), encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, stderr="")
            return subprocess.CompletedProcess(cmd, 3221225477, stderr="")
        return run
    log = []
    subprocess.run = fake(True)
    try:
        segs = T.whisper_safe("x.mp4", ui=log.append)
    finally:
        subprocess.run = real
    assert segs[0]["text"] == "hi" and calls == [("int8", "1"), ("int8", "0")], calls
    assert any("0xC0000005" in x for x in log), log
    calls.clear()
    subprocess.run = fake(False)
    try:
        T.whisper_safe("x.mp4", ui=log.append)
        raise AssertionError("must raise when every try crashes")
    except RuntimeError as e:
        assert "C++ runtime" in str(e) and "Setup.bat" in str(e) and len(calls) == 3, (str(e), calls)
    finally:
        subprocess.run = real
    return "crash with the voice filter -> retried without it; 3 crashes -> error names the C++ runtime + Setup.bat"


def t44_local_mincase_asis():
    """Owner request 2026-11-15: (1) shortest case 5 or 8 min, (2) your own video / folder (+ transcript) skips the download,
    (3) as-is re-edit: the whole video = ONE case, nothing skipped, even with 3 hearings and one under 2 minutes inside."""
    import copy
    from ucf import local_src, mode_all, config as CFG, validate as VAL
    from ucf.timeutil import fmt_tc
    tmp = Path(tempfile.mkdtemp())
    sid = None
    try:
        # (2) folder -> biggest video + its transcript; a file -> same-name transcript; ids
        d = tmp / "My Stream"
        d.mkdir()
        (d / "small.mp4").write_bytes(b"\0" * 10)
        (d / "Court day [abcDEF12345].mp4").write_bytes(b"\0" * 1000)
        (d / "Court day [abcDEF12345].en.vtt").write_text("WEBVTT\n", encoding="utf-8")
        (d / "meta.json").write_text("{}", encoding="utf-8")
        v, t = local_src.resolve(str(d))
        assert v.name.startswith("Court day") and t and t.suffix == ".vtt", (v, t)
        assert local_src.stream_id(v) == "abcDEF12345" and local_src.stream_id(d / "small.mp4") == "local_small", "ids"
        assert local_src.resolve(str(d / "small.mp4"))[1] is None
        for bad in (tmp / "nope", tmp):
            try:
                local_src.resolve(str(bad))
                raise AssertionError(f"{bad} must be refused")
            except ValueError:
                pass
        # run_stream: --local folder + --min-case 5, and mode asis (stops after the transcript)
        src = tmp / "src"
        src.mkdir()
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x180:d=20", "-f", "lavfi",
                        "-i", "sine=d=20", "-shortest", str(src / "Hearing one.mp4")], check=True)
        (src / "Hearing one.json").write_text(json.dumps([{"start": 0, "end": 5, "text": "calling CR1234 state versus test"},
                                                          {"start": 5, "end": 20, "text": "hello court"}]), encoding="utf-8")
        sid = local_src.stream_id(src / "Hearing one.mp4")
        for args, want in ((["--mode", "all", "--min-case", "5"], "one video per case >= 5 min"),
                           (["--mode", "asis"], "as-is")):
            r = subprocess.run([sys.executable, str(ROOT / "run_stream.py"), "--local", str(src)] + args + ["--stage", "transcript"],
                               capture_output=True, text=True, cwd=ROOT, timeout=120)
            out = r.stdout + r.stderr
            assert r.returncode == 0 and want in out and "local video:" in out and "downloading" not in out, out[-1500:]
            assert "transcript: 2 segments" in out, out[-800:]
        assert (src / "Hearing one.mp4").exists(), "your own file is never touched"

        # (1) the 5 min rule: a 6-minute case is used with 5, skipped with 8
        segs, lines, caseA, caseB, caseC, passA, video_obj = _t12_fixtures()
        p6 = copy.deepcopy(passA)
        p6["cases"][0]["out"] = "0:16:00"
        for mins, status in ((5, "used"), (8, "skipped")):
            pl = copy.deepcopy(p6)
            mode_all.finalize_cases(pl, {"min_case_minutes": mins})
            assert pl["cases"][0]["status"] == status, (mins, pl["cases"][0]["status"])

        # (3) as-is: Pass A listed 3 cases (one only 1 minute) -> ONE case 0:00:00-0:55:00, one video
        merged = mode_all.asis_merge(copy.deepcopy(passA), 3300)
        c = merged["cases"][0]
        assert len(merged["cases"]) == 1 and c["in"] == "0:00:00" and c["out"] == "0:55:00" and c["status"] == "used"
        assert c["also_in_video"] == ["Mary Plead", "Reset Only"] and not merged["gaps"], c
        cfg = CFG.load(style="trial_tales")
        cfg.update({"brain": "mock", "mode": "all", "title_system": "v10", "_mode_source": "cli", "max_repair_rounds": 0,
                    "_source_file": "mock.mp4", "_asis": True, "min_case_minutes": 0.0})
        (tmp / "a.json").write_text(json.dumps(passA), encoding="utf-8")
        whole = dict(caseA, **{"in": "0:00:00", "out": "0:55:00"})
        vid = video_obj(whole, 1, "a", "13")
        quotes = ["thirteen occasions", "from 2019", "six warrants from 2011", "guilty on both files"]
        kinds = ["fact", "coming_up", "so_far"]
        vid["overlays"] = [{"tc": fmt_tc(60 + i * 260), "kind": kinds[i % 3], "text": f"Overlay line number {i + 1} for this hearing",
                            "dur": 7, "ref_tc": fmt_tc(120 + i * 260) if kinds[i % 3] == "coming_up" else None,
                            "evidence": quotes[i % 4]} for i in range(12)]     # a 55 min video needs ~12 overlays (O-03)
        vid["hook"] = dict(vid["hook"], **{"in": "0:38:00", "out": "0:38:12"})     # from the back 60% of the video
        vid["chapters"] = vid["chapters"] + [{"tc": "0:30:00", "label": "Six warrants read out"}]
        (tmp / "b.json").write_text(json.dumps({"video": vid}), encoding="utf-8")
        cfg["mock_passA_replies"], cfg["mock_passB_replies"] = [str(tmp / "a.json")], [str(tmp / "b.json")]
        work = tmp / "w"
        work.mkdir()
        plan, errs = mode_all.build_plan(segs, lines, "SCAN", 3300, cfg, lambda *m: None, work)
        assert not errs, errs[:4]
        assert len(plan["cases"]) == 1 and len(plan["videos"]) == 1 and plan["videos"][0]["case_ids"] == [1], plan["videos"]
        assert plan["cases"][0]["in"] == "0:00:00" and plan["cases"][0]["out"] == "0:55:00"
        assert not VAL.validate(plan, 3300, segs, cfg)[0], VAL.validate(plan, 3300, segs, cfg)[0][:3]
        from ucf import brain as B
        assert "AS-IS RE-EDIT" in B.build_prompt({"source_file": "x", "stream_length": "0:55:00", "channel_name": "c"}, "", lines, [], dict(cfg, _cases_only=True))
        assert "AS-IS RE-EDIT" not in B.build_prompt({"source_file": "x", "stream_length": "0:55:00", "channel_name": "c"}, "", lines, [], dict(cfg, _cases_only=True, _asis=False))
    finally:
        if sid:
            shutil.rmtree(ROOT / "work" / sid, ignore_errors=True)
            srcmap = ROOT / "state" / "sources.json"
            try:
                m = json.loads(srcmap.read_text(encoding="utf-8"))
                if m.pop(f"{sid}.mp4", None) is not None:
                    srcmap.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)
    return "folder -> video + transcript, no download; 5 min keeps a 6 min case (8 skips it); as-is = 1 case, whole video, 1 video"


def t45_render_speed():
    """Speed work 2026-11-15, Phase 1 + 2: watermark drawn inside every segment encode (one pass less), still images decoded
    once, layout switches cut per run, one decoder per clip span group, loudness measured in the join, render pieces on an
    optional SSD folder, voice lines never made twice at once."""
    import importlib.util
    import threading
    import numpy as np
    from PIL import Image
    from ucf import render as R, watermark as WM, clips as CL, finish as FIN, tts as T, config
    from ucf.render_tt import TTRenderer
    tmp = Path(tempfile.mkdtemp())
    try:
        # 1) finishing hook: every segment-encode shape gets the watermark; probes / copies / finished files never do
        R.set_finish({"png": str(tmp / "wm.png"), "opacity": 0.25, "every": 9.0, "fade": 0.8, "margin": 48, "seed": 1})
        shapes = [["ffmpeg", "-i", "a.mp4", "-filter_complex", "[0:v]null[v]", "-map", "[v]", "-c:v", "libx264", "o/_work/a.mp4"],
                  ["ffmpeg", "-i", "p.png", "-vf", "null", "-map", "0:v", "-c:v", "libx264", "o/_work/b.mp4"],
                  ["ffmpeg", "-i", "i.mp4", "-vf", "null", "-c:v", "libx264", "o/_work/c.mp4"]]
        for c in shapes:
            out = R._with_finish(c)
            assert "[_wmv]" in out and str(tmp / "wm.png") in out, out
        for c in (["ffmpeg", "-i", "a.mp4", "-c:v", "copy", "o/_work/x.mp4"], ["ffmpeg", "-i", "a.mp4", "-vf", "null", "-c:v", "libx264", "o/video.mp4"],
                  ["ffmpeg", "-i", "a.mp4", "-frames:v", "1", "o/_work/f.jpg"]):
            assert R._with_finish(c) == c, c
        assert R._FINISH["applied"] == 3 and R._FINISH["missed"] == 0, R._FINISH
        weird = ["ffmpeg", "-i", "a.mp4", "-filter_complex", "[0:v]null[v]", "-map", "0:a", "-map", "[v]", "-c:v", "libx264", "o/_work/w.mp4"]
        assert R._with_finish(weird) == weird and R._FINISH["missed"] == 1, "an unknown shape is counted (-> old full pass)"
        R.set_finish(None)

        # a real segment: the watermark is visible inside it, and nothing outside _work is touched
        cfg = config.load(style="trial_tales")
        cfg.update({"encoder": "libx264", "use_hyperframes": False, "watermark_opacity": 1.0, "channel_name": "WATERMARK"})
        R._X264["preset"] = "ultrafast"
        src = tmp / "src.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=1280x720:r=30:d=6", "-f", "lavfi",
                        "-i", "sine=d=6", "-shortest", "-c:v", "libx264", "-g", "30", str(src)], check=True)
        rn = TTRenderer(cfg, {"s.mp4": {"path": str(src)}}, ROOT)
        rn.enc = "libx264"
        (tmp / "_work").mkdir()
        for name, wmf in (("plain", None), ("wm", WM.segment_finish(dict(cfg, watermark=True), "t45", tmp))):
            R.set_finish(wmf)
            try:
                rn.tt_cut("s.mp4", 0.0, 6.0, tmp / "_work" / f"{name}.mp4", rn.bg_logo)
            finally:
                R.set_finish(None)
        def frame(n):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "4.5", "-i", str(tmp / "_work" / f"{n}.mp4"), "-frames:v", "1",
                            str(tmp / f"{n}.png")], check=True)
            return np.asarray(Image.open(tmp / f"{n}.png").convert("L")).astype(int)
        diff = abs(frame("wm") - frame("plain"))
        assert (diff > 60).sum() > 300, f"watermark not visible in the segment ({(diff > 60).sum()} px changed)"

        # Trial Tales cards are drawn inside the segment: on during their time, off before/after; a card cut by the segment
        # end (fout False) is still fully on at that end
        card = rn._overlay_card_png("fact", "Visible test card", tmp / "card.png")
        rn.tt_cut("s.mp4", 0.0, 6.0, tmp / "_work" / "cards.mp4", rn.bg_logo,
                  cards=[(card, 1.0, 2.6, True, True), (card, 4.0, 6.0, True, False)])
        from ucf.render_tt import OVERLAY_Y
        def card_lum(t):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", str(tmp / "_work" / "cards.mp4"), "-frames:v", "1",
                            str(tmp / "c.png")], check=True)
            return float(np.asarray(Image.open(tmp / "c.png").convert("L"))[OVERLAY_Y + 20:OVERLAY_Y + 60, 120:700].mean())
        lum = [card_lum(t) for t in (0.5, 1.8, 3.3, 5.9)]
        assert lum[0] < 60 and lum[1] > 150 and lum[2] < 60 and lum[3] > 150, f"cards inside the segment: {lum}"

        # 2) still image decoded once + layout runs cut with trim/concat (fps before the split)
        ch = rn.strip_chain("1:v", "f", [(0, 20, "2up"), (20, 30.5, "solo")])
        assert ch.startswith("[1:v]fps=30,split=2") and "trim=start_frame=0:end_frame=600" in ch and "trim=start_frame=600," in ch and "concat=n=2" in ch, ch
        assert R.still(0, 5, "bg").startswith("[0:v]format=yuv420p,loop=loop=-1:size=1"), R.still(0, 5, "bg")

        # 3) clips: spans that follow each other share one decoder; the hook (later in the case) and a long recess do not
        rows = [("hook", 40, 52, 0), ("case", 10, 30, 12), ("case", 35, 50, 32), ("case", 52, 70, 47), ("case", 200, 210, 65)]
        assert [len(g) for g in CL.span_groups(rows)] == [1, 3, 1], CL.span_groups(rows)

        # 4) join measures loudness; QC uses it without reading the file again
        lst = tmp / "l.txt"
        lst.write_text(f"file '{(tmp / '_work' / 'plain.mp4').resolve()}'\n", encoding="utf-8")
        fin = R.join_segments(lst, tmp / "video.mp4", cfg)
        assert str(fin.resolve()) in R._LOUD, "loudness not measured in the join"
        real_run = subprocess.run
        dur_ = R.probe_dur(fin)

        def no_second_read(cmd, *a, **k):
            if any("ebur128" in str(x) for x in cmd):
                raise AssertionError("QC decoded the whole file again for its loudness")
            return real_run(cmd, *a, **k)
        subprocess.run = no_second_read
        try:
            q = rn.qc(fin, dur_)
        finally:
            subprocess.run = real_run
        assert q["loudness_lufs"] is not None, q

        # 5) render_temp_dir: _work is a link to the fast folder; dropping the cache and the cleanup empty that folder
        spec = importlib.util.spec_from_file_location("rs45", ROOT / "run_stream.py")
        rs = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rs)
        rs.ui = lambda *m: None
        vid = tmp / "out" / "run1" / "01_x"
        vid.mkdir(parents=True)
        fast = tmp / "fast"
        cfg2 = dict(cfg, render_temp_dir=str(fast))
        # the SSD folder is only used with >= 15 GB free there: pretend it has, so this test asks about the logic and not
        # about the free space of whatever machine it runs on (2026-11-16: it failed on a build box with 14 GB left)
        real_usage = shutil.disk_usage
        shutil.disk_usage = lambda p: real_usage("/") if str(p).startswith(str(tmp)) is False else type("U", (), {"free": 60e9})()
        try:
            rs.fresh_render_cache(vid, cfg2, {"n": 1}, [])
            target = fast / "run1__01_x"
            assert FIN.linked(vid / "_work") is not None and target.is_dir(), list(fast.iterdir()) if fast.exists() else "no fast dir"
            (vid / "_work" / "piece.mp4").write_bytes(b"\0" * 5000)
            assert (target / "piece.mp4").exists()
            rs.fresh_render_cache(vid, cfg2, {"n": 2}, [])          # plan changed -> pieces dropped (on the fast disk too)
            assert not (target / "piece.mp4").exists() and FIN.linked(vid / "_work") is not None
            low = tmp / "low"                                        # too little space there -> pieces stay next to the video
            vid2 = tmp / "out" / "run1" / "02_y"
            vid2.mkdir(parents=True)
            shutil.disk_usage = lambda p: type("U", (), {"free": 3e9})()
            rs.fresh_render_cache(vid2, dict(cfg, render_temp_dir=str(low)), {"n": 1}, [])
            assert FIN.linked(vid2 / "_work") is None and (vid2 / "_work").is_dir()
        finally:
            shutil.disk_usage = real_usage
        (vid / "_work" / "piece.mp4").write_bytes(b"\0" * 5000)
        (vid / "video.mp4").write_bytes(b"\0" * 5000)
        FIN.cleanup({"cleanup_after_run": "always"}, tmp / "w0", tmp / "out" / "run1", None, ui=lambda *m: None)
        assert not (vid / "_work").exists() and not (target / "piece.mp4").exists() and (vid / "video.mp4").exists()

        # 6) one voice line is made once, even when the pre-fetch and the renderer ask at the same time
        calls = []
        orig = T.PROVIDERS["dummy"]

        def slow(text, wav, c, tmpd):
            calls.append(text)
            time.sleep(0.3)
            return orig(text, wav, c, tmpd)
        T.PROVIDERS["dummy"] = slow
        try:
            tc = dict(cfg, tts_order=["dummy"])
            got = []
            ths = [threading.Thread(target=lambda: got.append(T.synth("Fair or too harsh?", tmp / "tts", tc))) for _ in range(3)]
            [t.start() for t in ths]
            [t.join() for t in ths]
        finally:
            T.PROVIDERS["dummy"] = orig
        assert len(calls) == 1 and len(set(map(str, got))) == 1, (calls, got)
    finally:
        R.set_finish(None)
        shutil.rmtree(tmp, ignore_errors=True)
    return "watermark inside segments (3 shapes, unknown shape -> full pass), stills once, per-run layouts, clip decoders, " \
           "join loudness for QC, SSD temp folder + cleanup, one TTS call per line"


def t25_nvenc_levels():
    """An old GPU/driver that rejects the best NVENC options gets the next simpler set; one that rejects all falls back to x264."""
    from ucf import render
    real = subprocess.run

    def make(first_ok_level):
        def fake(cmd, *a, **k):
            cmd = [str(c) for c in cmd]
            if "-encoders" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=" V....D h264_nvenc NVIDIA NVENC H.264 encoder", stderr="")
            lvl = next((i for i, L in enumerate(render.NVENC_LEVELS) if all(x in cmd for x in L)), None)
            return subprocess.CompletedProcess(cmd, 0 if (first_ok_level is not None and lvl is not None and lvl >= first_ok_level) else 1, stdout="", stderr="")
        return fake
    try:
        subprocess.run = make(2)
        assert render.pick_encoder({}) == "h264_nvenc" and render._NV["level"] == 2, render._NV
        assert "-cq" in render.venc("h264_nvenc") and "20" in render.venc("h264_nvenc")
        subprocess.run = make(0)
        assert render.pick_encoder({}) == "h264_nvenc" and render._NV["level"] == 0
        subprocess.run = make(None)
        assert render.pick_encoder({}) == "libx264"
    finally:
        subprocess.run = real
        render._NV["level"] = 0
    return "full options -> simpler options -> x264 fallback all chosen correctly"


def t46_schema_and_errors():
    """Owner priorities #3 + #5 (2026-11-15): a typo in a config key is named with the right spelling, a wrong value type stops
    config.load(), a saved plan with a missing field names the video / case and the field before the render starts, and the
    best-effort extras say WHY they were skipped (the team used to see "output folder empty" and had to send logs)."""
    import contextlib
    import io
    import os
    import run_stream as RS
    from ucf import config, finish as F, load as LOAD, schema as S
    # --- config: unknown key with a suggestion, a nested one too, and a type error
    msgs = S.check_config({"min_hieght": 480, "overlays": {"enabeld": True}, "x264_crf": "16", "cpu_threads": "all",
                           "mode": 60, "_note": "ignored"}, "config.local.json")
    assert any("unknown key 'min_hieght' - did you mean 'min_height'?" in m for m in msgs), msgs
    assert any("'overlays.enabeld' - did you mean 'enabled'?" in m for m in msgs), msgs
    assert [m for m in S.errors(msgs)] == [m for m in msgs if "'x264_crf' must be number" in m and "got text" in m], msgs
    assert not [m for m in msgs if "cpu_threads" in m or "'mode'" in m or "_note" in m], msgs    # allowed on purpose
    assert not S.check_config(json.loads((ROOT / "config.json").read_text(encoding="utf-8")), "config.json")
    for sj in (ROOT / "styles").glob("*/style.json"):
        assert not S.check_style(json.loads(sj.read_text(encoding="utf-8")), sj.name), sj
    tmp = Path(tempfile.mkdtemp())
    try:
        bad = tmp / "config.json"
        bad.write_text('{"x264_crf": "16", "min_hieght": 480}', encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                config.load(str(bad))
                raise AssertionError("config.load accepted a string where a number is expected")
            except RuntimeError as e:
                assert "wrong value type" in str(e), e
        assert "CONFIG ERROR: config.json: 'x264_crf' must be number" in out.getvalue(), out.getvalue()
        assert "CONFIG WARNING: config.json: unknown key 'min_hieght' - did you mean 'min_height'?" in out.getvalue()
        # --- plan shape: the field and the video / case are named; the good fixture passes
        plan = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
        assert S.check_plan(plan) == [], S.check_plan(plan)[:3]
        del plan["videos"][0]["hook"]["in"]
        plan["videos"][0]["case_ids"].append(99)
        del plan["cases"][0]["out"]
        plan["cases"][1]["in"] = "1:02:xx"
        got = S.check_plan(plan)
        n, cid3, cid4 = plan["videos"][0]["n"], plan["cases"][0]["id"], plan["cases"][1]["id"]
        for want in (f"video {n} hook: missing field 'in'", f"video {n}: case_ids names case 99, which is not in 'cases'",
                     f"case {cid3}: missing field 'out'", f"case {cid4}: 'in' is not a timecode (H:MM:SS), got '1:02:xx'"):
            assert any(want in g for g in got), (want, got)
        # run_stream stops on that plan BEFORE the validator / render, naming the file and the field
        pp = tmp / "plan_broken.json"
        pp.write_text(json.dumps(plan), encoding="utf-8")
        R = RS.Run(RS.parse_args(["--plan", str(pp), "--stream-id", "t46"]))
        R.cfg = config.load()
        R.cfg["_mode_label"], R.mode, R.sid = "60", "60", "t46"
        R.work = R.state = tmp
        R.source_file, R.stream_len, R.segs, R.scan_text, R.carried = SNAME, STREAM_LEN, [], "", []
        R.plan_path = pp
        R.video_path = tmp / "none.mp4"
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                RS.stage_plan(R)
            raise AssertionError("stage_plan rendered a plan without hook.in")
        except SystemExit as e:
            assert "wrong shape" in str(e) and f"video {n} hook: missing field 'in'" in str(e) and "plan_broken.json" in str(e), e
            assert "run_log.txt" in str(e), e
        # --- error handling: the one-line cause names the exception, the message and the file:line
        try:
            {"cases": []}["videos"]
        except KeyError as e:
            line = RS.cause(e)
        assert line.startswith("KeyError: 'videos' (run_tests.py:"), line
        # run_log.txt not writable: said ONCE on the console, the run goes on
        log = tmp / "run_log.txt"
        tee = RS._Tee(io.StringIO(), log)
        tee.f.close()
        tee.write("a\n"), tee.write("b\n")
        assert tee.stream.getvalue().count("run_log.txt is not being written") == 1, tee.stream.getvalue()
        # a notification that cannot be shown says so instead of vanishing
        import subprocess as SP
        real = SP.Popen
        SP.Popen = lambda *a, **k: (_ for _ in ()).throw(OSError("no powershell here"))
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                F.notify("t", "m")
        finally:
            SP.Popen = real
        if "notify-send" in out.getvalue() or sys.platform in ("win32", "darwin") or shutil.which("notify-send"):
            assert "notification skipped: no powershell here" in out.getvalue(), out.getvalue()
        # priority could not be lowered: printed, the run goes on at normal priority
        real_nice = getattr(os, "nice", None)
        if real_nice:
            os.nice = lambda n: (_ for _ in ()).throw(OSError("not allowed"))
            out = io.StringIO()
            try:
                with contextlib.redirect_stdout(out):
                    assert LOAD.lower_priority({"process_priority": "below_normal"}) == ""
            finally:
                os.nice = real_nice
            if os.name != "nt":
                assert "process priority not lowered (not allowed)" in out.getvalue(), out.getvalue()
        # the failed-video line of run_stream and the "nothing was made" stop name the log to send
        src = (ROOT / "run_stream.py").read_text(encoding="utf-8")
        assert "no video was made" in src and "run_log.txt; rerun with --only" in src
        assert "thumbnail skipped:" in src and "contact sheet skipped:" in src and "voice prefetch for video" in src
        assert "except Exception:\n            pass" not in src and "except Exception:  # noqa\n" not in src
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "typo -> suggestion, type -> stop, plan field named per video/case, skipped extras say why"

def t50_events_and_whisper_device():
    """Owner priorities #8 + #23: (1) work/<id>/events.jsonl is written line by line and survives a crash, tools/run_report.py
    summarises it; (2) whisper picks the GPU only with an opt-in + enough free GPU memory, and ANY GPU problem falls back to
    the unchanged CPU chain (t43). Nothing here needs a GPU: nvidia-smi and the child processes are faked."""
    import contextlib
    import io
    import os
    from ucf import events as EV, transcript as T
    sys.path.insert(0, str(ROOT / "tools"))
    import run_report
    tmp = Path(tempfile.mkdtemp(prefix="t50_"))
    try:
        # ---- 1. events.jsonl: buffered before the folder is known, one flushed line per event, valid after a hard crash
        EV.reset()
        EV.emit("stage_start", "info")                                  # before open_log: buffered, written first
        f = tmp / "work" / "abc" / "events.jsonl"
        EV.open_log(f)
        EV.emit("video_done", "render", n=1, folder="Video_01", seconds=61, qc_ok=True, watermark="HL", notes=None)
        lines = f.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2 and json.loads(lines[0])["event"] == "stage_start", lines     # on disk NOW, not at the end
        d = json.loads(lines[1])
        assert d["stage"] == "render" and d["n"] == 1 and "notes" not in d and len(d["t"]) == 19, d
        crash = tmp / "crash" / "events.jsonl"
        code = ("import os, sys; sys.path.insert(0, sys.argv[1]); from ucf import events as E; E.open_log(sys.argv[2]); "
                "E.run_start(style='x', mode='all'); E.emit('stage_start', 'render'); E.failure('render', 'KeyError: x (a.py:1)'); "
                "os._exit(3)")                                          # no atexit, no flush on exit: like a native crash
        r = subprocess.run([sys.executable, "-c", code, str(ROOT), str(crash)], capture_output=True, text=True)
        assert r.returncode == 3, r.stderr
        got = [json.loads(x) for x in crash.read_text(encoding="utf-8").splitlines()]
        assert [g["event"] for g in got] == ["run_start", "stage_start", "failure"], got
        assert got[0]["style"] == "x" and "version" in got[0] and "machine" in got[0] and isinstance(got[0]["argv"], list), got[0]
        with crash.open("a", encoding="utf-8") as fh:
            fh.write('{"t": "2026-11-16T10:11:12", "stage": "ren')       # half a line, as a power cut would leave
        EV.reset()

        # ---- 2. run_report on a fixture (two runs in one file, the second one never ended + a torn last line)
        fx = tmp / "work" / "fix" / "events.jsonl"
        fx.parent.mkdir(parents=True)
        ev = [
            ("run_start", "start", dict(version="2026.11.16", commit="abc1234", argv=["u"], style="trial_tales", mode="all", machine="PC-1")),
            ("work_folder", "info", dict(stream_id="STREAM1")),
            ("download", "download", dict(height=1080, mbps=4.2, source="downloaded")),
            ("stage_end", "download", dict(seconds=120)),
            ("transcript", "transcript", dict(source="whisper", segments=900, device="cuda", x_realtime=3.2)),
            ("stage_end", "transcript", dict(seconds=300)),
            ("plan", "plan", dict(cases=5, videos=2, brain="b", tokens_in=1000, tokens_out=200, cost_usd=0.5)),
            ("video_done", "render", dict(n=1, folder="01_A", seconds=600, qc_ok=True, watermark="HL")),
            ("failure", "video 2 render", dict(cause="RuntimeError: ai33 timeout (tts.py:9)")),
            ("video_failed", "render", dict(n=2, folder="02_B", cause="RuntimeError: ai33 timeout (tts.py:9)")),
            ("stage_end", "video 1 render", dict(seconds=600)),
            ("run_end", "end", dict(seconds=1100, status="1 video(s) FAILED", videos=1, failed=1)),
            ("run_start", "start", dict(version="2026.11.16", style="trial_tales", mode="all", machine="PC-1")),
            ("stage_end", "download", dict(seconds=30)),
        ]
        fx.write_text("\n".join(json.dumps({"t": "2026-11-16T10:11:12", "stage": s, "event": e, **k}) for e, s, k in ev)
                      + '\n{"t": "2026-11-16T10:1', encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert run_report.main([str(fx)]) == 0
        txt = out.getvalue()
        for need in ("STREAM1", "1 video(s) FAILED", "1080p", "cuda 3.2x realtime", "ai33 timeout", "NO run_end", "TOTAL", "unreadable"):
            assert need in txt, (need, txt)
        assert txt.count("ai33 timeout") == 1, txt                       # failure + video_failed with one cause: printed once
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            run_report.main([str(tmp / "work")])                          # a folder of runs works too
        assert "STREAM1" in out.getvalue()

        # ---- 3. device choice with a faked nvidia-smi (no GPU needed)
        real_run, real_opt = subprocess.run, T.gpu_opted_in

        def smi(stdout="", rc=0, raises=None):
            def run(cmd, *a, **k):
                if cmd[0] != "nvidia-smi":
                    return real_run(cmd, *a, **k)
                if raises:
                    raise raises
                return subprocess.CompletedProcess(cmd, rc, stdout=stdout, stderr="")
            return run
        try:
            T.gpu_opted_in = lambda: True
            subprocess.run = smi(raises=FileNotFoundError("nvidia-smi"))
            assert T.gpu_free_mb() is None and T.choose_device()[0] == "cpu", T.choose_device()
            subprocess.run = smi(rc=9)
            assert T.choose_device()[0] == "cpu"                          # driver error
            subprocess.run = smi("512\n")
            dev, why = T.choose_device()
            assert dev == "cpu" and "512" in why, (dev, why)              # too little free memory
            subprocess.run = smi("512\n10240\n")                          # two GPUs: the roomier one counts
            assert T.gpu_free_mb() == 10240 and T.choose_device()[0] == "cuda"
            T.gpu_opted_in = lambda: False
            assert T.choose_device()[0] == "cpu"                          # plenty of memory, but nobody opted in
        finally:
            subprocess.run, T.gpu_opted_in = real_run, real_opt
        os.environ["HL_WHISPER_DEVICE"] = "cpu"
        try:
            assert T.gpu_opted_in() is False
        finally:
            del os.environ["HL_WHISPER_DEVICE"]

        # ---- 4. whisper_safe: GPU first, CPU chain after it; a GPU failure costs one line, never the transcript
        real_dev, real_sec, real_time = T.choose_device, T._media_seconds, time.time
        clock = [1000.0]
        seen, log = [], []

        def fake(gpu_ok, gpu_seconds=600, cpu_seconds=1200):
            def run(cmd, *a, **k):
                if cmd[1] != "-c":
                    return real_run(cmd, *a, **k)
                seen.append((cmd[7], cmd[10]))
                if cmd[10] == "cuda" and not gpu_ok:
                    return subprocess.CompletedProcess(cmd, 1, stderr="RuntimeError: CUDA libraries missing (cublas64_12.dll)")
                clock[0] += gpu_seconds if cmd[10] == "cuda" else cpu_seconds
                Path(cmd[8]).write_text(json.dumps([{"start": 0, "end": 1, "text": "hi"}]), encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, stderr="")
            return run
        try:
            T._media_seconds = lambda m: 7200.0                           # a 2 h stream (simulated clock: the speed lines below)
            time.time = lambda: clock[0]
            T.choose_device = lambda: ("cuda", "8000 MB of GPU memory free")
            for ok, want_dev, want in ((True, "cuda", "whisper on the GPU (12.0x realtime)"), (False, "cpu", "whisper on the CPU (6.0x realtime)")):
                seen.clear()
                log.clear()
                subprocess.run = fake(ok)
                media = tmp / "x.mp4"
                media.write_bytes(b"x")
                segs = T.whisper_safe(media, ui=log.append)
                assert segs[0]["text"] == "hi" and T.LAST["device"] == want_dev, (T.LAST, log)
                assert any(want in x for x in log), log
                if ok:
                    assert seen == [("float16", "cuda")], seen
                else:
                    assert seen == [("float16", "cuda"), ("int8", "cpu")], seen        # same first CPU try as without a GPU
                    assert sum("did not work" in x and "using the CPU" in x for x in log) == 1, log     # one clear line
            T.choose_device = lambda: ("cpu", "no NVIDIA GPU found (nvidia-smi missing)")
            seen.clear()
            subprocess.run = fake(True)
            T.whisper_safe(media, ui=log.append)
            assert seen == [("int8", "cpu")] and T.LAST["device"] == "cpu", seen   # no GPU: exactly the old CPU chain
        finally:
            subprocess.run, T.choose_device, T._media_seconds, time.time = real_run, real_dev, real_sec, real_time
        assert T.WHISPER_TRIES == (("int8", None, True), ("int8", None, False), ("float32", 2, False)), T.WHISPER_TRIES
    finally:
        EV.reset()
        shutil.rmtree(tmp, ignore_errors=True)
    return "events survive a hard exit + torn line; run_report reads runs; GPU only with opt-in + free memory, any GPU failure -> CPU chain"


def t48_smoke_test():
    """tools/smoke_test.py (after every update + menu 6) runs offline here: result JSON shape, exit code = FAILs, and the checks
    that have everything they need on this box (imports, ffmpeg, encoder, render, disk) pass."""
    tmp = Path(tempfile.mkdtemp())
    out = tmp / "smoke.json"
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "smoke_test.py"), "--offline", "--json", str(out)],
                       capture_output=True, text=True, timeout=600)
    assert out.exists(), "no result JSON written:\n" + r.stdout[-800:] + r.stderr[-800:]
    j = json.loads(out.read_text(encoding="utf-8"))
    for k in ("date", "version", "commit", "offline", "fails", "seconds", "checks"):
        assert k in j, f"result lacks {k}"
    assert j["offline"] is True and j["version"] == (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    by = {c["name"]: c for c in j["checks"]}
    for c in j["checks"]:
        assert set(c) >= {"name", "ok", "skipped", "msg", "seconds"}, c
    assert r.returncode == j["fails"] == sum(1 for c in j["checks"] if not c["ok"]), (r.returncode, j["fails"])
    for name in ("imports", "ffmpeg", "encoder", "render", "disk"):
        assert by[name]["ok"], f"{name}: {by[name]['msg']}"
    for name in ("download", "ai33 + Hive reachable"):
        assert by[name]["skipped"] and "--offline" in by[name]["msg"], by[name]
    assert "watermark" in by["render"]["msg"], by["render"]
    for c in j["checks"]:
        if not c["ok"]:
            assert any(w in c["msg"] for w in ("->", "fix:", "Fix:")), f"{c['name']} fails without a remedy: {c['msg']}"
    assert "[FAIL]" in r.stdout or j["fails"] == 0
    assert "SMOKE:" in r.stdout and "[skip] download: skipped: --offline" in r.stdout, r.stdout[-600:]
    # the yt-dlp probe used by Setup (newest vs pinned) answers in one line with a clear verdict, never with a traceback
    r2 = subprocess.run([sys.executable, str(ROOT / "tools" / "smoke_test.py"), "--ytdlp-probe"], capture_output=True, text=True, timeout=120)
    assert r2.stdout.startswith(("[ok] yt-dlp", "[FAIL] yt-dlp")) and r2.returncode in (0, 1) and "Traceback" not in r2.stderr, r2.stdout + r2.stderr
    # the launcher's rollback plumbing: a failed smoke result blocks "last good", a result of another build does not
    sys.path.insert(0, str(ROOT / "tools"))
    import launcher as L
    saved = L.SMOKE_LAST
    try:
        L.SMOKE_LAST = tmp / "s.json"
        assert L.smoke_passed() is None
        head = L._git("rev-parse", "--short", "HEAD").stdout.strip()
        L.SMOKE_LAST.write_text(json.dumps({"fails": 2, "commit": head}), encoding="utf-8")
        assert L.smoke_passed() is False
        L.SMOKE_LAST.write_text(json.dumps({"fails": 2, "commit": "0000000"}), encoding="utf-8")
        assert L.smoke_passed() is None, "a smoke result of another build must not count"
        L.SMOKE_LAST.write_text(json.dumps({"fails": 0, "commit": head}), encoding="utf-8")
        assert L.smoke_passed() is True
    finally:
        L.SMOKE_LAST = saved
    # a PC on an old branch / a rolled-back build must never be left there by an update ("Already up to date" = old code)
    sim = tmp / "sim"
    subprocess.run(["git", "clone", "-q", str(ROOT), str(sim)], check=True, capture_output=True)
    shutil.copy2(ROOT / "tools" / "launcher.py", sim / "tools" / "launcher.py")
    g = lambda *a: subprocess.run(["git", "-C", str(sim)] + list(a), capture_output=True, text=True)   # noqa: E731
    g("commit", "-qam", "wip")
    main = g("rev-parse", "--abbrev-ref", "origin/HEAD").stdout.strip().split("/", 1)[-1]
    g("branch", "-q", "-f", main, "HEAD")
    def ensure_main(*before):
        for a in before:
            g(*a)
        r = subprocess.run([sys.executable, str(sim / "tools" / "launcher.py"), "--ensure-main"], capture_output=True, text=True, cwd=sim)
        return r.returncode, r.stdout, g("symbolic-ref", "-q", "--short", "HEAD").stdout.strip()
    rc, out, head = ensure_main(("checkout", "-q", main))
    assert rc == 0 and head == main and "NOT ON" not in out, (rc, out)
    for start in (("checkout", "-q", "-B", "justice-served"), ("checkout", "-q", "--detach", "HEAD")):
        rc, out, head = ensure_main(("checkout", "-q", main), start)
        assert rc == 0 and head == main, f"clean tree must be switched back to {main}: {out}"
        assert "NOT ON" in out and "switching" in out, out
    (sim / "config.json").write_text("{}", encoding="utf-8")                     # an edited file: never switch silently
    rc, out, head = ensure_main(("checkout", "-q", "-B", "stable"))
    assert rc == 1 and head == "stable" and f"git checkout {main}" in out and "config.json" in out, out
    sys.path.insert(0, str(ROOT / "tools"))
    import launcher as L2
    assert "no new code" in L2.update_summary((L2._version(), L2._git("rev-parse", "--short", "HEAD").stdout.strip()))
    assert "->" in L2.update_summary(("2000.1.1", "0000000"))
    ps1 = (ROOT / "tools" / "win" / "setup.ps1").read_text(encoding="utf-8")
    for need in ("--ensure-main", "--version-commit", "--record-last-good", "--rollback-git", "smoke_test.py", "ytdlp_pin.txt", "$Rollback"):
        assert need in ps1, f"setup.ps1 does not use {need}"
    assert (ROOT / "tools" / "win" / "ytdlp_pin.txt").read_text().strip().count(".") == 2, "ytdlp_pin.txt holds a version"
    bat = (ROOT / "H Labs.bat").read_bytes()
    assert b"-Rollback" in bat and b"\r\n" in bat and b"errorlevel 89 if not errorlevel 90" in bat
    shutil.rmtree(tmp, ignore_errors=True)
    return f"{len(j['checks'])} checks, {j['fails']} expected fails here, {j['seconds']} s"

def t47_renderer_shared_steps():
    """De-duplication 2026-11-16: the three OV-family looks (Overruled, Justice Served, Court Beacon) share one
    render_video skeleton. Every shared step lives in the base (voice, timeline pre-pass, staging, join, footage log)
    and a subclass only changes the look, so a segment rendered through a subclass is byte-identical to the base's."""
    import importlib.util
    import numpy as np
    from PIL import Image
    from ucf import config
    from ucf.render_ov import OVRenderer
    from ucf.render_tt import TTRenderer

    def _style_class(style, mod_name, cls_name):
        spec = importlib.util.spec_from_file_location(f"t47_{style}", ROOT / "styles" / style / "engine" / mod_name)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return getattr(m, cls_name)

    JS = _style_class("justice_served", "render_js.py", "JSRenderer")
    CB = _style_class("court_beacon", "render_cb.py", "CBRenderer")

    # 1) each shared step is written once, in the file that owns it: nobody else synthesises voice, joins or logs
    owner = {"synth_clips(": "ucf/render_tt.py", "join_segments(": "ucf/render_tt.py", "self.log.append(": "ucf/render_tt.py",
             "TL.build(": "ucf/render_ov.py"}       # TT keeps its own TL.build (its overlay pre-pass) + the shared one
    files = ("ucf/render_tt.py", "ucf/render_ov.py", "styles/justice_served/engine/render_js.py",
             "styles/court_beacon/engine/render_cb.py")
    for step, home in owner.items():
        hits = {f: (ROOT / f).read_text(encoding="utf-8").count(step) for f in files}
        assert hits[home], f"{home} lost its {step} - every look needs that step"
        for f, n in hits.items():
            assert n == 0 or f in (home, "ucf/render_tt.py"), f"{f} still does its own {step} - that step belongs to {home}"

    # 2) every shared step is inherited, not copied, by all three looks
    shared = {"_voice": TTRenderer, "_segments": TTRenderer, "_timeline_rows": TTRenderer, "_join": TTRenderer,
              "_footage_log": TTRenderer, "_vo_start": TTRenderer, "_plan_pieces": OVRenderer, "_clip_texts": OVRenderer,
              "_closing_segments": OVRenderer, "_finish_video": OVRenderer, "stage_clip": OVRenderer,
              "_compose_run": OVRenderer, "ov_card_clip": OVRenderer, "ov_sting": OVRenderer}
    for cls in (OVRenderer, JS, CB):
        for name, owner in shared.items():
            assert getattr(cls, name) is getattr(owner, name), f"{cls.__name__}.{name} is a copy of {owner.__name__}.{name}"
        for hook in ("_geometry", "_run_layers"):           # the look's own extension points
            assert callable(getattr(cls, hook)), f"{cls.__name__} has no {hook}"
    assert JS._geometry is not OVRenderer._geometry and CB._run_layers is not OVRenderer._run_layers, "the looks share no geometry"

    # 3) one short segment: base path vs subclass path, frame for frame
    tmp = Path(tempfile.mkdtemp())
    try:
        clip = tmp / "clip.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=3",
                        "-f", "lavfi", "-i", "sine=frequency=220:duration=3", "-c:v", "libx264", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(clip)], check=True)

        def flat(path, size, colour):
            Image.fromarray(np.full((size[1], size[0], 4), colour, dtype="uint8")).save(path)
            return path

        class _Base(OVRenderer):
            """The shared engine with plain colour graphics: no browser needed to compare the two paths."""
            GFX_DIR = "_t47_base"

            def _build_canvas(self):
                self.bg = flat(self.gdir / "bg.png", (1920, 1080), (14, 22, 38, 255))
                self.brand_png = flat(self.gdir / "brand.png", (1920, 1080), (220, 190, 90, 70))
                self.prog_png = flat(self.gdir / "prog.png", (1920, 1080), (200, 60, 50, 120))

        class _Look(_Base):
            """A style pack's shape: it overrides only the look hooks and hands the work back to the base."""
            GFX_DIR = "_t47_look"

            def _geometry(self, lay, tpl, act, path, t, opts):
                return super()._geometry(lay, tpl, act, path, t, opts)

            def _run_layers(self, geo, run, d, layers, blur, opts):
                return super()._run_layers(geo, run, d, layers, blur, opts)

        cfg = dict(config.load(style="overruled"))
        cfg.update({"work_dir": str(tmp / "work"), "encoder": "libx264", "x264_preset": "ultrafast", "cpu_threads": 2})
        src = {"clip.mp4": {"path": str(clip), "url": ""}}
        md5 = []
        for i, cls in enumerate((_Base, _Look)):
            rn = cls(cfg, src, tmp)
            out = tmp / f"seg_{i}.mp4"
            rn.stage_clip("clip.mp4", 0.2, 1.7, out, layers=[dict(png=rn.brand_png, s=0.3, e=1.2, fin=0.2, fout=0.2)],
                          prog=(0.0, 0.5))
            r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-map", "0:v", "-f", "framemd5", "-"],
                               capture_output=True, text=True)
            lines = [ln for ln in r.stdout.splitlines() if ln and not ln.startswith("#")]
            assert len(lines) > 20, f"{cls.__name__} rendered almost nothing ({len(lines)} frames)"
            md5.append(r.stdout)
        assert md5[0] == md5[1], "the subclass path renders different frames from the base path"
        frames = sum(1 for ln in md5[0].splitlines() if ln and not ln.startswith("#"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return f"{len(shared)} shared steps, no duplicated TTS/join/timeline, {frames} frames identical base vs subclass"


def t49_resume_and_checks():
    """Owner priorities #6 + #7 + #13 (2026-11-16): a run that stopped continues where it was (progress file per style + mode),
    the disk is checked BEFORE the render, the GPU memory is read and warned about, and the launcher and Studio build the
    run_stream.py command with ONE function."""
    import importlib.util
    import types
    import ucf
    from ucf import config, render as RND
    from ucf.runspec import build_run_command
    spec = importlib.util.spec_from_file_location("rs49", ROOT / "run_stream.py")
    rs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rs)
    tmp = Path(tempfile.mkdtemp())
    said = []
    rs.ui = lambda *m: said.append(" ".join(str(x) for x in m))
    real_usage, real_version = shutil.disk_usage, ucf.__version__
    free = {"gb": 500.0}      # fake disk: never the real free space of the machine this runs on (test 45 had that bug)
    shutil.disk_usage = lambda p: types.SimpleNamespace(total=1e12, used=0, free=free["gb"] * 1e9)
    made = []

    class Fake:                                              # stands in for the renderer: writes a video.mp4, counts the calls
        enc = "libx264"
        fail = set()

        def __init__(self, *a):
            self.log, self.notes = [], []

        def render_video(self, plan, v, folder, tts_dir, ui):
            made.append(v["n"])
            if v["n"] in Fake.fail:
                raise RuntimeError("power cut")
            (Path(folder) / "video.mp4").write_bytes(b"\0" * 100)
            return {"final": Path(folder) / "video.mp4", "timeline": [], "durs": [], "rows": [], "measured_total": 750.0}

        def thumbnail(self, *a):
            pass

        def write_footage_log(self, *a):
            pass

        def contact_sheet(self, *a):
            pass

        def qc(self, final, total):
            return {"ok": True, "loudness_lufs": -14.0, "duration": total}
    saved = (rs.TTRenderer, rs.Renderer, rs.sheets.edit_sheet, rs.sheets.metadata, rs.tts.chars_needed)
    rs.TTRenderer = rs.Renderer = Fake
    rs.sheets.edit_sheet = lambda *a: "sheet"
    rs.sheets.metadata = lambda *a: ("meta", [])
    rs.tts.chars_needed = lambda *a, **k: 0
    outroot = tmp / "out" / "2026-11-16_sid49_trial_tales_30"      # one output folder per stream + style / mode
    pf = tmp / "work" / "sid49" / "progress_trial_tales_30.json"

    def plan_of(tag=""):
        return {"cases": [{"id": i, "name": f"Case {i}{tag}", "in": "0:00:00", "out": "0:10:00", "status": "used"} for i in (1, 2, 3)],
                "videos": [{"n": i, "case_ids": [i], "title": f"T{i}{tag}"} for i in (1, 2, 3)]}

    def run(only=None, plan=None, stream_min=60):
        a = rs.parse_args(["x"] + (["--only", only] if only else []))
        R = rs.Run(a)
        R.cfg = config.load(style="trial_tales")
        R.cfg.update(notify_when_done=False, open_output_after_run=False, cleanup_after_run="never", watermark=False,
                     render_temp_dir="", output_dir="out", state_dir="state", work_dir="work")
        R.mode = config.apply_mode(R.cfg, "30")
        R.cfg["_mode_label"] = "30"
        R.root, R.sid, R.upload, R.stream_len = tmp, "sid49", "20261116", stream_min * 60
        R.state, R.work = tmp / "state", tmp / "work" / "sid49"
        R.state.mkdir(exist_ok=True)
        R.work.mkdir(parents=True, exist_ok=True)
        R.plan = plan or plan_of()
        R.plan_path = R.work / "plan_trial_tales_30.json"
        R.plan_path.write_text(json.dumps(R.plan), encoding="utf-8")
        (R.work / "plan_report.txt").write_text("r", encoding="utf-8")
        R.sources, R.meta = {}, {}
        made.clear()
        said.clear()
        rs.stage_render(R)
        return R

    try:
        # 1) a crash on video 3: the next run reuses 1 and 2, renders 3, and the report counts all three as done
        Fake.fail = {3}
        run()
        assert made == [1, 2, 3], made
        d = json.loads(pf.read_text(encoding="utf-8"))
        assert [d["videos"][k]["state"] for k in "123"] == ["done", "done", "failed"], d
        assert d["hlabs_version"] == ucf.__version__ and d["plan_fingerprint"] and d["videos"]["1"]["qc"] == "OK", d
        assert d["videos"]["1"]["folder"].startswith("Video_01") and d["videos"]["1"]["seconds"] == 750.0, d
        Fake.fail = set()
        run()
        assert made == [3], f"only the failed video renders again: {made}"
        assert any("video 1/3 already done (12:30, QC OK) - skipping; --only 1 forces it again" in m for m in said), said
        rep = (outroot / "run_report.txt").read_text(encoding="utf-8")
        assert all(f"Video {n}:" in rep for n in (1, 2, 3)) and "2 video(s) reused" in rep, rep
        # 2) video 2 done with its file, 1 and 3 pending: 2 is skipped, 1 and 3 render; --only 2 forces it
        pf.unlink()
        for n in (1, 3):
            shutil.rmtree(next(outroot.glob(f"Video_0{n}*")))
        vid2 = next(outroot.glob("Video_02*"))
        pl = plan_of()
        prog = {"hlabs_version": ucf.__version__, "plan_fingerprint": rs.plan_fingerprint(pl), "kind": "video", "videos": {
            "2": {"state": "done", "folder": vid2.name, "qc": "OK", "seconds": 750.0}}}
        pf.write_text(json.dumps(prog), encoding="utf-8")
        run(plan=pl)
        assert made == [1, 3], made
        pf.write_text(json.dumps(prog), encoding="utf-8")
        run(only="2", plan=pl)
        assert made == [2] and not any("already done" in m for m in said), (made, said)
        # a video whose video.mp4 is gone is made again
        pf.write_text(json.dumps(prog), encoding="utf-8")
        (vid2 / "video.mp4").unlink()
        run(plan=pl)
        assert 2 in made, made
        # 3) a changed plan or another H Labs version drops the file
        folders = {str(n): next(outroot.glob(f"Video_0{n}*")).name for n in (1, 2, 3)}
        alldone = {"hlabs_version": ucf.__version__, "plan_fingerprint": rs.plan_fingerprint(pl), "kind": "video",
                   "videos": {n: {"state": "done", "folder": f, "qc": "OK", "seconds": 750.0} for n, f in folders.items()}}
        pf.write_text(json.dumps(alldone), encoding="utf-8")
        run(plan=pl)
        assert made == [], f"everything done: nothing renders ({made})"
        pf.write_text(json.dumps(alldone), encoding="utf-8")
        run(plan=plan_of("-edited"))
        assert made == [1, 2, 3] and any("progress of an earlier run dropped (the plan changed)" in m for m in said), (made, said)
        pf.write_text(json.dumps(alldone), encoding="utf-8")
        ucf.__version__ = "2000.1.1"
        run(plan=pl)
        assert made == [1, 2, 3] and any("H Labs version changed" in m for m in said), (made, said)
        ucf.__version__ = real_version
        # the 5-min and the 8-min run (and clips) never share a progress file
        c8, c5 = {"style": "s", "_mode_label": "all", "min_case_minutes": 8}, {"style": "s", "_mode_label": "all", "min_case_minutes": 5}
        assert len({rs.progress_path("w", c8), rs.progress_path("w", c5), rs.progress_path("w", dict(c5, output_kind="clips"))}) == 3
        assert rs.progress_path("w", c5).name == "progress_s_all_min5.json"

        # 4) disk: stop BEFORE the render with the estimate (60 min x 0.25 GB = 15 GB), warn below twice that, pass with room
        shutil.rmtree(tmp / "out")
        pf.unlink()
        free["gb"] = 9.0
        try:
            run()
            raise AssertionError("a render with 9 GB free for a 15 GB need must stop")
        except SystemExit as e:
            assert "15 GB" in str(e) and "9.0 GB" in str(e) and "STOP BEFORE THE RENDER" in str(e), str(e)
        assert made == [], f"nothing may render before the stop: {made}"
        free["gb"] = 25.0
        run()
        assert made == [1, 2, 3] and any("WARNING" in m and "15 GB" in m for m in said), said
        assert rs.render_need_gb(3600) == 15.0 and rs.render_need_gb(60) == 5.0
        # the pieces' drive counts when render_temp_dir is set
        (tmp / "fast").mkdir()
        shutil.disk_usage = lambda p: types.SimpleNamespace(free=(2e9 if "fast" in str(p) else 500e9))
        try:
            rs.check_render_space({"render_temp_dir": str(tmp / "fast")}, tmp, 3600)
            raise AssertionError("a full render_temp_dir must stop the run")
        except SystemExit as e:
            assert "fast" in str(e), str(e)
    finally:
        shutil.disk_usage = real_usage
        ucf.__version__ = real_version
        rs.TTRenderer, rs.Renderer, rs.sheets.edit_sheet, rs.sheets.metadata, rs.tts.chars_needed = saved
        shutil.rmtree(tmp, ignore_errors=True)

    # 5) GPU memory: read from nvidia-smi (5 s timeout), unknown without it, warned below ~1.5 GB
    real_run = subprocess.run
    try:
        out = {"v": "8192, 7000\n"}

        def smi(cmd, *a, **k):
            if cmd[0] != "nvidia-smi":
                return real_run(cmd, *a, **k)
            assert k.get("timeout") == 5 and "memory.total,memory.free" in " ".join(cmd)
            if out["v"] is None:
                raise FileNotFoundError("nvidia-smi")
            return subprocess.CompletedProcess(cmd, 0, stdout=out["v"], stderr="")
        subprocess.run = smi
        assert RND.gpu_memory() == (8192, 7000)
        lines = []
        RND.warn_low_vram(lines.append)
        assert not lines, lines
        out["v"] = "4096, 900\n"
        RND.warn_low_vram(lines.append)
        assert len(lines) == 1 and "900 MB" in lines[0], lines
        out["v"] = None
        assert RND.gpu_memory() is None
        RND.warn_low_vram(lines.append)
        assert len(lines) == 1
        out["v"] = "garbage"
        assert RND.gpu_memory() is None
    finally:
        subprocess.run = real_run
    assert "GPU memory" in (ROOT / "tools" / "smoke_test.py").read_text(encoding="utf-8")

    # 6) one command builder: the same arguments the launcher / Studio built by hand before
    py, sc = "py", "run_stream.py"
    url = "https://youtu.be/abc"
    cases = [
        (url, "trial_tales", "all", {"brain": "hive", "queued": True, "min_case": 5, "voice": True, "watermark": False, "cleanup": False,
                                     "only": [1, 3]},
         [py, sc, url, "--brain", "hive", "--style", "trial_tales", "--mode", "all", "--queued", "--min-case", "5", "--confirm-tts",
          "--no-watermark", "--keep-source", "--only", "1,3"]),
        (url, "s", "clips", {"brain": "manual", "queued": True, "min_case": 8, "voice": True},          # clips: no TTS confirmation
         [py, sc, url, "--brain", "manual", "--style", "s", "--mode", "clips", "--queued", "--min-case", "8"]),
        ("C:\\Users\\me\\Videos\\hearing.mp4", "s", "30", {"brain": "hive", "queued": True, "min_case": 5},   # min-case only in all / clips
         [py, sc, "--local", "C:\\Users\\me\\Videos\\hearing.mp4", "--brain", "hive", "--style", "s", "--mode", "30", "--queued",
          "--confirm-tts"]),
        ("/home/me/clip folder", "s", "asis", {"brain": "hive", "voice": False},
         [py, sc, "--local", "/home/me/clip folder", "--brain", "hive", "--style", "s", "--mode", "asis"]),
        (url, "s", "60", {"brain": "hive", "voice": True, "min_case": 9},                                 # launcher menu 1 shape
         [py, sc, url, "--brain", "hive", "--style", "s", "--mode", "60", "--confirm-tts"]),
        ("D:\\v", "s", "all", {"brain": "hive", "min_case": 5, "voice": True, "transcript_file": "t.vtt"},   # launcher menu 2 shape
         [py, sc, "--local", "D:\\v", "--brain", "hive", "--style", "s", "--mode", "all", "--min-case", "5", "--transcript-file", "t.vtt",
          "--confirm-tts"]),
    ]
    for u, style, mode, o, want in cases:
        got = build_run_command(py, u, style, mode, o, script=sc)
        assert got == want, f"{got}\n!= {want}"
    # Studio's own method goes through the builder and gives the list it built by hand before
    sys.path.insert(0, str(ROOT / "tools" / "studio"))
    import server as S
    st = S.Studio(autostart=False)
    j = {"url": url, "style": "trial_tales", "mode": "all", "only": [1, 3],
         "options": {"min_case": 5, "voice": True, "watermark": False, "cleanup": False}}
    brain = "hive"
    try:
        b = (ROOT / ".brain").read_text(encoding="utf-8").strip()
        brain = b if b in ("hive", "manual") else "hive"
    except OSError:
        pass
    assert st._command(j) == [sys.executable, str(ROOT / "run_stream.py"), url, "--brain", brain, "--style", "trial_tales", "--mode", "all",
                              "--queued", "--min-case", "5", "--confirm-tts", "--no-watermark", "--keep-source", "--only", "1,3"], st._command(j)
    src = (ROOT / "tools" / "launcher.py").read_text(encoding="utf-8")
    assert '"--confirm-tts"' not in src and '"--min-case"' not in src and src.count("build_run_command(") >= 3, "launcher builds by hand again"
    return "resume skips done videos (--only forces, plan/version change drops), disk stop before render, VRAM read + warning, one command builder"


def t51_download_only():
    """Download-only tool (2026-11-20): link -> output/downloads/<title> [id].mp4 with the pipeline's engine, a sub-720p
    video is taken as it is (the pipeline's 720p floor is lowered to what YouTube has), a bad link does not stop the batch,
    the file is skipped when already there, and Studio / launcher build the command for mode "download"."""
    import importlib.util
    from ucf import download as D
    from ucf.runspec import build_run_command
    spec = importlib.util.spec_from_file_location("dlo", ROOT / "tools" / "download_only.py")
    M = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(M)
    assert M.safe_name('A/B: "Court"? day', "abc") == "A B Court day [abc].mp4"
    cmd = build_run_command("py", "https://youtu.be/x", "trial_tales", "download", {"queued": True, "voice": True})
    assert cmd[1].endswith("download_only.py") and cmd[2:] == ["https://youtu.be/x", "--queued"], cmd
    tmp = Path(tempfile.mkdtemp())
    real_info, real_fetch = D.info, D.fetch_video
    seen = {}

    def info(url, cfg):
        if "bad" in url:
            raise RuntimeError("yt-dlp could not read the URL")
        return {"id": url[-3:], "title": "Hearing " + url[-3:], "duration": 60, "best_height": 480 if "lo" in url else 1080,
                "is_live": False}

    def fetch(url, vid, workdir, cfg, meta=None):
        seen[vid] = (cfg["min_height"], cfg["max_height"])
        Path(workdir).mkdir(parents=True, exist_ok=True)
        f = Path(workdir) / "source.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1", "-c:v", "libx264", str(f)], check=True)
        f.write_bytes(f.read_bytes() + b"\0" * 1_100_000)
        return f
    D.info, D.fetch_video = info, fetch
    try:
        rc = M.main(["https://youtu.be/hi1", "https://youtu.be/bad", "https://youtu.be/lo2", "--out", str(tmp), "--queued",
                     "--max-height", "2160"])
        files = sorted(p.name for p in tmp.glob("*.mp4"))
        assert rc == 0 and files == ["Hearing hi1 [hi1].mp4", "Hearing lo2 [lo2].mp4"], (rc, files)
        assert seen["hi1"] == (720, 2160) and seen["lo2"] == (480, 2160), seen
        assert not list(tmp.glob(".part_*")), "temp folder left behind"
        seen.clear()
        M.main(["https://youtu.be/hi1", "--out", str(tmp), "--queued"])
        assert "hi1" not in seen, "an existing file must be skipped, not downloaded again"
    finally:
        D.info, D.fetch_video = real_info, real_fetch
        shutil.rmtree(tmp, ignore_errors=True)
    return "best quality to output/downloads, 480p-only video kept, bad link skipped, existing file skipped, Studio command ok"


def t52_shared_doc_kit():
    """Shared kit for the new documentary styles (2026-11-23): music bed ducks under court audio and SFX never land on
    court, speaker-labelled captions, paper / statute / pill cards render (no channel branding), and the Pexels/Pixabay
    library filler (fake API) downloads, credits, skips known clips and picks without repeats."""
    import re
    from ucf import audiomix as A, speakers as S, paper as P, stock as K
    tmp = Path(tempfile.mkdtemp())
    try:
        lib = tmp / "lib"
        for sub, name, src in (("music", "drone_tense", "sine=f=220:d=4"), ("sfx", "stamp_thud", "sine=f=80:d=0.4")):
            d = lib / sub / name
            d.mkdir(parents=True)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", src, str(d / "a.wav")], check=True)
        vid = tmp / "in.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x180:d=10", "-f", "lavfi",
                        "-i", "anullsrc=r=48000:cl=stereo", "-t", "10", "-c:v", "libx264", "-c:a", "aac", str(vid)], check=True)
        plan = A.MixPlan(duration=10, court=[(4.0, 7.0)], music=[A.MusicCue(0, 10, "drone_tense")],
                         sfx=[A.SfxCue(1.0, "stamp_thud"), A.SfxCue(5.0, "stamp_thud"), A.SfxCue(8.0, "whoosh")])
        rep = A.mix_onto(vid, tmp / "out.mp4", plan, lib, ui=lambda *a: None)
        assert any("dropped: inside court" in r for r in rep) and any("'whoosh' missing" in r for r in rep), rep

        def level(a, b):
            r = subprocess.run(["ffmpeg", "-v", "info", "-ss", str(a), "-t", str(b - a), "-i", str(tmp / "out.mp4"),
                                "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
            return float(re.search(r"mean_volume: (-?[\d.]+)", r.stderr).group(1))
        assert level(2.0, 3.5) - level(5.0, 6.5) > 15, "music must duck inside the court window"
        lines = [(0, 2, "How do you plead?"), (2.1, 3, "Not guilty."), (3.2, 4, "Okay."), (5, 6, "The weather.")]
        lab = S.label(lines, turns=[{"from": 4.5, "to": 6.5, "who": "LAWYER"}], names={"DEFENDANT": "SUMMER"})
        assert [x[2] for x in lab] == ["JUDGE", "SUMMER", "SUMMER", "LAWYER"], lab
        assert S.build_ass(lab, tmp / "c.ass", blocks=[(5, 6)]) == 3 and "SUMMER:" in (tmp / "c.ass").read_text()
        from PIL import Image
        a, b = P.statute_card("Penal Code 49.08", "A person commits an offense if the person causes the death of another by accident.",
                              "causes the death of another", tmp / "st.png", plain="DEATH WHILE DRUNK", penalty="2 TO 20 YEARS")
        assert Image.open(a).size == (1920, 1080) and a.read_bytes() != b.read_bytes()
        try:
            P.statute_card("X", "real text", "made up words", tmp / "bad.png")
            raise AssertionError("a highlight not in the statute text must be refused")
        except ValueError:
            pass
        steps = P.pill_stack(["JUNE 2022", "A FATHER'S DAY BARBECUE", "20 TO 30 ROUNDS · POLICE SAY"], tmp / "ps.png")
        assert len(steps) == 3 and Image.open(steps[0]).mode == "RGBA"
        for f in (P.chapter_card("HEARING 6", "JANUARY 28, 2025", "THE BOND", tmp / "ch.png"),
                  P.sentence_card("5 YEARS", "SENTENCE", ["State asked for: 2 years"], tmp / "se.png", struck="NO CONVICTION"),
                  P.comparison(("THE STATE ASKS", "2 YEARS"), ("DEFENSE ASKS", "ONE MORE CHANCE"), tmp / "cmp.png"),
                  P.calendar_grid("REPORTS TO PROBATION", [("MAR 23", True), ("APR 23", False)], tmp / "cal.png"),
                  P.top_bar("JAN 28, 2025", tmp / "tb.png", tag="BOND"), P.poll("WHAT WOULD YOU DO?", ["JAIL", "PROBATION"], tmp / "po.png", reveal=1)):
            assert Image.open(f).size == (1920, 1080), f
        real = (K._get_json, K._download, K._keys)
        K._keys = lambda: ("pk", "")
        K._get_json = lambda url, headers=None, tries=3: {"videos": [
            {"id": i, "duration": 10, "url": f"https://p/{i}", "user": {"name": "A"},
             "video_files": [{"file_type": "video/mp4", "width": 3840, "height": 2160, "link": f"u{i}4k"},
                             {"file_type": "video/mp4", "width": 1920, "height": 1080, "link": f"u{i}hd"}]} for i in range(5)]}
        got = []
        K._download = lambda url, dest, tries=3: (got.append(url), Path(dest).write_bytes(b"x"))[1]
        try:
            assert K.fetch_tag(lib, "gavel", count=3, ui=lambda *a: None) == 3 and got == ["u0hd", "u1hd", "u2hd"], got
            assert K.fetch_tag(lib, "gavel", count=3, ui=lambda *a: None) == 0
            (lib / "broll" / "gavel" / "pexels_0.mp4").unlink()
            K.fetch_tag(lib, "gavel", count=3, ui=lambda *a: None)
            assert got[-1] == "u3hd", "a clip already in credits.csv must not be downloaded again"
            used = set()
            first = K.pick_clips(lib, "gavel", 3, used)
            assert len(set(first)) == 3 and K.tags_on_disk(lib) == ["gavel"]
        finally:
            K._get_json, K._download, K._keys = real
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "music ducks under court, SFX kept off court, speaker captions, 7 card types render, stock fetch/credits/no repeats"


def t53_studio_settings():
    """Studio Settings (2026-11-23): keys are written only to ~/.config/umf/<file>.env (other lines kept, 0600), the API
    never returns a key value, bad input is refused, and the media library folder goes into config.local.json."""
    sys.path.insert(0, str(ROOT / "tools" / "studio"))
    import os
    import server as SV
    tmp = Path(tempfile.mkdtemp())
    old = (SV.KEY_DIR, SV._local_cfg_path)
    SV.KEY_DIR = tmp / "umf"
    SV._local_cfg_path = lambda: tmp / "config.local.json"
    try:
        SV.KEY_DIR.mkdir()
        (SV.KEY_DIR / "pexels.env").write_text("# note\nOTHER=1\n", encoding="utf-8")
        assert SV.set_key("pexels", " sk-123 ") is True
        txt = (SV.KEY_DIR / "pexels.env").read_text()
        assert "OTHER=1" in txt and "PEXELS_API_KEY=sk-123" in txt, txt
        if os.name != "nt":
            assert oct((SV.KEY_DIR / "pexels.env").stat().st_mode & 0o777) == "0o600"
        assert "sk-123" not in json.dumps(SV.keys_status())
        for bad in ("two words", "a\nB=1", "x" * 500):
            try:
                SV.set_key("pexels", bad)
                raise AssertionError("bad key accepted: " + bad[:20])
            except ValueError:
                pass
        assert SV.set_key("pexels", "") is False and "OTHER=1" in (SV.KEY_DIR / "pexels.env").read_text()
        lib = tmp / "lib"
        st = SV.settings_set({"media_library": str(lib)})
        assert (lib / "broll").is_dir() and st["library"]["broll"]["gavel"] == 0
        assert json.loads((tmp / "config.local.json").read_text())["media_library"] == str(lib)
    finally:
        SV.KEY_DIR, SV._local_cfg_path = old
        shutil.rmtree(tmp, ignore_errors=True)
    return "keys saved to .config/umf only (0600, never sent back), bad keys refused, library folder saved"


def t54_casedoc_and_engage():
    """Case document (2026-11-23): facts kept only with transcript evidence, the summary always exists (plan fallback),
    no official look; a real PDF page gets highlights + automatic black bars over personal data. Retention scheduler:
    no gap over the limit, value beats first, nothing shown before it is said."""
    import os
    from ucf import casedoc as C, engage as E
    tmp = Path(tempfile.mkdtemp())
    try:
        tx = ("Summer Diaz, you are charged with tampering with a governmental record. Bond is set at $3,000. "
              "I find you guilty and sentence you to 5 years in the Texas Department of Criminal Justice.")
        case = {"name": "Summer Diaz", "charge": "Tampering with a governmental record", "case_doc": {
            "defendant": {"value": "Summer Diaz", "evidence": "Summer Diaz, you are charged with"},
            "bond": {"value": "$3,000", "evidence": "Bond is set at $3,000"},
            "sentence": {"value": "5 years", "evidence": "sentence you to 5 years in the Texas Department"},
            "age": {"value": "26", "evidence": "she is twenty six years old"},
            "plea": {"value": "Guilty 10 years", "evidence": "I find you guilty and sentence you"}}}
        facts, dropped = C.build_facts(case, tx, {"court": "187th District Court"})
        assert facts["bond"] == "$3,000" and facts["sentence"] == "5 years" and "age" not in facts and "plea" not in facts, (facts, dropped)
        assert facts["charges"].startswith("Tampering") and facts["court"] == "187th District Court"
        f2, _ = C.build_facts({"id": "c7"}, "", {})
        assert f2["defendant"] == "c7", "the document must exist even with no facts"
        steps = C.summary_card(facts, tmp / "sum.png")
        assert len(steps) == len(facts) + 1, len(steps)
        html = " ".join(p.read_text() for p in tmp.glob("*.html")) if list(tmp.glob("*.html")) else ""
        assert "OFFICIAL" not in html.upper()
        assert C.mini_doc(facts, tmp / "mini.png").exists()
        # a real PDF (made here) with personal data
        from PIL import Image, ImageDraw
        pdf = tmp / "rec.pdf"
        try:                                     # optional (court record PDFs only): not every PC has it
            import pypdfium2  # noqa: F401
            has_pdf = True
        except ImportError:
            has_pdf = False
        if has_pdf:
            im = Image.new("RGB", (850, 1100), "white")
            im.save(tmp / "blank.pdf")
            txt = "STATE OF TEXAS v. SUMMER DIAZ\nPhone (210) 555-0147  DOB: 04/12/1997\nThe defendant is placed on deferred adjudication."
            subprocess.run([sys.executable, "-c", __import__("textwrap").dedent(f"""
    import pypdfium2.raw as R, ctypes
    doc=R.FPDF_CreateNewDocument(); page=R.FPDFPage_New(doc,0,612,792)
    font=R.FPDFText_LoadStandardFont(doc,b'Helvetica')
    for i,line in enumerate({txt!r}.split('\\n')):
        o=R.FPDFPageObj_CreateTextObj(doc,font,12.0)
        w=(line+'\\0').encode('utf-16-le'); R.FPDFText_SetText(o,ctypes.cast(ctypes.c_char_p(w),R.FPDF_WIDESTRING))
        R.FPDFPageObj_Transform(o,1,0,0,1,60,700-i*24); R.FPDFPage_InsertObject(page,o)
    R.FPDFPage_GenerateContent(page)
    import pypdfium2 as P
    d=P.PdfDocument(doc); d.save({str(pdf)!r})
    """)], check=True)
            assert "555-0147" in C.pdf_page_text(pdf)
            a, b, rep = C.record_card(pdf, tmp / "r", highlights=["deferred adjudication", "not on page"])
            assert any("2 redaction" in x for x in rep) and any("not on page" in x for x in rep), rep
            assert a.read_bytes() != b.read_bytes()
        # retention
        segs = [(0, 30, "vo"), (30, 150, "court"), (150, 170, "vo")]
        cands = [{"t": 40, "kind": "ruling", "text": "BOND: $3,000"}, {"t": 70, "kind": "fact", "text": "26 YEARS OLD"},
                 {"t": 160, "kind": "fact", "text": "TOO LATE"}] + E.find_jargon([(95, 98, "she is on deferred adjudication")])
        beats, rep = E.schedule(170, segs, cands, existing=[(0, 5)])
        g = E.max_gap(beats, segs, 170, existing=[(0, 5)])
        assert g["court"] <= 18.6 and g["vo"] <= 7.6, g
        late = [b for b in beats if b["text"] == "TOO LATE"]
        assert not late or late[0]["start"] >= 158, "a fact must not appear before it is said"
        assert any(b["kind"] == "jargon" for b in beats) and any(not b["value"] for b in beats) and rep
        assert all(beats[i]["kind"] != beats[i + 1]["kind"] or beats[i]["kind"] in ("zoom", "push") for i in range(len(beats) - 1))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "facts need transcript evidence, document always made, PDF highlight + auto redaction, no screen gap over limit"


def t57_tools_never_read_console():
    """2026-11-23 laptop smoke test: a key pressed during setup put ffmpeg into its "Enter command:" mode and the whisper /
    download checks timed out. ffmpeg / ffprobe / yt-dlp started by H Labs now get an empty input; Python children keep it."""
    import ucf  # noqa: F401
    t = time.time()
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "s16le", "-i", "-", "-f", "null", "-"], capture_output=True, timeout=20)
    assert time.time() - t < 10 and r.returncode == 0, "ffmpeg waited for console input"
    p = subprocess.Popen([sys.executable, "-c", "import sys; print(sys.stdin.read())"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert p.communicate(b"ok")[0].strip() == b"ok", "an explicit stdin= must still work"
    return "ffmpeg gets EOF at once instead of waiting on the console; explicit stdin untouched"


def t58_studio_update():
    """Update from the Studio (2026-11-23): version + commit shown, the update is refused while a stream runs, the queue is
    held during the restart, and after the restart the page gets old -> new version with the list of changes."""
    sys.path.insert(0, str(ROOT / "tools" / "studio"))
    import server as SV
    tmp = Path(tempfile.mkdtemp())
    old = (SV.UPD_PENDING, SV.UPD_RESULT, SV.QFILE)
    SV.UPD_PENDING, SV.UPD_RESULT, SV.QFILE = tmp / "p.json", tmp / "r.json", tmp / "q.json"
    try:
        v = SV.version_info()
        assert v["version"] and v["commit"] and v["can_update"], v

        class FakeStudio:
            jobs = [{"status": "running"}]
            paused = False

            def set_paused(self, x):
                self.paused = x
        ok, msg = SV.start_update(FakeStudio())
        assert not ok and "being made" in msg and not SV.UPD_PENDING.exists()
        first = SV._git("rev-list", "--max-parents=0", "HEAD").stdout.split()[0]
        head = SV._git("rev-parse", "HEAD").stdout.strip()
        back = SV._git("rev-parse", "HEAD~2").stdout.strip()
        SV.UPD_PENDING.write_text(json.dumps({"version": "2026.01.01", "commit": back[:7], "commit_full": back, "paused_before": False}))
        SV.QFILE.write_text(json.dumps({"jobs": [], "paused": True}))
        r = SV.finish_update()
        n = int(SV._git("rev-list", "--count", f"{back}..HEAD").stdout.strip())   # 2 on a straight line, more after a merge
        assert r["changed"] and r["from_version"] == "2026.01.01" and len(r["changes"]) == min(n, 40) >= 2 \
            and r["to_commit"] == head[:len(r["to_commit"])], (len(r["changes"]), n)
        assert not SV.UPD_PENDING.exists() and json.loads(SV.QFILE.read_text())["paused"] is False, "the queue must run again"
        assert SV.version_info()["last_update"]["seen"] is False
        SV.mark_update_seen()
        assert SV.version_info()["last_update"]["seen"] is True
        assert "not_applied" not in r
        # the pull failed (a file edited on this PC): the page must say the update did NOT apply, and name the file
        real_git = SV._git

        def fake_git(*a, **k):
            if a[:2] == ("rev-list", "--count"):
                return subprocess.CompletedProcess(a, 0, "3\n", "")
            if a[:1] == ("status",):
                return subprocess.CompletedProcess(a, 0, " M config.json\n", "")
            return real_git(*a, **k)
        SV._git = fake_git
        try:
            SV.UPD_PENDING.write_text(json.dumps({"version": "2026.01.01", "commit": head[:7], "commit_full": head}))
            r2 = SV.finish_update()
        finally:
            SV._git = real_git
        assert r2["not_applied"] == {"behind": 3, "edited": ["config.json"]} and not r2["changed"], r2
        assert "did NOT apply" in (ROOT / "tools" / "studio" / "static" / "app.js").read_text(encoding="utf-8")
        assert first
        bat = (ROOT / "H Labs Studio.bat").read_bytes()
        assert b"studio.ps1" in bat and b"\r\n" in bat and b"\n" not in bat.replace(b"\r\n", b"")
        ps = (ROOT / "tools" / "win" / "studio.ps1").read_text()
        assert "-eq 88" in ps or "-ne 88" in ps
    finally:
        SV.UPD_PENDING, SV.UPD_RESULT, SV.QFILE = old
        shutil.rmtree(tmp, ignore_errors=True)
    return "version shown, refused while a stream runs, queue held + released, old -> new + change list after restart"


def t61_send_to_developer():
    """Send to developer (2026-11-28): failed runs -> one GitHub issue in the private reports repo with this PC's facts and every
    run's error + log, keys removed, a PC-or-tool guess; without a token the report is saved in state/reports/."""
    sys.path.insert(0, str(ROOT / "tools" / "studio"))
    import server as SV
    import urllib.request
    tmp = Path(tempfile.mkdtemp())
    old = (SV.QFILE, SV.REPORT_DIR, SV.KEY_DIR, urllib.request.urlopen)
    SV.QFILE, SV.REPORT_DIR, SV.KEY_DIR = tmp / "q.json", tmp / "reports", tmp / "keys"
    try:
        st = SV.Studio(command=lambda j: ["true"], autostart=False)
        st.jobs = [{"id": "a1", "url": "https://youtu.be/x", "style": "trial_tales", "mode": "all", "status": "failed",
                    "error": "mode-all plan failed: C-04", "log": ["HIVE_API_KEY=abcd1234efgh5678 sent", "Traceback ...", "C-04 at 50:13"]},
                   {"id": "a2", "url": "https://youtu.be/y", "style": "overruled", "mode": "30", "status": "failed",
                    "error": "ModuleNotFoundError: No module named 'av'", "log": ["No module named 'av'"]},
                   {"id": "a3", "url": "https://youtu.be/z", "style": "overruled", "mode": "30", "status": "done", "log": []}]
        assert SV.guess_kind("No module named 'av'") == "pc" and SV.guess_kind("C-04 at 50:13") == "tool"
        title, body, labels = SV.build_report(st, st.jobs[:2])
        assert "abcd1234efgh5678" not in body and "[removed]" in body, "keys never leave the PC"
        assert "2 failed run(s)" in title and any(x.startswith("pc:") for x in labels) and "guess:tool" in labels, (title, labels)
        r = SV.send_report(st, ["a1"])                          # no token: saved locally, says how to set it
        assert not r["ok"] and Path(r["saved"]).exists() and "GitHub" in r["message"], r
        (SV.KEY_DIR).mkdir()
        (SV.KEY_DIR / "github.env").write_text("GITHUB_REPORT_TOKEN=tok_test_123\n")
        sent = {}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"html_url": "https://github.com/o/r/issues/7"}'

        def fake(req, timeout=0):
            sent["url"], sent["auth"], sent["data"] = req.full_url, req.headers.get("Authorization"), json.loads(req.data)
            return Resp()
        urllib.request.urlopen = fake
        r = SV.send_report(st, [])                              # no selection = every failed run
        assert r["ok"] and r["count"] == 2 and sent["url"].endswith(f"/repos/{SV.report_repo()}/issues"), (r, sent)
        assert sent["auth"] == "Bearer tok_test_123" and st._job("a1")["reported"] == "https://github.com/o/r/issues/7"
    finally:
        SV.QFILE, SV.REPORT_DIR, SV.KEY_DIR, urllib.request.urlopen = old
        shutil.rmtree(tmp, ignore_errors=True)
    return "failed runs -> one issue (PC facts + logs, keys removed, PC/tool guess); saved locally without a token"


def t62_private_repo_access():
    """Private H-Labs (2026-11-28): each PC makes its own key (kept in the user folder, made once), the clone switches to SSH
    over port 443 with that key, and the Studio / launcher keep using it for updates."""
    from ucf import access as A
    if not A._tool("ssh-keygen"):
        return "SKIPPED (no ssh-keygen here - Git for Windows brings it)"
    tmp = Path(tempfile.mkdtemp())
    old = (A.ROOT, A.KEY)
    try:
        repo = tmp / "repo"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/haseeb109/H-Labs.git"], check=True)
        A.ROOT, A.KEY = repo, tmp / "home" / "hlabs_github_key"
        assert not A.status()["key"] and A.use_key() is False, "no key -> the clone is left as it is"
        pub = A.make_key()
        assert pub.startswith("ssh-ed25519 ") and "hlabs-" in pub and A.KEY.exists(), pub
        assert A.make_key() == pub, "made once: the same key next time"
        st = A.status()
        assert st["remote"] == A.SSH_URL and ":443/" in st["remote"] and st["public_key"] == pub, st
        cmd = subprocess.run(["git", "-C", str(repo), "config", "core.sshCommand"], capture_output=True, text=True).stdout
        assert "IdentitiesOnly=yes" in cmd and str(A.KEY.as_posix()) in cmd and "BatchMode=yes" in cmd, cmd
        assert "make_key" in (ROOT / "tools" / "studio" / "server.py").read_text(encoding="utf-8")
        assert "access.use_key()" in (ROOT / "tools" / "launcher.py").read_text(encoding="utf-8"), "updates use the key"
    finally:
        A.ROOT, A.KEY = old
        shutil.rmtree(tmp, ignore_errors=True)
    return "own key per PC (made once, user folder), clone on SSH :443 with it, used by Studio + launcher updates"


def t63_brain_stub_reply():
    """2026-11-28 reports #2/#3: Hive answered with a small JSON without "cases" and the run crashed (KeyError 'cases'). The
    stub is sent back as a repair, the best real plan is kept, and Studio shows the real cause, not a recovered yt-dlp line."""
    from ucf import brain as B, validate as VAL
    replies = iter(['{"note": "ok"}', '{"cases": [], "videos": [], "gaps": []}', '{"note": "again"}'])
    real_s, real_v = B.stream_and_save, VAL.validate
    B.stream_and_save = lambda msgs, cfg, path=None, on_text=None: next(replies)
    VAL.validate = lambda plan, *a, **k: (["one problem"], [])
    try:
        plan, errs, _w = B.make_plan("p", 600, [], {"max_repair_rounds": 2, "brain": "hive", "model": "m"}, lambda *a: None)
    finally:
        B.stream_and_save, VAL.validate = real_s, real_v
    assert isinstance(plan, dict) and plan["cases"] == [] and errs == ["one problem"], (plan, errs)
    sys.path.insert(0, str(ROOT / "tools" / "studio"))
    import server as SV
    st = SV.Studio(command=lambda j: ["true"], autostart=False)
    j = {"log": [], "error": "", "failed_videos": []}
    for ln in ("ERROR: [youtube] x: Requested format is not available.", "Traceback (most recent call last):", "KeyError: 'cases'"):
        st._line(j, ln)
    assert j["error"] == "KeyError: 'cases'", j["error"]
    return "a reply without cases is sent back, the best real plan is kept; Studio shows the traceback's cause"


def t64_soft_packaging_kept():
    """Report #4 (2026-12-02, Justice Served): an 18 min case was dropped after 9 brain calls although only title / overlay rules
    were still broken. Such a case now keeps its video (rule-breaking overlays left out, titles flagged); case rules still block."""
    import json as _json
    from ucf import mode_all, config as CFG, validate as VAL
    segs, lines, caseA, caseB, caseC, passA, video_obj = _t12_fixtures()
    tmp = Path(tempfile.mkdtemp())
    try:
        cfg = CFG.load(style="trial_tales")
        cfg.update({"brain": "mock", "mode": "all", "title_system": "v10", "_mode_source": "cli", "brain_fallback": "",
                    "max_repair_rounds": 0, "_source_file": "mock.mp4"})
        v1 = video_obj(caseA, 1, "a", "13")
        v1["titles"][0]["text"] = v1["titles"][0]["text"].replace("REFUSES", "SLAPS")    # T-04: not in the style's banks
        (tmp / "a.json").write_text(_json.dumps(passA), encoding="utf-8")
        (tmp / "b1.json").write_text(_json.dumps({"video": v1}), encoding="utf-8")
        (tmp / "b2.json").write_text(_json.dumps({"video": video_obj(caseB, 2, "b", "6")}), encoding="utf-8")
        cfg["mock_passA_replies"] = [str(tmp / "a.json")]
        cfg["mock_passB_replies"] = [str(tmp / "b1.json"), str(tmp / "b2.json")]
        (tmp / "w").mkdir()
        plan, errs = mode_all.build_plan(segs, lines, "SCAN", 3300, cfg, lambda *m: None, tmp / "w")
        assert not errs and len(plan["videos"]) == 2 and plan.get("soft_ok_cases") == [1], (errs, plan.get("soft_ok_cases"))
        e2, w2 = VAL.validate(plan, 3300, segs, cfg)
        assert not e2, e2[:3]
        assert VAL.soft_only(["video 1 [karma]: T-04 x", "case 1 overlay 0:13:00 (fact): O-03 y"])
        assert not VAL.soft_only(["video 1: vo1 is empty"]) and not VAL.soft_only(["case 1: C-02 phases must be monotonic"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "only title / overlay rules left -> video kept, titles flagged; VO / case rules still block"


def t92_report14_labels_patterns_stubs():
    """Report #14 (2026-12-17, trial_tales_v11, 92jqX0VM0yM): deepseek flash answered r1 and r3 with ~8 tokens, every case
    had no category / case_types / signals, title tags 'caught_lying' / 'number_led', a 32-word bridge, a used case in no video."""
    from ucf import v11 as V, validate as VAL, brain as B
    segs = [{"start": 100.0, "end": 104.0, "text": "you lied to this court, I sentence you to ten years in prison"}]
    cases = [{"id": 1, "status": "used", "in": "0:01:40", "out": "0:12:00", "charge": "theft"},
             {"id": 4, "status": "used", "in": "0:20:00", "out": "0:30:00"}]
    v = {"n": 1, "case_ids": [1], "titles": [{"slot": i + 1, "pattern": p, "text": "t"} for i, p in
                                             enumerate(["caught_lying", "even_stunned", "thought_twist", "number_led", "one_moment"])]}
    plan = {"cases": cases, "videos": [v], "gaps": []}
    notes = V.fill_case_labels(plan, segs) + V.fix_title_patterns(plan)
    for c in cases:
        assert c["category"] in V.CATEGORIES and c["case_types"] and all(x in V.CASE_TYPES for x in c["case_types"]), c
        assert set(c["signals"]) == set(V.SIGNALS), c["signals"]
    pats = [t["pattern"] for t in v["titles"]]
    assert all(p in V.TITLE_PATTERNS for p in pats) and len(set(pats)) == 5 and pats[1:3] == ["even_stunned", "thought_twist"] \
        and pats[4] == "one_moment", pats
    assert any("own words" in n for n in notes) and any("pattern" in n for n in notes), notes
    src = (ROOT / "ucf" / "validate.py").read_text(encoding="utf-8")
    assert "fill_case_labels" in src and "fix_title_patterns" in src, "autofix fills the labels before the validator"
    E, W = [], []
    V._vo_words("bridge 4", " ".join(["word"] * 32) + ".", 35, 45, 99, 2.5, E, "video 1", W)
    assert not E and W and "short" in W[0], (E, W)
    E2 = []
    V._vo_words("bridge 4", " ".join(["word"] * 32) + ".", 35, 45, 99, 2.5, E2, "video 1")
    assert E2, "without the last resort a short bridge is still an error"
    # second run of 92jqX0VM0yM (v2026.12.18.1): case 4 (8:34) rejected -> "the ONLY reject reasons are procedure or under 2:00"
    p2 = json.loads(json.dumps(plan))
    p2["cases"].append({"id": 5, "status": "rejected", "in": "1:00:00", "out": "1:08:34", "name": "Jason Townson",
                        "reject_reason": "weak"})
    p2["cases"].append({"id": 6, "status": "used", "in": "2:00:00", "out": "2:01:05", "name": "Ricardo Vargas"})
    p2["videos"].append({"n": 2, "case_ids": []})
    notes = V.last_resort(p2, segs, {"pack": "trial_tales_v11", "runtime_max": 4200})
    st = {c["id"]: c["status"] for c in p2["cases"]}
    assert st[4] == "used" and st[5] == "used" and st[6] == "rejected", (st, notes)
    v1 = p2["videos"][0]
    assert v1["case_ids"][0] == 1 and 4 in sum((v["case_ids"] for v in p2["videos"]), []), p2["videos"]
    for v in p2["videos"]:
        for b in v.get("bridges") or []:
            assert 35 <= len(b["text"].split()) <= 45 and b["after_case_id"] in v["case_ids"], b
    assert "Jason goes" in V.setup_line({"name": "Jason Townson"}) and "the goes" not in V.setup_line({})
    # third run (v2026.12.18.3): the passenger's ruling was pending (followup_owed missing) and 5 chapters of cases played
    # earlier but later in the stream were dropped as "in the last 60 s" (the passenger plays last but is earlier in the stream)
    p3 = {"cases": [{"id": 4, "status": "rejected", "in": "1:13:49", "out": "1:26:15", "name": "Jason Townson",
                     "ruling_deferred": True}], "videos": [{"n": 1, "case_ids": []}]}
    nt = []
    V.place_passengers(p3, {"runtime_max": 4200}, nt)
    V.fill_followups(p3, nt)
    assert p3["videos"][0]["followup_owed"]["case"] == "Jason Townson", (p3, nt)
    cfg11 = {"pack": "trial_tales_v11"}
    c5 = {"id": 5, "status": "used", "in": "1:41:01", "out": "1:58:04", "name": "Darius Torres"}
    c4 = {"id": 4, "status": "used", "in": "1:13:49", "out": "1:26:15", "name": "Jason Townson"}
    vv = {"n": 1, "case_ids": [5, 4], "chapters": [{"tc": "1:41:01", "label": "a"}, {"tc": "1:47:50", "label": "b"},
                                                   {"tc": "1:57:14", "label": "c"}, {"tc": "1:13:49", "label": "d"}]}
    nt = V.fix_video(vv, [c5, c4], [], cfg11) or []
    tcs = [ch["tc"] for ch in vv["chapters"]]
    assert "1:47:50" in tcs and "1:57:14" in tcs, (tcs, nt)
    # the stub reply is asked again and does not use up a repair round
    d = Path(tempfile.mkdtemp())
    (d / "stub.txt").write_text("{}", encoding="utf-8")
    (d / "bad.txt").write_text("not json at all " * 30, encoding="utf-8")
    calls = []
    cfg = {"brain": "mock", "model": "m", "max_repair_rounds": 0,
           "_mock_queue": [str(d / "stub.txt"), str(d / "stub.txt"), str(d / "bad.txt")]}
    from unittest import mock
    with mock.patch.object(B.time, "sleep", lambda s: None):
        B.make_plan("p", 100, [], cfg, ui=calls.append)
    assert sum("empty reply" in c for c in calls) == 2 and sum("round" in c and "asking" in c for c in calls) == 3, calls
    assert cfg["_mock_queue"] == [], "all three replies were asked for"


def t93_autopilot_download_retry():
    """Studio 2026-12-18: keep-going run "_tlorTamUCE: download failed: ['ERROR: The downloaded file is empty']" after ONE try.
    Now the fallback clients and a plain try (no speed-up) follow, a 0-byte leftover is no download, and a stream that keeps
    failing rests a week instead of being tried every 20 minutes."""
    import subprocess as _sp
    from unittest import mock
    import ucf.library as L
    from ucf import autopilot as A, download as D
    tmp = Path(tempfile.mkdtemp())
    old = A.STATE
    try:
        A.STATE = tmp / "ap.json"
        folder = tmp / "streams"
        folder.mkdir()
        (folder / "20261201 Court [_tlorTamUCE].mp4").write_bytes(b"")          # the empty file of the failed try
        assert L.local_media("_tlorTamUCE", {"streams_folder": str(folder)}) is None, "a 0-byte file is not a download"
        n = {"run": 0}

        def fake_run(cmd, **k):
            n["run"] += 1
            if n["run"] < 3:
                (folder / "20261201 Court [_tlorTamUCE].mp4").write_bytes(b"")
                return _sp.CompletedProcess(cmd, 1, "", "ERROR: The downloaded file is empty")
            assert "--http-chunk-size" not in cmd or n["run"] < 4
            (folder / "20261201 Court [_tlorTamUCE].mp4").write_bytes(b"video" * 100)
            return _sp.CompletedProcess(cmd, 0, "", "")
        cfg = {"streams_folder": str(folder)}
        f = {"id": "_tlorTamUCE", "url": "https://www.youtube.com/watch?v=_tlorTamUCE", "title": "Court"}
        with mock.patch.object(_sp, "run", fake_run), mock.patch.object(D, "_supports", lambda flag: False):
            got = A.download_stream(f, cfg, ui=lambda *a: None)
        assert got and got.stat().st_size > 0 and n["run"] == 3, (got, n)
        assert not A.dl_resting("_tlorTamUCE") and "_tlorTamUCE" not in (A.state().get("dl_failed") or {})
        g = {"id": "badbadbad00", "url": "u", "title": "Bad"}
        fail = lambda cmd, **k: _sp.CompletedProcess(cmd, 1, "", "ERROR: The downloaded file is empty")
        with mock.patch.object(_sp, "run", fail), mock.patch.object(D, "_supports", lambda flag: False):
            for i in range(A.DL_TRIES):
                assert not A.dl_resting("badbadbad00")
                try:
                    A.download_stream(g, cfg, ui=lambda *a: None)
                    raise AssertionError("must fail")
                except L.LibraryError as e:
                    assert "tries" in str(e) and "empty" in str(e), e
        assert A.dl_resting("badbadbad00"), A.state()
        assert not list(folder.glob("*badbadbad00*")), "leftovers removed"
        # 2026-12-19 (ymgR_-TNu0s): "Sign in to confirm you're not a bot" -> every download pauses, the stream is not blamed
        bot = lambda cmd, **k: _sp.CompletedProcess(cmd, 1, "", "ERROR: [youtube] ymgR_-TNu0s: Sign in to confirm you're not a bot.")
        h = {"id": "ymgR_-TNu0s", "url": "u", "title": "B"}
        with mock.patch.object(_sp, "run", bot), mock.patch.object(D, "_supports", lambda flag: False):
            try:
                A.download_stream(h, cfg, ui=lambda *a: None)
                raise AssertionError("must stop")
            except A.BotCheck as e:
                assert "paused until" in str(e), e
        assert A.downloads_paused() > time.time() + 5 * 3600 and "ymgR_-TNu0s" not in (A.state().get("dl_failed") or {})
    finally:
        A.STATE = old
        shutil.rmtree(tmp, ignore_errors=True)


def t89_jsflabs_clone():
    """Owner 2026-12-17: "jsflabs ma voice clone kaise bana sakte hain" - Studio > Settings > Channel voices > Clone a voice:
    the sample becomes a clean mono WAV (max 30 s, min 8 s), goes to /voice-clone as multipart, the voice id comes back;
    no permission tick = no clone; only files in input/ are used."""
    import subprocess as _sp, tempfile, io, os as _os
    from unittest import mock
    from ucf import jsflabs as J
    sys.path.insert(0, str(ROOT / "tools" / "studio"))
    import server as SV
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        long_, short = td / "narrator.mp3", td / "short.wav"
        _sp.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=200:d=40", str(long_)], check=True)
        _sp.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=200:d=3", str(short)], check=True)
        wav, secs = J.prepare_sample(long_, td / "out")
        assert wav.suffix == ".wav" and 29.5 <= secs <= 30.5, secs
        try:
            J.prepare_sample(short, td / "out")
            raise AssertionError("a 3 s sample was accepted")
        except J.JSFError as e:
            assert e.code == "SAMPLE_TOO_SHORT"
        sent = {}

        class R:
            status = 201
            def __init__(self, req):
                sent["url"], sent["ct"], sent["body"] = req.full_url, req.headers.get("Content-type"), req.data
            def read(self):
                return json.dumps({"success": True, "data": {"voiceId": "jsf_clone_abc", "name": "SF Narrator"}}).encode()
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        old = _os.environ.get("JSFLABS_API_KEY")
        _os.environ["JSFLABS_API_KEY"] = "jsf_test_key_not_real"
        try:
            with mock.patch.object(J.urllib.request, "urlopen", lambda req, timeout=0: R(req)):
                v = J.clone(wav, "SF Narrator", "Male", "en")
                assert v["voiceId"] == "jsf_clone_abc" and sent["url"].endswith("/api/v1/voice-clone")
                assert sent["ct"].startswith("multipart/form-data; boundary=")
                for part in (b'name="name"\r\n\r\nSF Narrator', b'name="gender"\r\n\r\nMale', b'name="language"\r\n\r\nen',
                             b'name="audio"; filename="narrator_sample.wav"'):
                    assert part in sent["body"], part
                # Studio: permission tick needed, file only from input/
                inp = td / "input"; inp.mkdir()
                (inp / "narrator.mp3").write_bytes(long_.read_bytes())
                with mock.patch.object(SV, "INPUT", inp), mock.patch.object(SV, "STATE", td / "state"):
                    for bad in ({"file": "narrator.mp3", "name": "SF Narrator"},
                                {"file": "../../secret.mp3", "name": "SF Narrator", "consent": True}):
                        try:
                            SV.jsf_clone(bad)
                            raise AssertionError(f"accepted {bad}")
                        except ValueError:
                            pass
                    r = SV.jsf_clone({"file": "narrator.mp3", "name": "SF Narrator", "gender": "Male", "consent": True})
                    assert r["voice_id"] == "jsf_clone_abc" and not (inp / "narrator.mp3").exists(), r
        finally:
            if old is None:
                _os.environ.pop("JSFLABS_API_KEY", None)
            else:
                _os.environ["JSFLABS_API_KEY"] = old


def t87_sovereign_files_pack():
    """Sovereign Files v11 (2026-12-15): own pack (pack.json, not in stream style lists), script tags parse, pre-render
    checks catch long V blocks / a SENTENCE the judge never said / a colour another pack uses / a missing ai33 voice."""
    import importlib.util, json as _j
    d = ROOT / "styles" / "sovereign_files_v11"
    assert (d / "pack.json").exists() and not (d / "style.json").exists()
    spec = importlib.util.spec_from_file_location("sfs", d / "engine" / "sf_script.py")
    S = importlib.util.module_from_spec(spec); spec.loader.exec_module(S)
    pack = _j.loads((d / "pack.json").read_text(encoding="utf-8"))
    segs = [{"start": 341.0, "end": 346.0, "text": "you knew the rules"},
            {"start": 440.0, "end": 446.0, "text": "I sentence you to six years deferred adjudication"}]
    good = ("[COLD OPEN 00:05:41 to 00:06:06]\nV1 He came to court hoping for one more chance.\n"
            "[LABEL: March 2024, Houston]\nV2 The state agreed he needed treatment.\n[SPEAKER: JUDGE BOYD]\n[KEY]\n"
            "[SENTENCE: six years deferred adjudication]\n[CLIP 00:07:20 to 00:07:36]\n[END]\n")
    items, errs = S.parse(good)
    assert not errs and items[0]["kind"] == "cold_open" and items[-1]["kind"] == "end", (items, errs)
    voice = {1: 4.0, 2: 3.0}
    ok = S.check(items, variant="full_story", pack=pack, source_len=900, segs=segs, voice=voice,
                 facts="March 2024 Houston", other_packs={"colors": set(), "hashes": {}, "voices": {}}, test=True)
    assert not ok, ok
    bad = good.replace("six years deferred", "ten years in prison").replace(
        "V2 The state", "V2 " + "word " * 50 + "The state")
    items, _ = S.parse(bad)
    errs = " | ".join(S.check(items, variant="full_story", pack=pack, source_len=900, segs=segs, voice=voice,
                              facts="March 2024 Houston", other_packs={"colors": set(), "hashes": {}, "voices": {}}, test=True))
    assert "45" in errs and "SENTENCE" in errs.upper(), errs
    clash = {"colors": {pack["palette"]["gold"].upper()}, "hashes": {}, "voices": {}}
    errs = " | ".join(S.check(S.parse(good)[0], variant="full_story", pack=pack, source_len=900, segs=segs, voice=voice,
                              facts="March 2024 Houston", other_packs=clash, test=True))
    assert "palette" in errs, errs
    others = S.other_packs(ROOT, "sovereign_files_v11")
    for k in ("navy", "gold", "red"):
        assert pack["palette"][k].upper() not in others["colors"], k
    assert not any(S.shared_files(d, others).values())
    assert pack["voice"]["provider"] == "jsflabs"
    # JSF Labs voice: reply envelope -> audio downloaded from data.audio_url; a 429 waits retryAfterSeconds and retries
    import tempfile, os as _os
    spec = importlib.util.spec_from_file_location("sfv", d / "engine" / "sf_voice.py")
    V = importlib.util.module_from_spec(spec); spec.loader.exec_module(V)
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "a.wav"; src.write_bytes(b"RIFFfake")
        seen = []

        def fake_call(method, path, body=None, key=None, timeout=300):
            seen.append(body)
            if len(seen) == 1:
                return 429, {"success": False, "error": {"code": "RATE_LIMITED", "retryAfterSeconds": 0}}, {}
            return 200, {"success": True, "data": {"audio_url": src.as_uri(), "format": "wav", "characters": 5}}, {}
        V._call, old = fake_call, _os.environ.get("JSFLABS_API_KEY")
        _os.environ["JSFLABS_API_KEY"] = "jsf_test_key_not_real"
        try:
            out, n = V.synth("Hello", "jsf_default_henry", Path(td) / "V01", ui=lambda *a: None)
        finally:
            if old is None:
                _os.environ.pop("JSFLABS_API_KEY", None)
            else:
                _os.environ["JSFLABS_API_KEY"] = old
        assert out.suffix == ".wav" and out.read_bytes() == b"RIFFfake" and n == 5 and len(seen) == 2, (out, n, seen)
        assert seen[1] == {"text": "Hello", "voice_id": "jsf_default_henry", "speed": 1.0}, seen
        try:
            V.synth("Hello", "henry", Path(td) / "x")
            raise AssertionError("non-jsf voice id accepted")
        except RuntimeError:
            pass
    if not pack["voice"].get("voice_id"):
        errs = " | ".join(S.check(S.parse(good)[0], variant="full_story", pack=pack, source_len=900, segs=segs, voice=voice,
                                  facts="March 2024 Houston", other_packs={"colors": set(), "hashes": {}, "voices": {}}))
        assert "voice_id" in errs, errs
    # doc 2026-12-17: Step 2 cut list -> [CLIP n]; REMOVE splits a clip; title rules; export name; word band
    cuts = S.parse_cuts("| Clip | IN | OUT | Who speaks | Use |\n|---|---|---|---|---|\n"
                        "| 1 | 00:05:41 | 00:06:06 | Judge Boyd | cold open |\n| 2 | 00:07:00 | 00:07:40 | Defendant | setup |\n"
                        "\nC. REMOVE list\n| From | To | Why |\n|---|---|---|\n| 00:07:05 | 00:07:12 | dead air |\n")
    assert not cuts["errors"] and cuts["clips"][2]["a"] == 420 and cuts["remove"] == [(425.0, 432.0)], cuts
    it, e = S.parse("[CLIP 1]\nV1 He came to court hoping for one more chance.\n[KEY]\n[SENTENCE: six years deferred "
                    "adjudication]\n[CLIP 2]\n[END]\n")
    r, e2 = S.resolve(it, cuts, speakers=pack["speakers"], segs=segs)
    kinds = [x["kind"] for x in r]
    assert not e and not e2 and kinds[0] == "cold_open" and kinds.count("clip") == 2, (kinds, e, e2)
    assert any(x["kind"] == "speaker" and x["text"] == "DEFENDANT" for x in r)
    assert [(x["a"], x["b"]) for x in r if x["kind"] == "clip"] == [(420.0, 425.0), (432.0, 460.0)]
    assert "not in the cut list" in " ".join(S.resolve(S.parse("[CLIP 1]\n[CLIP 9]\n")[0], cuts)[1])
    assert S.resolve(S.parse("[CLIP 1]\n")[0], {"clips": {}})[1]
    late = S.parse("[COLD OPEN 00:05:41 to 00:06:06]\nV1 a\n[CLIP 00:07:20 to 00:07:30]\n[CLIP 00:06:10 to 00:06:20]\n[END]\n")[0]
    errs = " | ".join(S.check(late, variant="hearing_cut", pack=pack, test=False))
    assert "order they happened" in errs and "narration is" in errs, errs
    assert S.check_title("Judge Boyd Gives Marcus Hill 20 YEARS After He Lied About the Drug Test", "hearing_cut") == []
    bad = " | ".join(S.check_title("He Thought He Could Walk Free But Judge Boyd SAID NO In The Court (Full Story)",
                                   "hearing_cut"))
    assert "walk free" in bad and "CAPS" in bad and "only on a Full Story" in bad and "first 45" not in bad, bad
    assert "ends with" in " ".join(S.check_title("Judge Boyd Gives Marcus Hill 20 YEARS After He Lied About the Test",
                                                 "full_story"))
    assert S.export_name("2026-12-18", "hearing_cut", "John Smith") == "SF_2026-12-18_HC_Smith.mp4"
    assert S.export_name("2026-12-18", "full_story", "") == "SF_2026-12-18_FS_Defendant.mp4"
    assert -26 <= pack["audio"]["music_under_voice_db"] <= -20 and pack["variants"]["hearing_cut"]["music"] == "narration"
    for k in ("master", "P1", "P2", "P3A", "P3B", "P4", "P5", "guidelines"):
        assert (d / pack["prompts"][k]).exists(), k
    master = (d / pack["prompts"]["master"]).read_text(encoding="utf-8")
    assert "[CLIP n]" in master and "STEP 7" in master and "ai33" not in master


def t90_studio_sovereign_files():
    """Owner 2026-12-17: "isko studio ma new style rakhna" - Studio > Sovereign Files: a job per case, the four text boxes
    saved to the job folder, the hearing video brought into source/, safe job names, the master prompt with the transcript."""
    import tempfile
    from unittest import mock
    sys.path.insert(0, str(ROOT / "tools" / "studio"))
    import server as SV
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        vid = td / "hearing [0oG8RyxtKTc].mp4"
        vid.write_bytes(b"not really a video")
        with mock.patch.object(SV, "OUT", td / "out"), mock.patch.object(SV, "SF_DIR", td / "out" / "sovereign_files"):
            for bad in ("../x", "", "a/b", "..", " "):
                try:
                    SV.sf_save({"name": bad})
                    raise AssertionError(f"job name {bad!r} accepted")
                except ValueError:
                    pass
            try:
                SV.sf_save({"name": "J1", "date": "18-12-2026"})
                raise AssertionError("bad date accepted")
            except ValueError:
                pass
            r = SV.sf_save({"name": "2026-12-18 Smith HC", "variant": "hearing_cut", "date": "2026-12-18", "defendant": "John Smith",
                            "cuts": "| Clip | IN | OUT |\r\n| 1 | 00:05:41 | 00:05:56 |", "script": "[CLIP 1]\nV1 hi\n[END]",
                            "titles": "Judge Boyd ...", "video": str(vid)})
            job = td / "out" / "sovereign_files" / "2026-12-18 Smith HC"
            assert (job / "source" / vid.name).exists() and (job / "voice").is_dir(), r
            assert "\r" not in (job / "cuts.txt").read_text(encoding="utf-8") and r["texts"]["script"].startswith("[CLIP 1]")
            assert r["meta"] == {"variant": "hearing_cut", "date": "2026-12-18", "defendant": "John Smith"}, r["meta"]
            assert [j["name"] for j in SV.sf_list()] == ["2026-12-18 Smith HC"]
            try:
                SV.sf_save({"name": "2026-12-18 Smith HC", "video": str(td / "notes.txt")})
                raise AssertionError("a .txt accepted as the hearing video")
            except ValueError:
                pass
            p = SV.sf_prompt()["text"]
            assert p.startswith("You are the Sovereign Files case editor") and "[paste the full transcript" in p
            (job / "transcript_for_claude.txt").write_text("[0:05:41] you knew the rules\n", encoding="utf-8")
            p = SV.sf_prompt("2026-12-18 Smith HC")["text"]
            assert p.rstrip().endswith("[0:05:41] you knew the rules") and "[paste the full transcript" not in p
            try:
                SV.sf_run({"name": "2026-12-18 Smith HC", "action": "rm -rf"})
                raise AssertionError("unknown action accepted")
            except ValueError:
                pass
    idx = (ROOT / "tools" / "studio" / "static" / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "tools" / "studio" / "static" / "app.js").read_text(encoding="utf-8")
    assert 'href="#sf"' in idx and "function renderSf" in js and "/api/sf-run" in js


def t91_autopilot_download_categories():
    """Owner 2026-12-17: "channel ke sarri videos download kra ur sath sath index chalti rahai ... daily new streams ...
    cases category ki libs bana lo taka kal ko hum channels ki just category change kra ur videos bana start ho jaii".
    The whole channel list is the backlog (read once a day), streams are downloaded while the drive has room, keep-going
    runs index / download only (no cases queued), a channel's categories change on this PC, category libraries are written."""
    import zipfile
    from unittest import mock
    import ucf.library as L
    from ucf import autopilot as A, channels as C
    tmp = Path(tempfile.mkdtemp())
    old = (L.LOCAL, L.token, A.STATE, A.ROOT)
    try:
        L.LOCAL, L.token, A.STATE, A.ROOT = tmp / "lib", (lambda: ""), tmp / "ap.json", tmp
        chan = [{"id": f"vid{i:08d}", "title": f"Stream {i}", "url": f"https://www.youtube.com/watch?v=vid{i:08d}"} for i in range(6)]
        calls = {"list": 0, "dl": [], "idx": []}

        def fake_list(url, cfg, limit=None):
            calls["list"] += 1
            return chan[: limit or None]

        def fake_dl(f, cfg, ui=print):
            calls["dl"].append(f["id"])
            Path(cfg["streams_folder"]).mkdir(parents=True, exist_ok=True)
            (Path(cfg["streams_folder"]) / f"20261201 {f['title']} [{f['id']}].mp4").write_bytes(b"x")
            return Path(cfg["streams_folder"])

        def fake_index(url, cfg, ui=print, force=False, whisper=False):
            vid = L.video_id(url)
            calls["idx"].append(vid)
            L.save_stream({"id": vid, "url": url, "title": "T", "date": "20261201",
                           "cases": [{"id": f"{vid}_60", "name": "N", "category": "Drugs", "hearing": "Plea & sentencing",
                                      "score": 8, "minutes": 20, "in": "0:01:00", "out": "0:21:00", "link": ""}]})
        cfg = {"streams_folder": str(tmp / "streams"),
               "autopilot": {"enabled": True, "channel": "https://www.youtube.com/@court", "check_last": 2, "backfill_per_run": 2,
                             "download": True, "download_per_run": 2, "min_free_gb": 1, "keep_going": True, "keep_going_minutes": 20,
                             "make_videos": True}}
        with mock.patch.object(L, "channel_streams", fake_list), mock.patch.object(A, "download_stream", fake_dl), \
                mock.patch.object(L, "index_stream", fake_index), mock.patch.object(A, "backlog", lambda c, ch=None: [
                    {"id": f["id"], "url": f["url"], "why": "channel"} for f in ch or [] if f["id"] not in A._in_library()]), \
                mock.patch.object(A, "free_gb", lambda p: 500.0):
            added = []
            r = A.run(cfg, add_job=lambda u, st, m, o: added.append(st), ui=lambda *a: None, force_route=True)
            assert calls["idx"][:2] == ["vid00000000", "vid00000001"], calls       # the newest streams first
            assert r["downloaded"] == 2 and r["new_streams"] == 2 and r["backfilled"] == 2 and r["left"] == 2, r
            assert added and r["categories"]["Drugs"] >= 1 and A.state()["more"] is True, (added, r.get("categories"))
            assert (tmp / "output" / "H Labs category libraries.xlsx").is_file()
            with zipfile.ZipFile(tmp / "output" / "H Labs category libraries.xlsx") as z:
                assert len([n for n in z.namelist() if n.startswith("xl/worksheets/")]) == 1 + len(L.CATEGORIES)
            lib = json.loads((L.LOCAL / "categories" / "Drugs.json").read_text(encoding="utf-8"))
            assert lib["category"] == "Drugs" and all(not c.get("claim") for c in lib["cases"])
            n_list = calls["list"]
            # keep-going: due 20 min later while old streams are left; that run indexes, queues nothing, no new full list
            assert not A.due(cfg) and A.due(cfg, now=time.time() + 21 * 60) and not A.route_due(cfg, now=time.time() + 21 * 60)
            added.clear()
            r2 = A.run(cfg, add_job=lambda u, st, m, o: added.append(st), ui=lambda *a: None)
            assert not added and r2["backfilled"] == 2 and "plan" in r2 and not r2["queued"], r2
            assert calls["list"] == n_list + 1, calls["list"]               # only the newest check_last, the list is cached
            # make videos off (the default): a full run finds cases and plans, but claims / queues nothing
            off = dict(cfg, autopilot={k: v for k, v in cfg["autopilot"].items() if k != "make_videos"})
            r4 = A.run(off, add_job=lambda u, st, m, o: added.append(st), ui=lambda *a: None, force_route=True)
            assert not added and not r4["queued"] and r4["plan"] and A.DEFAULTS["make_videos"] is False, r4["queued"]
            # the drive is full: downloads wait, indexing goes on
        with mock.patch.object(L, "channel_streams", fake_list), mock.patch.object(A, "download_stream", fake_dl), \
                mock.patch.object(L, "index_stream", fake_index), mock.patch.object(A, "free_gb", lambda p: 3.0):
            n = len(calls["dl"])
            r3 = A.run(dict(cfg, autopilot=dict(cfg["autopilot"], min_free_gb=60)), ui=lambda *a: None)
            assert len(calls["dl"]) == n and any("GB free" in e for e in r3["errors"]), r3["errors"]
        # a channel's categories change on this PC (config.local.json "lanes"); an older style can be switched on
        lanes = C.profiles({"overruled": {"categories": ["Drugs"]}, "trial_tales": {"categories": ["Theft & Fraud"], "enabled": True},
                            "court_beacon": {"enabled": False}})
        assert lanes["overruled"]["categories"] == ["Drugs"] and lanes["overruled"]["hearings"] == C.profiles({})["overruled"]["hearings"]
        assert "trial_tales" in lanes and "court_beacon" not in lanes and "trial_tales" not in C.profiles({})
    finally:
        L.LOCAL, L.token, A.STATE, A.ROOT = old
        shutil.rmtree(tmp, ignore_errors=True)
    sys.path.insert(0, str(ROOT / "tools" / "studio"))
    import server as SV
    with tempfile.TemporaryDirectory() as td:
        cfgp = Path(td) / "config.local.json"
        with mock.patch.object(SV, "_local_cfg_path", lambda: cfgp), mock.patch.object(C, "ROOT", Path(td)):
            (Path(td) / "styles").symlink_to(ROOT / "styles")
            got = {x["id"]: x for x in SV.lanes_set({"style": "overruled", "categories": ["Drugs", "Nope"], "per_cycle": 3})}
            assert got["overruled"]["categories"] == ["Drugs"] and got["overruled"]["changed"] and got["overruled"]["per_cycle"] == 3
            try:
                SV.lanes_set({"style": "overruled", "categories": []})
                raise AssertionError("an empty lane was accepted")
            except ValueError:
                pass
            got = {x["id"]: x for x in SV.lanes_set({"style": "overruled", "reset": True})}
            assert not got["overruled"]["changed"] and "lanes" not in json.loads(cfgp.read_text())


def t88_jsflabs_voice():
    """Owner 2026-12-15: "ai33 khatam ya optional, jsflabs sub channels ke voiceovers ke liye, channel ke sath voice id".
    JSF Labs is a TTS provider (reply -> audio_url download, 429 retry), every channel has its own voice id (config.local.json
    jsflabs_voices, Studio > Settings > Channel voices), the check before the render falls back to ai33 / the local voice."""
    import subprocess as _sp, tempfile, os as _os, run_stream as RS
    from unittest import mock
    from ucf import jsflabs as J, tts as T, config as C
    assert C.DEFAULTS["tts_order"][0] == "jsflabs" and "jsflabs" in T.PROVIDERS
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        src = td / "a.wav"
        _sp.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=300:d=1", str(src)], check=True)
        seen = []

        def fake_call(method, path, body=None, key=None, timeout=300):
            seen.append((method, path, body))
            if path == "/text-to-speech" and len(seen) == 1:
                return 429, {"success": False, "error": {"code": "RATE_LIMITED", "retryAfterSeconds": 0}}, {}
            if path == "/text-to-speech":
                return 200, {"success": True, "data": {"audio_url": src.as_uri(), "format": "wav", "characters": 9}}, {}
            if path.startswith("/voices"):
                return 401, {"success": False, "error": {"code": "INVALID_API_KEY", "message": "no"}}, {}
        old = _os.environ.get("JSFLABS_API_KEY")
        _os.environ["JSFLABS_API_KEY"] = "jsf_test_key_not_real"
        try:
            with mock.patch.object(J, "_call", fake_call):
                cfg = {"tts_order": ["jsflabs"], "jsflabs_voice": "jsf_default_henry"}
                wav = T._synth_once("Test line.", td / "c1", cfg)
                assert wav.exists() and 0.9 < T.dur(wav) < 1.1 and len(seen) == 2, seen
                assert seen[1][2] == {"text": "Test line.", "voice_id": "jsf_default_henry", "speed": 1.0}, seen
                # another channel's voice is another cache file (never the first channel's audio)
                wav2 = T._synth_once("Test line.", td / "c1", dict(cfg, jsflabs_voice="jsf_default_aaliya"))
                assert wav2 != wav and len(seen) == 3
                ok, msg = J.check_key()
                assert not ok and "INVALID_API_KEY" in msg, msg
                try:
                    T._synth_once("x", td / "c2", dict(cfg, jsflabs_voice="henry"))
                    raise AssertionError("a voice id without jsf_ was used")
                except RuntimeError as e:
                    assert "jsf_" in str(e)
        finally:
            if old is None:
                _os.environ.pop("JSFLABS_API_KEY", None)
            else:
                _os.environ["JSFLABS_API_KEY"] = old
        # per channel voice: config.local.json "jsflabs_voices" {style: id} -> cfg["jsflabs_voice"] of that style
        cj = td / "config.json"
        cj.write_text(json.dumps({"style": "court_beacon", "jsflabs_voices": {"court_beacon": "jsf_default_cb",
                                                                               "overruled": "jsf_default_ov"}}), encoding="utf-8")
        assert C.load(cj)["jsflabs_voice"] == "jsf_default_cb"
        assert C.load(cj, style="overruled")["jsflabs_voice"] == "jsf_default_ov"
        assert C.load(cj, style="justice_served")["jsflabs_voice"] == ""
    # check before the render: no voice id -> ai33 when its key is set, else the local voice; key works -> JSF Labs only
    base = ["jsflabs", "ai33", "voicestudio", "say"]
    with mock.patch.object(C, "api_key", lambda var, f: "k" if var == "AI33_API_KEY" else None), \
            mock.patch.object(RS, "_ai33_preflight") as a33:
        cfg = {"tts_order": list(base), "jsflabs_voice": "", "style": "court_beacon"}
        RS._voice_preflight(cfg, 500)
        assert cfg["tts_order"][0] == "ai33" and "jsflabs" not in cfg["tts_order"] and a33.called
    with mock.patch.object(C, "api_key", lambda var, f: None), mock.patch.object(T, "piper_ok", return_value=True):
        cfg = {"tts_order": list(base), "jsflabs_voice": "jsf_default_henry", "style": "x"}
        with mock.patch.object(J, "check_key", return_value=(False, "JSF Labs INVALID_API_KEY")):
            RS._voice_preflight(cfg, 500)
        assert cfg["tts_order"][:2] == ["piper", "sapi"] and "jsflabs" not in cfg["tts_order"], cfg
        cfg = {"tts_order": list(base), "jsflabs_voice": "jsf_default_henry", "style": "x"}
        with mock.patch.object(J, "check_key", return_value=(True, "key ok")):
            RS._voice_preflight(cfg, 500)
        assert cfg["tts_order"][0] == "jsflabs" and "ai33" not in cfg["tts_order"], cfg
    # Studio: the key list asks for JSF Labs, ai33 is optional; a channel voice is saved on this PC only
    sys.path.insert(0, str(ROOT / "tools" / "studio"))
    import server as SV
    need = {k["id"]: k["need"] for k in SV.KEY_SPECS}
    assert need["jsflabs"] is True and need["ai33"] is False, need
    with tempfile.TemporaryDirectory() as td:
        lp = Path(td) / "config.local.json"
        with mock.patch.object(SV, "_local_cfg_path", return_value=lp):
            v = {c["id"]: c for c in SV.set_channel_voice("court_beacon", "jsf_default_henry")}
            assert v["court_beacon"]["voice_id"] == "jsf_default_henry" and v["court_beacon"]["source"] == "this PC"
            assert json.loads(lp.read_text())["jsflabs_voices"] == {"court_beacon": "jsf_default_henry"}
            for bad in (("court_beacon", "henry"), ("no_such_channel", "jsf_default_x")):
                try:
                    SV.set_channel_voice(*bad)
                    raise AssertionError(f"accepted {bad}")
                except ValueError:
                    pass
            SV.set_channel_voice("court_beacon", "")
            assert json.loads(lp.read_text())["jsflabs_voices"] == {}


def t86_v11_competitor_editing():
    """Owner 2026-12-15: v11 zoomed too much - edit like the best new court channels: judge | defendant split screen for the
    whole hearing, push-in only on the outcome line (1.06x), no 20-s push-in breaker; QC does not fail the long steady shot.
    Title rules carry the competitor formulas and the defendant-quote thumbnail rule; cold open 15-20 s."""
    import importlib.util, json as _j
    from ucf import validate_v10 as V10
    spec = importlib.util.spec_from_file_location("rv11", ROOT / "styles" / "trial_tales_v11" / "engine" / "render_v11.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    st = _j.loads((ROOT / "styles" / "trial_tales_v11" / "style.json").read_text(encoding="utf-8"))
    vis = st["config"]["v11"]["visual"]
    assert vis["split_screen"]["mode"] == "always" and vis["slow_zoom"]["triggers"] == ["outcome"], vis
    assert vis["slow_zoom"]["static_breaker"] is False and vis["slow_zoom"]["to"] <= 1.08, vis
    r = m.V11Renderer.__new__(m.V11Renderer)
    r.v = st["config"]["v11"]
    r._tile_roles = lambda *a, **k: (0, 1)
    r.speaker_lines = lambda *a, **k: []
    tpl = next(k for k, v in m.L.TEMPLATES.items() if len(v) >= 2)
    assert r._split_windows("x.mp4", 0.0, 0.0, 300.0, tpl, [(0.0, 300.0)]) == [(0.0, 300.0, "split", 0, 1)]
    r.v = {"visual": {"split_screen": {"enabled": True}}}
    assert r._split_windows("x.mp4", 0.0, 0.0, 300.0, tpl, [(0.0, 300.0)])[0][2] == "full", "old look kept as the default"
    for s in ("court_beacon", "justice_served", "overruled", "trial_tales_v11", "audit_style"):
        tr = (ROOT / "styles" / s / "prompts" / "title_rules.md").read_text(encoding="utf-8")
        assert "COMPETITOR FORMULAS" in tr and "DEFENDANT'S OWN" in tr and "15-20 seconds" in tr, s
    for s in ("court_beacon", "justice_served"):
        b = V10.parse_banks((ROOT / "styles" / s / "prompts" / "title_rules.md").read_text(encoding="utf-8"))
        assert "nuclear" in b["power"] and "massive" in b["emphasis"] and "probation" in b["hook"], (s, b)
    return "split always, outcome-only 1.06x push-in, competitor title + thumbnail rules in 5 styles"


def t85_channel_lanes_autopilot_record():
    """2026-12-14: every channel has its own case categories (style.json "cases"); the router gives each channel the best
    free cases of ITS lane, never one case to two channels; the autopilot claims + queues them; the Excel record opens."""
    import zipfile
    import ucf.library as L
    from ucf import autopilot as A, channels as C, schema, xlsx
    lanes = C.profiles()
    assert {"court_beacon", "justice_served", "overruled", "trial_tales_v11", "audit_style"} <= set(lanes), lanes
    assert "trial_tales" not in lanes                                   # the older look: only by hand
    for sid in lanes:
        s = json.loads((ROOT / "styles" / sid / "style.json").read_text(encoding="utf-8"))
        assert not schema.check_style(s, sid), schema.check_style(s, sid)
        for c in lanes[sid]["categories"]:
            assert c == "*" or c in L.CATEGORIES, (sid, c)
        assert "CHANNEL LANE" in (ROOT / "styles" / sid / "prompts" / "title_rules.md").read_text(encoding="utf-8")
    def row(i, cat, hear, score, mins=20, claim=None, date="20261201"):
        return {"id": f"v_{i}", "category": cat, "hearing": hear, "score": score, "minutes": mins, "claim": claim, "date": date,
                "url": "https://www.youtube.com/watch?v=abcdefghijk", "in": "0:01:00", "out": "0:21:00", "name": f"N{i}", "link": ""}
    rows = [row(1, "DWI & Traffic", "Plea & sentencing", 8), row(2, "Violence & Weapons", "Plea & sentencing", 9),
            row(3, "Probation & Bond", "Probation violation", 7), row(4, "Theft & Fraud", "Plea & sentencing", 7),
            row(5, "Violence & Weapons", "Jury trial", 9, mins=90), row(6, "Drugs", "Status / setting", 9),
            row(7, "DWI & Traffic", "Plea & sentencing", 10, claim={"style": "court_beacon"}),
            row(8, "Drugs", "Plea & sentencing", 3), row(9, "DWI & Traffic", "Plea & sentencing", 8, date="20261210")]
    got = {sid: r["id"] for r, sid in C.route(rows, lanes)}
    assert got["court_beacon"] == "v_9" and got["justice_served"] == "v_2" and got["overruled"] == "v_3", got
    assert got["trial_tales_v11"] == "v_4" and got["audit_style"] == "v_5", got
    ids = [r["id"] for r, _ in C.route(rows, lanes, quota={k: 5 for k in lanes})]
    assert len(ids) == len(set(ids)) and not {"v_6", "v_7", "v_8"} & set(ids), ids   # a reset / taken / weak case: never
    tmp = Path(tempfile.mkdtemp())
    old = (L.LOCAL, L.token, A.STATE, A.ROOT)
    try:
        L.LOCAL, L.token, A.STATE, A.ROOT = tmp / "lib", (lambda: ""), tmp / "ap.json", tmp
        L.save_stream({"id": "abcdefghijk", "url": "https://www.youtube.com/watch?v=abcdefghijk", "title": "T", "date": "20261210",
                       "cases": [dict(r, claim=None) for r in rows if r["id"] != "v_7"]})
        added = []
        res = A.run({"autopilot": {"channel": "", "backfill_per_run": 0, "make_videos": True}}, add_job=lambda u, st, m, o: added.append((st, m, o)), ui=lambda *a: None)
        assert not res["errors"] or all("record copy" in e for e in res["errors"]), res["errors"]
        assert len(added) == 5 and all(m == "asis" and o["section"] == "0:01:00-0:21:00" and o["autopilot"] for _, m, o in added)
        _, claims = L.load_all()
        assert len(claims) == 5 and {c["style"] for c in claims.values()} == {st for st, _, _ in added}
        again = A.run({"autopilot": {"channel": "", "backfill_per_run": 0, "make_videos": True}}, add_job=lambda *a: added.append(a), ui=lambda *a: None)
        assert not {q["case"] for q in again["queued"]} & set(claims)              # a claimed case is never queued again
        rec = Path(res["record"])
        with zipfile.ZipFile(rec) as z:
            names = z.namelist()
            assert "xl/workbook.xml" in names and len([n for n in names if n.startswith("xl/worksheets/")]) == 5
            cases_xml = z.read("xl/worksheets/sheet4.xml").decode()
            assert "Court Beacon TV" in cases_xml and "v_9" in cases_xml
        assert (tmp / "output" / rec.name).is_file()
        assert A.due({"autopilot": {"enabled": True, "every_hours": 6}}) is False         # it just ran
        assert A.due({"autopilot": {"enabled": False}}) is False
        p = xlsx.write(tmp / "x.xlsx", [("S", ["a", "b"], [[1, "<&>"], ["x", None]])])
        assert zipfile.ZipFile(p).testzip() is None
    finally:
        L.LOCAL, L.token, A.STATE, A.ROOT = old
        shutil.rmtree(tmp, ignore_errors=True)
    lsrc = (ROOT / "ucf" / "library.py").read_text(encoding="utf-8")
    assert "whisper=True" in (ROOT / "ucf" / "autopilot.py").read_text(encoding="utf-8") and "def transcribe(" in lsrc
    assert '"is_upcoming"' in lsrc


def t84_case_types_and_shipped_transcripts():
    """2026-12-14: 59 Judge Boyd livestreams (no YouTube captions) ship as data/transcripts; the library and a run use them
    instead of whisper. Each case gets the OFFENCE category + the HEARING type learned from those streams."""
    import ucf.library as L
    from ucf import brain as B, case_types as CT, transcript as T
    segs = T.bundled("0oG8RyxtKTc")
    assert segs and len(segs) > 1000 and T.bundled_info("0oG8RyxtKTc")["channel"] == "Judge Stephanie Boyd"
    assert len(list(T.BUNDLED.glob("*.json.gz"))) >= 104 and T.bundled("nonexistent") is None
    gold = json.loads((ROOT / "tests" / "data" / "boyd_case_labels.json").read_text(encoding="utf-8"))["cases"]
    cache, ok_c, ok_h = {}, 0, 0
    for g in gold:                       # 247 cases read by hand: the rules must stay at least this right
        t = T.text_in(cache.setdefault(g["stream"], T.bundled(g["stream"])), g["in"] - 1, g["out"] + 1)
        ok_c += CT.category(t) == g["category"]
        ok_h += CT.hearing(t) == g["hearing"]
    assert len(gold) >= 240 and ok_c / len(gold) >= 0.85 and ok_h / len(gold) >= 0.85, (ok_c, ok_h, len(gold))
    plea = ("State versus John Doe. Did you review the application for deferred adjudication? You're charged with "
            "possession of a controlled substance. You can't possess a firearm. You have the right to appeal.")
    assert CT.category(plea) == "Drugs" and CT.hearing(plea) == "Plea & sentencing"
    pv = "The state filed a motion to revoke. He was on probation for driving while intoxicated third. Plea of true."
    assert CT.category(pv) == "DWI & Traffic" and CT.hearing(pv) == "Probation violation"
    assert CT.category("we will reset this for discovery") == CT.FALLBACK_CATEGORY
    assert CT.hearing("reset for discovery, continuance granted") == "Status / setting"
    assert CT.pick_hearing("drug court") == "Drug court" and CT.pick_hearing("x", pv) == "Probation violation"
    tmp = Path(tempfile.mkdtemp())
    old = (L.LOCAL, L.token, B.stream_and_save)
    try:
        L.LOCAL = tmp / "lib"
        L.token = lambda: ""
        B.stream_and_save = lambda *a, **k: json.dumps({"cases": [
            {"name": "A", "charge": "", "category": "Probation & Bond", "hearing": "probation violation",
             "in": "0:00:00", "out": "0:05:00", "score": 7, "story": "x"},
            {"name": "B", "charge": "theft of property", "category": "??", "in": "0:06:00", "out": "0:09:00"}]})
        sg = [{"start": 10, "end": 20, "text": pv}, {"start": 400, "end": 410, "text": "reset"}]
        cases = L.find_cases(["0:00:10 x"], {"brain": "mock"}, segs=sg)
        assert [(c["category"], c["hearing"]) for c in cases] == [("DWI & Traffic", "Probation violation"),
                                                                ("Theft & Fraud", "Status / setting")], cases
        assert "hearing" in L.PROMPT and "{hears}" in L.PROMPT
    finally:
        L.LOCAL, L.token, B.stream_and_save = old
        shutil.rmtree(tmp, ignore_errors=True)
    src = (ROOT / "run_stream.py").read_text(encoding="utf-8")
    assert "transcript.bundled(_vid)" in src and "shipped transcript" in src
    lsrc = (ROOT / "ucf" / "library.py").read_text(encoding="utf-8")
    assert "transcript.bundled(vid)" in lsrc


def t83_v11_docket_repairs():
    """Boyd docket 0oG8RyxtKTc (report #9, 2026-12-14): 12 errors after the brain - chapters in stream order while the
    video plays cases in category order, a round IN without the call-out, ruling / thumbnail window left outside a
    cleaned case, 3-word context overlays, a 3:57 "60 min" video, the time the cleaning freed unclassified."""
    from ucf import v11 as V
    cfg = {"pack": "trial_tales_v11", "_judge": "boyd", "runtime_min": 3000, "runtime_max": 4200}
    segs = [{"start": 1490.0, "end": 1494.0, "text": "the court is calling 2024 CR 1234, State of Texas versus Gonzalez"},
            {"start": 2350.0, "end": 2354.0, "text": "I sentence you to three years in prison"},
            {"start": 600.0, "end": 604.0, "text": "you are sentenced to seven years"}]
    cases = [{"id": 1, "status": "used", "in": "0:01:38", "out": "0:10:44", "ruling_tc": "0:10:00"},
             {"id": 2, "status": "used", "in": "0:25:00", "out": "0:39:57", "ruling_tc": "0:50:00"},
             {"id": 3, "status": "used", "in": "1:26:39", "out": "1:30:36", "ruling_tc": "1:30:00"}]
    v1 = {"n": 1, "case_ids": [2, 1], "chapters": [{"tc": "0:01:38", "label": "a"}, {"tc": "0:05:00", "label": "b"},
                                                    {"tc": "0:26:00", "label": "c"}, {"tc": "0:30:00", "label": "d"}],
          "thumbnail": {"text": "7 YEARS", "window_in": "2:10:00", "window_out": "2:10:08"},
          "overlays": [{"tc": "0:30:10", "kind": "fact", "text": "Three word overlay"}], "vo1": {"text": "x"}}
    v2 = {"n": 2, "case_ids": [3], "vo1": {"text": "Setup for the short case."}, "chapters": [{"tc": "1:27:00", "label": "e"}]}
    plan = {"cases": cases, "videos": [v1, v2], "gaps": []}
    notes = V.last_resort(plan, segs, cfg)
    assert cases[1]["in"] == "0:24:49" and any("call-out" in n for n in notes), (cases[1]["in"], notes)
    assert v1["overlays"] == [], "a 3-word context overlay is dropped"
    notes = V.post_clean(plan, 10321.0, segs, cfg)
    assert cases[1]["ruling_tc"] == "0:39:10", cases[1]["ruling_tc"]
    assert len(plan["videos"]) == 1 and v1["case_ids"] == [2, 1, 3] and v1["bridges"][-1]["after_case_id"] == 1, notes
    assert any(g["in"] == "0:10:44" for g in plan["gaps"]), plan["gaps"]
    by = {c["id"]: c for c in cases}
    V.fix_video(v1, [by[i] for i in v1["case_ids"]], segs, cfg)
    order = [ch["tc"] for ch in v1["chapters"]]
    assert order[0] == "0:24:49" and order.index("0:30:00") < order.index("0:01:38") < order.index("1:27:00"), order
    assert V._sec(v1["thumbnail"]["window_in"]) >= V._sec(by[2]["in"]), v1["thumbnail"]
    # report #11: after the snap the case's phases and a chapter sat before its new IN; a merged case had no chapter
    c2 = {"id": 2, "status": "used", "in": "0:26:46", "out": "0:41:13", "ruling_tc": "0:40:00",
          "phases": [{"phase": "call", "tc": "0:25:00"}, {"phase": "plea_or_admonish", "tc": "0:25:38"},
                     {"phase": "ruling", "tc": "0:40:00"}]}
    c7 = {"id": 7, "status": "used", "in": "2:16:48", "out": "2:22:07", "ruling_tc": "2:21:00", "charge": "assault"}
    p2 = {"cases": [c2, c7], "videos": []}
    V.clamp_phases(p2, [])
    assert [ph["tc"] for ph in c2["phases"]] == ["0:26:46", "0:26:46", "0:40:00"], c2["phases"]
    vv = {"n": 2, "case_ids": [2, 7], "chapters": [{"tc": "0:25:00", "label": "x"}, {"tc": "0:30:00", "label": "y"}]}
    V.fix_video(vv, [c2, c7], [], cfg)
    tcs = [ch["tc"] for ch in vv["chapters"]]
    assert tcs[0] == "0:26:46" and "2:16:48" in tcs and "0:25:00" not in tcs, tcs


def t82_courtroom_camera_not_a_grid():
    """Findley jury trial 2026-12-11: a full courtroom camera frame scored as a 4-tile Zoom grid (that template covers the
    whole frame), the render blew up its top-left quarter - floor and ceiling, nobody in frame. 4-up needs tile seams now."""
    import numpy as np
    from ucf import ov_layout as L
    rng = np.random.default_rng(7)
    yy, xx = np.mgrid[0:720, 0:1280]
    cam = np.stack([60 + 60 * np.sin(xx / 200) + 40 * yy / 720, 70 + 50 * np.cos(yy / 150), 80 + 30 * np.sin((xx + yy) / 300)], -1)
    cam = np.clip(cam + rng.normal(0, 6, cam.shape), 0, 255).astype(np.uint8)
    assert L.classify(cam)[1] == "1", L.classify(cam)
    g = np.zeros((720, 1280, 3), np.uint8)
    for i, (x, y) in enumerate([(0, 0), (640, 0), (0, 360), (640, 360)]):
        g[y:y + 360, x:x + 640] = np.clip(np.array([(150, 120, 100), (90, 140, 170), (200, 200, 80), (60, 50, 90)][i])
                                          + rng.normal(0, 10, (360, 640, 3)), 0, 255)
    g[:, 637:643] = 5
    g[357:363, :] = 5
    assert L.classify(g)[1] == "4", L.classify(g)
    assert L.CLASSIFY_VERSION in L.sample.__code__.co_names or "CLASSIFY_VERSION" in L.sample.__code__.co_names


def t81_v11_sheet_after_render():
    """Findley 2026-12-11: the 38-min v11 video rendered (1 h), then metadata.txt died on KeyError 'title' - a 60-min v11
    video has 5 "titles" only. The sheet takes slot 1 / the next title; the fix stays out of the render-cache fingerprint."""
    import run_stream as RS
    from ucf import sheets, config
    v = {"n": 1, "case_ids": [1], "chapters": [],
         "titles": [{"slot": i, "text": f"Title {i}", "primary": i == 2} for i in range(1, 6)]}
    RS._sheet_defaults(v)
    assert v["title"] == "Title 2" and v["backup_title"] == "Title 1", (v["title"], v["backup_title"])
    md, _c = sheets.metadata({"cases": [{"id": 1, "in": "0:00:10", "out": "0:10:00", "name": "X"}]}, v, {}, config.load(), "u", chs=[])
    assert "TITLE\nTitle 2" in md
    src = (ROOT / "run_stream.py").read_text(encoding="utf-8")
    assert "metadata.txt skipped" in src, "a sheet error never fails a rendered video"


def t80_v11_broken_leftover_part():
    """Findley 2026-12-11: a part left half-written by a stopped run (no mp4 index) was reused and the render died with
    "cannot read the length of 29_case1_7335.mp4". A broken part is deleted and made again; a good one is kept."""
    import importlib.util, subprocess as _sp, tempfile
    spec = importlib.util.spec_from_file_location("rv11", ROOT / "styles" / "trial_tales_v11" / "engine" / "render_v11.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    with tempfile.TemporaryDirectory() as td:
        good, bad = Path(td) / "good.mp4", Path(td) / "bad.mp4"
        _sp.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1", "-c:v", "libx264",
                 "-movflags", "+faststart", str(good)], check=True)
        data = good.read_bytes()
        mdat = data.find(b"mdat")
        bad.write_bytes(data[:max(2000, len(data) // 2)] if mdat < 0 else data[mdat - 4:])   # no moov: like a killed encode
        assert m.V11Renderer._need(good) is False and good.exists()
        assert m.V11Renderer._need(bad) is True and not bad.exists()
        assert m.V11Renderer._need(Path(td) / "missing.mp4") is True


def t79_local_voice_fallback():
    """Owner 2026-12-11: ai33 refused the key -> "local ai voice laptop par hi". Piper (offline) is a TTS provider, the
    ai33 check before the render switches the run to it instead of stopping, the model URL is right."""
    import subprocess as _sp, tempfile, wave, run_stream as RS
    from unittest import mock
    from ucf import tts as T
    assert T.PIPER_URL.format(lang="en", loc="en_US", name="ryan", q="high", voice="en_US-ryan-high", ext=".onnx") == \
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/high/en_US-ryan-high.onnx"
    cfg = {"ai33_script": "tools/ai33_tts.py", "tts_order": ["ai33", "voicestudio", "say"]}
    with mock.patch.object(_sp, "run", return_value=_sp.CompletedProcess([], 1, "HTTP 401: Unauthorized or not enough credits", "")), \
            mock.patch.object(T, "piper_ok", return_value=True):
        RS._ai33_preflight(cfg, 343)
    assert cfg["tts_order"][:2] == ["piper", "sapi"] and "ai33" not in cfg["tts_order"], cfg["tts_order"]

    class FakeVoice:
        def synthesize_wav(self, text, wf, syn_config=None):
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(22050); wf.writeframes(b"\0\0" * 22050)
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        T._PIPER["voice"] = FakeVoice()
        try:
            out = T._synth_once("A short local voice line.", td, dict(cfg, tts_order=["piper"]))
        finally:
            T._PIPER.pop("voice", None)
        assert out.exists() and 0.9 < T.dur(out) < 1.1, out


def t78_jury_stream_last_resort():
    """Findley jury stream (2026-12-10, v11 mode 60): no call-out in a jury-trial stream, 21 min unclassified, VO 52 words,
    a 2-word call-out and alternative-title faults stopped the render after 3 brain rounds."""
    from ucf import v11 as V, validate as VAL
    segs = [{"start": 5000.0 + i, "end": 5001.0 + i, "text": "the witness may step down"} for i in range(40)]
    plan = {"cases": [{"id": 1, "status": "used", "in": "1:25:25", "out": "2:04:24"}], "videos": []}
    notes = VAL.autofix(plan, segs, {"_jury": True, "_judge": "boyd"})
    assert plan["cases"][0].get("resume") is True and any("jury" in n for n in notes), notes
    plan2 = {"cases": [{"id": 1, "status": "used", "in": "1:25:25", "out": "2:04:24"}], "videos": []}
    VAL.autofix(plan2, segs, {"_judge": "boyd"})
    assert not plan2["cases"][0].get("resume"), "only a JURY stream gets resume by itself"
    cfg = {"pack": "trial_tales_v11", "v11": {}}
    vo1 = ("Sentence one has exactly eight words in it. " * 5 + "This last sentence pushes the setup far past the limit.").strip()
    v = {"n": 1, "vo1": {"text": vo1}, "vo_final": {"text": "Short outro line here for the end of the video today friends ok."},
         "callouts": [{"tc": "1:52:08", "text": "No way"}, {"tc": "1:53:00", "text": "I am not accepting this"}]}
    p = {"cases": plan["cases"], "gaps": [{"in": "0:23:49", "out": "1:25:25", "kind": "NON-CASE", "label": "recess"}], "videos": [v]}
    if not V.on(cfg):
        cfg = {"style": "trial_tales_v11", "pack": "trial_tales_v11"}
    notes = V.last_resort(p, segs, dict(cfg, pack="trial_tales_v11"))
    assert len(v["vo1"]["text"].split()) <= 45 and v["vo1"]["text"].endswith("."), v["vo1"]["text"]
    assert [x["text"] for x in v["callouts"]] == ["I am not accepting this"] and p["_titles_soft"]
    V.classify_holes(p, 2 * 3600 + 6 * 60 + 33, notes)
    assert any(g["in"] == "0:00:00" and g["out"] == "0:23:49" for g in p["gaps"]), p["gaps"]
    E, W = [], []
    V.check_titles({"n": 1, "titles": [{"slot": i, "pattern": "x", "text": "t"} for i in range(1, 6)]}, [{"category": "c"}],
                   None, "Judge Boyd", {"_titles_soft": True}, E, W)
    assert not any("[slot 2]" in e for e in E) and any("[slot 2]" in x for x in W), (E, W)
    import subprocess as _sp, run_stream as RS
    from unittest import mock
    fake = lambda out: mock.patch.object(_sp, "run", return_value=_sp.CompletedProcess([], 1, out, ""))
    with fake('HTTP 401: {"success":false,"message":"Unauthorized or not enough credits"}'):
        try:
            RS._ai33_preflight({"ai33_script": "tools/ai33_tts.py", "voice_local_fallback": False}, 343)
            raise AssertionError("ai33 401 must stop before the render")
        except SystemExit as e:
            assert "menu 4" in str(e) and "credits" in str(e), e
    with fake('{"credits": 50000}'):
        RS._ai33_preflight({"ai33_script": "tools/ai33_tts.py"}, 343)
    from ucf import tts as _T
    c0 = {"ai33_script": "tools/ai33_tts.py", "tts_order": ["ai33", "voicestudio"]}
    with fake('{"credits": 0}'), mock.patch.object(_T, "piper_ok", return_value=True):
        RS._ai33_preflight(c0, 1771)                      # 0 credits -> the local voice, not a stop
    assert c0["tts_order"][0] == "piper" and "ai33" not in c0["tts_order"], c0
    src = (ROOT / "run_stream.py").read_text(encoding="utf-8")
    assert "fixed by the script (last resort)" in src, "a plan saved by an earlier run gets the last resort too"


def t77_key_lookalike_letters():
    """A pasted key with a Cyrillic 'X' (U+0425) crashed the brain call with "'latin-1' codec can't encode character"
    after a 20-minute download (Studio log 2026-12-10). Look-alikes are repaired, a hopeless key gets a plain message."""
    import os
    from ucf import config
    assert config.clean_secret("abc\u0425yz") == ("abcXyz", "fixed")
    assert config.clean_secret("\ufeffabc\u200b") == ("abc", "fixed")
    assert config.clean_secret("plainKEY123") == ("plainKEY123", "")
    os.environ["HL_T77_KEY"] = "ab\u6c49"
    try:
        config.api_key("HL_T77_KEY", "t.env")
        raise AssertionError("a key with a CJK letter must stop with a message")
    except RuntimeError as e:
        assert "wrong character" in str(e) and "menu 4" in str(e)
    finally:
        os.environ.pop("HL_T77_KEY", None)
    src = (ROOT / "run_stream.py").read_text(encoding="utf-8")
    assert "config.api_key(_kp[" in src, "the brain key is checked before the download"


def t76_trial_tales_v11():
    """Trial Tales v11 (owner spec Dec 9 2026): new style pack next to the old one - scoring, skip list, same-category joins,
    cleaning (outcome + 2.5 s, dead air), callout trimming, hook before the outcome, v11 title rules, prompt modules."""
    from ucf import v11 as V, timeline as TL, config, brain as B, judge_neutral as JN
    from ucf.timeutil import fmt_tc
    assert {"trial_tales", "trial_tales_v11"} <= set(config.style_list()), "the old Trial Tales stays, v11 is added"
    old = json.loads((ROOT / "styles" / "trial_tales" / "style.json").read_text(encoding="utf-8"))
    assert old.get("renderer") == "tt" and "pack" not in (old.get("config") or {})
    cfg = config.load(style="trial_tales_v11")
    assert V.on(cfg) and not V.on(config.load(style="trial_tales"))
    assert cfg["intro_seconds_tt"] == 3.0 and Path(ROOT / cfg["channel_intro_file"]).exists()
    from ucf import tts
    assert abs(tts.dur(ROOT / cfg["channel_intro_file"]) - 3.0) < 0.05, "logo sting is 3 s"
    # prompt modules: v11 titles / scoring replace the shared v10 ones
    p = B.build_prompt({"source_file": "x.mp4", "stream_length": "1:00:00", "channel_name": "Trial Tales", "judge_name": "Judge Boyd"},
                       "", [], [], dict(cfg, mode="all"))
    assert "TRIAL TALES v11" in p and "v11 TITLES" in p and "FIVE DIFFERENT STYLES" not in p and "VIRALITY. For every" not in p
    # score + skip list
    sig = {k: 2 for k in V.SIGNALS}
    assert V.score({"category": "harsh_sentence", "signals": sig})[0] == 15
    assert V.score({"category": "caught_lying", "signals": sig})[0] == 13
    segs = [{"start": 10.0, "end": 14.0, "text": "This is a case of sexual assault of a child"}]
    assert "child" in V.skip_reason({"in": "0:00:05", "out": "0:00:30"}, segs)
    assert V.skip_reason({"in": "0:00:05", "out": "0:00:30"}, [{"start": 10.0, "text": "my child needs me"}]) == ""
    # finalize: 14+ solo leads, short same-category cases joined, under 7 skipped, categories alternated
    def case(i, a, b, cat, sc, out_ok=3):
        g = {k: 0 for k in V.SIGNALS}
        g["clear_outcome"] = out_ok
        rem = sc - out_ok - V.PRIORITY_POINTS[V.CATEGORIES[cat]]
        for k in V.SIGNALS:
            if k != "clear_outcome":
                g[k] = min(3, max(0, rem))
                rem -= g[k]
        return {"id": i, "name": f"N{i}", "in": fmt_tc(a), "out": fmt_tc(b), "status": "used", "category": cat, "signals": g}
    pl = {"cases": [case(1, 0, 900, "harsh_sentence", 13), case(2, 1000, 1300, "probation_dwi", 10),
                    case(3, 1400, 1700, "probation_dwi", 11), case(4, 1800, 2700, "harsh_sentence", 12),
                    case(5, 2800, 3700, "attitude_outburst", 12), case(6, 3800, 4000, "caught_lying", 6)]}
    units = V.finalize(pl, dict(cfg, min_case_minutes=8), [], None, lambda *m: None)
    ids = [[c["id"] for c in u] for u in units]
    assert [3, 2] in ids and [6] not in ids, ids
    cats = [u[0]["category"] for u in units]
    assert all(a != b for a, b in zip(cats, cats[1:])), cats
    assert next(c for c in pl["cases"] if c["id"] == 6)["status"] == "skipped"
    # cleaning: ends 2.5 s after the LAST outcome line, dead air cut, cuts honoured by the timeline
    import numpy as np
    env = np.full(3000, -25.0, dtype="float32")
    env[400:470] = -70.0                                  # 7 s of silence at 40-47 s
    segs = [{"start": t, "end": t + 3, "text": "words here"} for t in range(10, 40, 4)] + \
           [{"start": t, "end": t + 3, "text": "more words"} for t in range(47, 120, 4)] + \
           [{"start": 120.0, "end": 124.0, "text": "I sentence you to five years in the Texas Department"},
            {"start": 140.0, "end": 143.0, "text": "next please"}]
    c = {"id": 9, "name": "X", "in": "0:00:10", "out": "0:02:30", "ruling_tc": "0:02:00", "status": "used"}
    V.clean_case(c, segs, env, cfg)
    assert abs(parse_tc(c["out"]) - 126.5) <= 1.0, c["out"]
    assert any(40 <= x <= 41 and 46 <= y <= 47 for x, y in c["_cuts"]), c["_cuts"]
    assert TL.case_len(c) < parse_tc(c["out"]) - 10 - 5
    # callout text: the words said, 3-7, verb + number kept
    assert V.trim_phrase("Judge: I am not accepting this plea") == ("NOT ACCEPTING THIS PLEA", "NOT")
    assert V.trim_phrase("This is your fourth violation.")[1] == "FOURTH"
    # hook ends before the outcome
    hs = [{"start": float(t), "end": t + 3.0, "text": txt} for t, txt in
          ((20, "calling CR2469"), (60, "You failed to report four times"), (70, "I am not accepting this plea"),
           (90, "I sentence you to five years in prison"))]
    h = V.hook_select({"in": "0:00:20", "out": "0:01:40", "ruling_tc": "0:01:30", "result": {"sentence": "five years prison"}}, hs, None, cfg)
    assert h and h[1] <= 90 - 0.3 and 10 <= h[1] - h[0] <= 15, h
    # v11 titles: banned phrase, slot rules, 55-80 characters
    vt = {"n": 1, "titles": [{"slot": 1, "pattern": "refuses", "text": "He Asked for Probation a Fourth Time — Judge Boyd REFUSES It"},
                             {"slot": 2, "pattern": "bigger_problem", "text": "He Missed Every Meeting — Judge Boyd Saw a Bigger Problem Here"},
                             {"slot": 3, "pattern": "thought_twist", "text": "He Thought One More Excuse Would Work — Judge Boyd Had the File"},
                             {"slot": 4, "pattern": "probation_count", "text": "Four Violations on Probation — and Still He Asked for Mercy Again"},
                             {"slot": 5, "pattern": "one_moment", "text": "One Question Ended His Last Chance at Staying Out of Prison"}]}
    E, W_ = [], []
    V.check_titles(vt, [{"category": "harsh_sentence", "name": "Marcus Hale"}], None, "Judge Stephanie Boyd", cfg, E, W_)
    assert any("Last Chance" in e for e in E) and len(E) == 1, E
    # judge name: the v11 setup voice may name the judge, the rest stays neutral
    pl2 = {"videos": [{"vo1": {"text": "He stands before Judge Boyd today."}, "vo_final": {"text": "Judge Boyd ended it."}}], "cases": []}
    JN.neutralize(pl2, JN.judge_names("Judge Boyd"), keep_setup=True)
    assert "Judge Boyd" in pl2["videos"][0]["vo1"]["text"] and "Judge Boyd" not in pl2["videos"][0]["vo_final"]["text"]
    src = (ROOT / "styles" / "trial_tales_v11" / "engine" / "render_v11.py").read_text(encoding="utf-8")
    assert "export_width" in src and "split" in src and "_join_limited" in src
    assert (ROOT / "tests" / "v11_smoke.py").exists()
    return "v11 pack beside the old one: 0-21 score, skip list, same-category joins, outcome + 2.5 s, dead air, callouts, hook, titles"


def t75_judge_call_outs():
    """2026-12-08 owner: every judge calls a case in their own words (LOCKED per judge); Studio has a Judge drop-down."""
    from ucf import judges as J, validate as VAL, scan, brain as B
    from ucf.runspec import build_run_command
    assert [k for k, _ in J.choices()] == ["auto", "boyd", "west", "odonnell", "culotta"]
    assert J.resolve("culotta", "anything")[0] == "culotta"
    assert J.resolve("auto", "Judge Raquel West's Personal Meeting Room") == ("west", "stream title")
    assert J.resolve("", "Judge Vincent A. Culotta livestream")[0] == "culotta"
    assert J.resolve("auto", "/JUDGE STEPHANIE BOYD/ 187TH DISTRICT COURT")[0] == "boyd"
    assert J.resolve("auto", "Some other court")[0] is None
    # each judge's own example line is a call-out for that judge
    lines = {"west": "cause numbers 25 DCCR 1448 and 1449", "odonnell": "All right, we're here on Stephanie Dole's 26 316 245 violation",
             "culotta": "state of Ohio versus Michael P. McCarthy. This is case 25CR 1246.",
             "boyd": "the court is calling cause number 2024CR2469"}
    for k, line in lines.items():
        cfg = {"_judge": k}
        assert J.start_re(cfg).search(line), (k, line)
        assert VAL.is_callout(line, cfg), (k, line)
    assert not VAL.is_callout("the court finds you guilty and sentences you to 3 years", {"_judge": "culotta"})
    assert VAL.is_callout("The court is calling cause number 2023CR1234, State of Texas versus Smith", {"_judge": "boyd"})
    assert not VAL.is_callout("In cause number 3 how do you plead", {"_judge": "boyd"})          # Boyd: the original rule
    # scan finds Culotta's call-outs (the built-in markers alone found 1 in a 1:38 stream)
    segs = [{"start": 10.0 + 300 * i, "end": 14.0 + 300 * i, "text": f"State of Ohio versus Person {i}. This is case 25CR 12{i}0."}
            for i in range(4)]
    n_plain = len(scan.report(segs, 1500)["clusters"])
    n_judge = len(scan.report(segs, 1500, extra=J.scan_markers({"_judge": "culotta"}))["clusters"])
    assert n_judge == 4 and n_judge > n_plain, (n_plain, n_judge)
    # the brain gets this court's call-out word for word
    r = J.prompt_rule({"_judge": "culotta"})
    assert "State of Ohio versus Michael P. McCarthy" in r and "LOCKED" in r
    assert "Judge Raquel West" in J.prompt_rule({})
    assert "prompt_rule" in (ROOT / "ucf" / "brain.py").read_text(encoding="utf-8")
    # tags / credit / on-screen lines: never Judge Boyd's court on another judge's video
    cfg = {"_judge": "culotta", "base_tags": ["justice served", "judge boyd", "187th district court", "bexar county", "court"],
           "source_credit": "Source footage: public proceedings of the 187th District Court, Bexar County, Texas ({source_url})"}
    assert J.retarget_meta(cfg) == 3
    assert "judge culotta" in cfg["base_tags"] and not any("boyd" in t or "bexar" in t for t in cfg["base_tags"]), cfg
    assert "Bexar" not in cfg["source_credit"] and "{source_url}" in cfg["source_credit"]
    boyd = {"_judge": "boyd", "base_tags": ["judge boyd"]}
    assert J.retarget_meta(boyd) == 0 and boyd["base_tags"] == ["judge boyd"]
    assert J.place_line({"_judge": "culotta"}) == "Judge Vincent A. Culotta · Ohio"
    assert J.place_line({"_judge": "boyd"}) == "187th District Court · Bexar County"
    assert J.state({"_judge": "west"}) == "" and J.state({"_judge": "boyd"}) == "Texas"
    for f in ("ucf/render_ov.py", "styles/justice_served/engine/render_js.py"):
        assert "court_ticker" in (ROOT / f).read_text(encoding="utf-8"), f
    # Studio -> run command
    cmd = build_run_command("py", "https://youtu.be/x", "justice_served", "all", {"judge": "west"})
    assert cmd[cmd.index("--judge") + 1] == "west"
    assert "--judge" not in build_run_command("py", "https://youtu.be/x", "justice_served", "all", {"judge": "auto"})
    js = (ROOT / "tools" / "studio" / "static" / "app.js").read_text(encoding="utf-8")
    assert "/api/judges" in js and "judge: nr.judge" in js
    assert '"/api/judges"' in (ROOT / "tools" / "studio" / "server.py").read_text(encoding="utf-8")
    return "4 judges, each call-out locked: scan + brain + validator + Studio drop-down; Boyd's tags / court never on others"


def t74_four_logs_2026_12_08():
    """The 4 failed runs of 2026-12-08: internet drop during download (9z80cTLOxHY), a broken 0:14-of-3:32 copy (h45EbiMwcCI),
    captions stopping at 1:44 of 4:05 (A6JHZw-Pqbk), a court that never says 'calling' + OUT past the stream end + the run
    ending on the LAST broken reply instead of the best plan (epg3Y1F6BWQ)."""
    import time as _t
    from ucf import download as D, transcript as T, mode_all as M, validate as VAL, brain as B
    tmp = Path(tempfile.mkdtemp())
    real_run, real_sleep, real_online, real_pe = subprocess.run, _t.sleep, D.online, D.picture_end
    real_desc, real_worse = D.describe, D.worse_than_available
    try:
        _t.sleep = lambda s: None
        D.describe, D.worse_than_available = (lambda p: ("source: test", True)), (lambda *a, **k: "")
        # 1) internet drops: wait for it, then the SAME way again (no try spent)
        work, seen, net = tmp / "n", [], iter([False, False, True, True, True])
        work.mkdir()
        D.online = lambda *a, **k: next(net)

        def fake(cmd, *a, **k):
            if "--help" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            seen.append(" ".join(map(str, cmd)))
            if len(seen) == 2:
                (work / "source.mp4").write_bytes(b"0" * 11_000_000)
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
        D._HELP.clear()
        subprocess.run = fake
        out = D.fetch_video("https://youtu.be/x", "x", work, {"max_height": 1080, "yt_dlp_extra_args": ["--cfgclient"]}, {})
        assert out.exists() and len(seen) == 2 and "--cfgclient" in seen[1], seen
        # still offline after the wait -> a clear "no internet" error, not "only 360p"
        D.online = lambda *a, **k: False
        work2 = tmp / "n2"
        work2.mkdir()
        subprocess.run = lambda cmd, *a, **k: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
        try:
            D.fetch_video("https://youtu.be/x", "x", work2, {"net_wait_minutes": 0}, {})
            raise AssertionError("must stop")
        except RuntimeError as e:
            assert "no internet" in str(e) and "360p" not in str(e), str(e)
        # 2) a broken copy (picture ends at 0:14 of 3:32) is kept aside and the next way is tried
        D.online = lambda *a, **k: True
        work3, n = tmp / "b", [0]
        work3.mkdir()

        def fake3(cmd, *a, **k):
            if "--help" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            n[0] += 1
            (work3 / "source.mp4").write_bytes(str(n[0]).encode() * 11_000_000)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        D.picture_end = lambda p: 863.0 if Path(p).read_bytes()[:1] == b"1" else 12750.0
        subprocess.run = fake3
        out = D.fetch_video("https://youtu.be/x", "x", work3, {}, {"duration": 12759})
        assert n[0] == 2 and out.read_bytes()[:1] == b"2" and not (work3 / "source_short.mp4").exists(), n
        src = (ROOT / "run_stream.py").read_text(encoding="utf-8")
        assert "source_broken.mp4" in src and "fill_tail" in src
    finally:
        subprocess.run, _t.sleep, D.online, D.picture_end = real_run, real_sleep, real_online, real_pe
        D.describe, D.worse_than_available = real_desc, real_worse
    try:
        # 3) captions stop long before the stream ends: the sound after them is checked / transcribed
        real_gap, T.TAIL_GAP = T.TAIL_GAP, 5
        tone, quiet = tmp / "tone.m4a", tmp / "quiet.m4a"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=20", str(tone)], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "20", str(quiet)], check=True)
        segs = [{"start": 0.0, "end": 5.0, "text": "calling the case"}]
        got, note = T.fill_tail(segs, tone, 20, whisper=lambda w, m, threads=None, ui=None: [{"start": 6.0, "end": 8.0, "text": "later"}])
        assert len(got) == 2 and got[1]["start"] == 6.0 and "added" in note, (got, note)
        got, note = T.fill_tail(segs, quiet, 20, whisper=lambda *a, **k: 1 / 0)
        assert got == segs and "silent" in note, note
        assert T.fill_tail(segs, tone, 8)[1] == ""                        # ends close to the stream end: nothing to do
    finally:
        T.TAIL_GAP = real_gap
    # 4) after an EMPTY reply the next round gets the full max_tokens (the 8000 cap cut the real inventory off)
    real_sas, real_val = B.stream_and_save, M.VAL.validate
    caps, replies = [], iter(['{"cases": [], "gaps": []}', '{"cases": [{"id": 1, "name": "A", "in": "0:01:00", "out": "0:20:00", "status": "used"}], "gaps": []}'])
    try:
        B.stream_and_save = lambda msgs, cfg, *a, **k: caps.append(cfg["max_tokens"]) or next(replies)
        M.VAL.validate = lambda *a, **k: ([], [])
        plan, errs = M._pass_a_once({"brain": "hive", "max_tokens": 64000, "max_repair_rounds": 2}, "p", 4000, [], lambda *a: None, None, soft=True)
        assert not errs and len(plan["cases"]) == 1 and caps == [64000, 64000], (caps, errs)
        # 5) OUT past the end of the stream -> clamped by the script
        M.VAL.validate = lambda p, *a, **k: ([f"case {c['id']} (x): range outside" for c in p["cases"] if parse_tc(c["out"]) > 5941], [])
        plan, errs = M._autofix({"cases": [{"id": 4, "name": "L", "in": "1:14:04", "out": "1:39:14", "status": "used"}]},
                                ["case 4 (x): range outside"], 5936, [], {}, lambda *a: None)
        assert not errs and plan["cases"][0]["out"] == "1:38:56", plan
    finally:
        B.stream_and_save, M.VAL.validate = real_sas, real_val
    # 6) the best attempt wins over a last broken reply
    real_once = M._pass_a_once
    res = iter([({"cases": [{"id": 1}]}, ["coverage: 0:10:00-0:20:00 is not covered"]), (None, ["Pass A: not valid JSON (x)"])])
    try:
        M._pass_a_once = lambda *a, **k: next(res)
        plan, errs = M._pass_a_loop({"brain": "hive", "brain_attempts": 2}, "p", 4000, [], lambda *a: None, None)
        assert plan == {"cases": [{"id": 1}]} and "coverage" in errs[0], (plan, errs)
    finally:
        M._pass_a_once = real_once
    # 7) a court that never says "calling CR####": a missing call-out at IN is a warning, not a blocking error
    assert VAL._IN_CALL.search("State of Ohio versus Ronald Seyckow") and VAL._IN_CALL.search("we're on the record in case number 24")
    assert not VAL.calls_cases([{"text": "good morning"}, {"text": "calling CR2469"}], 4)
    assert VAL.calls_cases([{"text": "calling CR2469"}, {"text": "now calling CR2470"}, {"text": "calling 2471"}], 4)
    shutil.rmtree(tmp, ignore_errors=True)
    # 2026-12-10 HP Victus: an old yt-dlp on PATH was used instead of H Labs' own -> this Python's yt_dlp always wins
    D._OWN.clear()
    if D._own_ytdlp():
        assert D._cmd({})[:3] == [sys.executable, "-m", "yt_dlp"], D._cmd({})[:3]
    return "no-internet wait + clear error, broken copy re-downloaded, caption tail transcribed, full round after empty, OUT clamped, best plan kept, C-04 for non-calling courts"


def t73_subscribe_kinds_per_look():
    """2026-12-06 HZWINDFWMN0: the Overruled 'comment below' pill (2026-12-02) was scheduled in every look built on the OV
    renderer; Justice Served / Court Beacon have no such graphic -> every video failed with KeyError 'comment'. Each look may
    only get the reminder kinds its own graphics map draws."""
    import importlib.util
    import re
    from ucf import render_ov as RO
    for name, path, cls, gfx in (("js", "styles/justice_served/engine/render_js.py", "JSRenderer", "JG"),
                                 ("cb", "styles/court_beacon/engine/render_cb.py", "CBRenderer", "CG")):
        sp = importlib.util.spec_from_file_location("t73_" + name, ROOT / path)
        m = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(m)
        C = getattr(m, cls)
        kinds = {k for k, _, _ in C.schedule_subs(C.__new__(C), [(0, 1800), (1800, 3000)], 3100, [])}
        src = (ROOT / path).read_text(encoding="utf-8")
        drawn = set(re.findall(r'"(\w+)": ' + gfx + r'\.', src))
        assert kinds <= drawn, (name, kinds, drawn)
    ov = {k for k, _, _ in RO.OVRenderer.schedule_subs(RO.OVRenderer.__new__(RO.OVRenderer), [(0, 1800)], 1900, [])}
    assert "comment" in ov and "pill" in ov, ov
    return "Justice Served + Court Beacon: only kinds they can draw; Overruled keeps subscribe + comment"


def t72_audit_fixes():
    """2026-12-05 A-Z audit: each line is a bug found by reading the code (not yet seen in a run, or seen once)."""
    import importlib
    from ucf import local_src, transcript as T, validate_v10 as V10, sheets, timeutil, library as L
    rs = importlib.import_module("run_stream")
    # local files: "...Meeting Room 6" / "...Room 7" shared one work folder (cut at 40 characters)
    a = local_src.stream_id("Judge Raquel West's Personal Meeting Room 6.mp4")
    b = local_src.stream_id("Judge Raquel West's Personal Meeting Room 7.mp4")
    assert a != b and local_src.stream_id("short.mp4") == "local_short", (a, b)
    # judge from the stream title (every stream was planned as "Judge Boyd")
    assert rs.judge_from_title("TUE., DEC 1, 2026/JUDGE STEPHANIE BOYD/187TH DISTRICT COURT") == "Judge Stephanie Boyd"
    assert rs.judge_from_title("Judge Raquel West's Personal Meeting Room 6") == "Judge Raquel West"
    assert rs.judge_from_title("118 Missed Calls - Judge RIPS Her Apart") == ""
    # SRT cue numbers / WebVTT without hours / upper-case extension
    tmp = Path(tempfile.mkdtemp())
    try:
        (tmp / "a.SRT").write_text("\ufeff1\n00:00:01,500 --> 00:00:03,000\nhello there\n\n2\n00:00:04,000 --> 00:00:05,000\n47\n",
                                   encoding="utf-8")
        (tmp / "b.vtt").write_text("WEBVTT\n\n01:02.500 --> 01:05.000\nno hours\n", encoding="utf-8")
        sa, sb = T.load_any(tmp / "a.SRT"), T.load_any(tmp / "b.vtt")
        assert [x["text"] for x in sa] == ["hello there", "47"] and sb[0]["start"] == 62.5, (sa, sb)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # spoken numbers with "and"
    assert 118 in V10.extract_numbers("a hundred and eighteen times")
    # ffmpeg concat list with ' in the path
    assert timeutil.concat_line("/x/O'Brien/a.mp4").endswith("O'\\''Brien/a.mp4'\n")
    assert timeutil.safe_slug("José Núñez", 24) == "Jose_Nunez"
    # chapters: a video without "chapters" no longer crashes the metadata step
    assert sheets.chapters({"case_ids": [1]}, {}, {}) == []
    # library: every stream listed (the contents API stopped at 1,000), "8/10" scores
    real = L._api
    L._api = lambda m, p, b=None, tok=None: (200, {"tree": [{"path": f"streams/s{i}.json", "type": "blob", "sha": str(i)}
                                                            for i in range(1700)]})
    try:
        assert len(L._list_dir("streams")) == 1700
    finally:
        L._api = real
    assert L._score("8/10") == 8 and L._score(None) == 5
    # Studio: "NOTHING TO MAKE" behind the time stamp is "nothing", not "done"
    src = (ROOT / "tools" / "studio" / "server.py").read_text(encoding="utf-8")
    assert 'NOTHING TO MAKE", x)' in src and "one broken job must never stop the queue thread" in src
    # boundary: the drift reset keeps the ruling floor
    bsrc = (ROOT / "ucf" / "boundary.py").read_text(encoding="utf-8")
    assert "except for the ruling floor" in bsrc
    return "work folders unique, judge from title, SRT/VTT, numbers, concat quotes, chapters, 1,700 library streams, Studio status"


def t71_empty_inventory_asked_again():
    """2026-12-05 ZWZ10lo41_Y: Hive answered a 1:10 docket with no cases; the hole filler marked the whole stream NON-CASE and
    the run ended 'NOTHING TO MAKE'. An empty list is now a stub (asked again); a hole over half the stream is never filled.
    The download fetches 10 MB pieces (YouTube slowed one long connection to 250 KB/s: 35 min for 70 min of video)."""
    from ucf import mode_all as M, download as D
    assert M._empty_inventory({"cases": [], "gaps": []}, 4211, {}) is True
    assert M._empty_inventory({"cases": [{"id": 1}]}, 4211, {}) is False
    assert M._empty_inventory({"cases": []}, 600, {}) is False and M._empty_inventory({"cases": []}, 4211, {"_asis": True}) is False
    real = M.VAL.validate
    M.VAL.validate = lambda p, *a, **k: ((["coverage: 0:00:00-1:10:11 is not covered"] if not p.get("gaps") else []), [])
    try:
        plan, errs = M._autofix({"cases": []}, ["coverage: 0:00:00-1:10:11 is not covered"], 4211, [], {}, lambda *a: None)
    finally:
        M.VAL.validate = real
    assert errs and not plan.get("gaps"), (plan, errs)              # NOT filled: the brain must answer
    assert "--http-chunk-size" in D.SPEED and "-N" in D.SPEED
    src = (ROOT / "ucf" / "download.py").read_text(encoding="utf-8")
    assert src.count("+ SPEED +") == 2, "full + section downloads both use the speed options"
    return "empty case list asked again, whole-stream hole not filled, 10 MB download pieces"


def t70_own_file_sound_and_chapters():
    """2026-12-05 (own files, Justice Served): (1) a 2 h 46 m AV1 file -> whisper heard nothing in 3 s; ffmpeg now hands whisper
    a 16 kHz WAV (all sound tracks mixed) and a file without sound says so. (2) a 30 min plan with 0 chapters + titles saying
    'Judge Boyd' + a thumbnail word from the title stopped the video; the script adds the chapters + full judge name."""
    import copy
    from ucf import transcript as T, validate as VAL
    tmp = Path(tempfile.mkdtemp())
    try:
        mute, two = tmp / "mute.mp4", tmp / "two.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x120:d=3", "-c:v", "libx264", str(mute)],
                       check=True, stdin=subprocess.DEVNULL)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x120:d=3", "-f", "lavfi", "-i",
                        "anullsrc=r=48000", "-f", "lavfi", "-i", "sine=f=300:d=3", "-map", "0", "-map", "1", "-map", "2", "-t", "3",
                        "-c:v", "libx264", "-c:a", "aac", str(two)], check=True, stdin=subprocess.DEVNULL)
        assert T.audio_streams(mute) == [] and len(T.audio_streams(two)) == 2
        try:
            T.prepare_audio(mute, tmp, ui=lambda *a: None)
            raise AssertionError("a file without sound must stop")
        except RuntimeError as e:
            assert "NO sound track" in str(e), e
        wav = T.prepare_audio(two, tmp, ui=lambda *a: None)
        assert wav.suffix == ".wav" and T.peak_db(wav) > -40, T.peak_db(wav)      # the silent 1st track did not hide the 2nd
        assert T.prepare_audio(tmp / "nope.mp4", tmp, ui=lambda *a: None) == tmp / "nope.mp4"   # unreadable -> whisper tries itself
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    plan = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
    segs, cfg = _load_segs(), _test_cfg()
    p = copy.deepcopy(plan)
    for v in p["videos"]:
        v.pop("chapters")
    e0, _ = VAL.validate(p, STREAM_LEN, segs, cfg)
    assert any("V-04" in e for e in e0), e0
    VAL.autofix(p, segs, cfg)
    e1, _ = VAL.validate(p, STREAM_LEN, segs, cfg)
    assert not e1, e1
    chs = p["videos"][0]["chapters"]
    assert len(chs) >= 5 and len({c["tc"] for c in chs}) == len(chs) and all(len(c["label"]) <= 60 for c in chs), chs
    v = {"titles": [{"text": "She Called Him 118 Times — Judge Boyd SLAMS Her With Prison"}]}
    assert VAL.fix_title_judge(v, "Judge Stephanie Boyd") == 1 and "Judge Stephanie Boyd SLAMS" in v["titles"][0]["text"]
    hard, soft = VAL.bundle_soft(["video 1: thumbnail text '\"47 TIMES\"' repeats the title - it must ADD information",
                                  "video 1: V-04 chapters must be 5-8, got 0"])
    assert len(soft) == 1 and len(hard) == 1, (hard, soft)
    return f"no-sound file stopped, 2 tracks mixed to WAV, {len(chs)} chapters made, judge name fixed"


def t69_empty_transcript_never_planned():
    """2026-12-04 (own file, Justice Served): an empty transcript saved by an earlier run was reused - 0 segments, the brain
    was asked anyway and the run "finished" with 0 videos in 13 s. Empty = made again; still empty = clear STOP, no brain."""
    import importlib
    rs = importlib.import_module("run_stream")
    tmp = Path(tempfile.mkdtemp())
    try:
        (tmp / "a.json").write_text("[]", encoding="utf-8")
        (tmp / "b.json").write_text('[{"start": 0, "end": 2, "text": "hi"}]', encoding="utf-8")
        assert rs._saved_ok(tmp / "a.json") is False and rs._saved_ok(tmp / "b.json") is True
        assert rs._saved_ok(tmp / "missing.json") is False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    src = (ROOT / "run_stream.py").read_text(encoding="utf-8")
    assert "the transcript is EMPTY" in src and 'R.video_path.exists() and R.plan["cases"]' in src
    tsrc = (ROOT / "ucf" / "transcript.py").read_text(encoding="utf-8")
    assert "whisper heard no speech" in tsrc and "heard NO speech" in tsrc


def t68_timing_fixed_by_script():
    """2026-12-03 HZWINDFWMN0: a 14 min case was lost over overlay times + a hook on 'reset' (the brain repeated them 9 times);
    the same format downloaded 3 times (16 min) because YouTube's listed bitrate is a ceiling. The script fixes timing itself."""
    from ucf import validate as VAL, download as D
    segs = [{"start": float(t), "end": float(t + 5), "text": ("we will reset this" if t < 2400 else "you violated probation twice, ten years")}
            for t in range(2085, 2938, 5)]
    case = {"id": 2, "in": "0:34:45", "out": "0:48:58", "status": "used", "ruling_tc": "0:47:00",
            "overlays": [{"kind": "coming_up", "tc": "0:35:20", "text": "Wait for it", "ref_tc": "0:35:30"},
                         {"kind": "fact", "tc": "0:37:00", "text": "x"},                      # too close -> dropped
                         {"kind": "watch", "tc": "0:41:00", "text": "Why? " + "w " * 30},
                         {"kind": "fact", "tc": "0:48:50", "text": "late"}]}
    notes = VAL.fix_overlays(case, segs, {})
    tcs = [o["tc"] for o in case["overlays"]]
    assert tcs[0] == "0:35:25" and "0:37:00" not in tcs and tcs[-1] == "0:48:28", tcs
    assert all("?" not in o["text"] and len(o["text"].split()) <= 20 for o in case["overlays"]), case["overlays"]
    E, W = [], []
    from ucf import validate_v10 as V10
    V10.check_overlays(case, segs, {}, E, W)
    assert not [e for e in E if "O-02" in e or "O-03 overlays less" in e or "O-05" in e or "O-04" in e], E
    v = {"hook": {"in": "0:36:00", "out": "0:36:12", "headline": "x"}}
    note = VAL.fix_hook(v, case, segs, {})
    ha, hb = parse_tc(v["hook"]["in"]), parse_tc(v["hook"]["out"])
    assert note and 10 <= hb - ha <= 15.5 and ha >= parse_tc("0:34:45") + 0.4 * 853 - 1, (note, v)
    assert "reset" not in " ".join(s["text"] for s in segs if ha - 0.5 <= s["start"] < hb)
    assert VAL.fix_hook(v, case, segs, {}) == ""                                          # a valid hook is kept
    old = D._codec, D.probe_video
    try:
        D._codec, D.probe_video = (lambda p: "vp9"), (lambda p: (720, 470_000))
        assert D.worse_than_available("x", {"best_height": 720, "best_kbps": 1750, "best_codec": "vp9"}) == ""
        D._codec = lambda p: "h264"
        assert "Mbps" in D.worse_than_available("x", {"best_height": 720, "best_kbps": 1750, "best_codec": "vp9"})
    finally:
        D._codec, D.probe_video = old
    src = (ROOT / "ucf" / "mode_all.py").read_text(encoding="utf-8")
    assert "VAL.fix_overlays" in src and "VAL.fix_hook" in src


def t67_bundle_plan_repairs():
    """2026-12-03 (30 min mode): phases out of order + a case without a chapter are fixed by the script; wording rules (title
    T-xx, VO word count, shared bridge words) no longer stop a long video after every brain round; a saved plan with null
    cases / videos is set aside so the brain plans again."""
    from ucf import validate as VAL
    plan = {"cases": [{"id": 1, "name": "Ann Lee", "in": "0:01:00", "out": "0:10:00", "charge": "theft",
                       "phases": [{"phase": "call", "tc": "0:01:05"}, {"phase": "wrap_up", "tc": "0:09:00"}]},
                      {"id": 2, "name": "Bo Diaz", "in": "0:20:00", "out": "0:30:00", "charge": "DWI",
                       "phases": [{"phase": "ruling", "tc": "0:28:00"}, {"phase": "call", "tc": "0:20:05"}]}],
            "videos": [{"n": 1, "case_ids": [1, 2], "chapters": [{"tc": "0:01:00", "label": "a"}, {"tc": "0:05:00", "label": "b"}]}]}
    notes = VAL.autofix(plan)
    assert [p["phase"] for p in plan["cases"][1]["phases"]] == ["call", "ruling"], plan
    assert [c["tc"] for c in plan["videos"][0]["chapters"]] == ["0:01:00", "0:05:00", "0:20:00"], plan
    assert len(notes) == 2, notes
    errs = ["video 1 [twist]: T-04 exactly ONE all-caps emphasis word, found []: 'x'", "video 1: vo1 is 42 words, must be 25-35 (real count)",
            "video 1: bridge1 and bridge3 share a 5-word run - reword"]
    assert VAL.bundle_soft(errs) == ([], errs)
    hard = "case 2: C-02 phases must be monotonic (ruling at 1:52:46)"
    assert VAL.bundle_soft(errs + [hard])[0] == [hard]
    src = (ROOT / "run_stream.py").read_text(encoding="utf-8")
    assert ".bad.json" in src and "bundle_soft" in src and "VAL.autofix" in src
    bsrc = (ROOT / "ucf" / "brain.py").read_text(encoding="utf-8")
    assert 'isinstance(plan.get("videos"), list)' in bsrc


def t66_case_library():
    """2026-12-02 case library: the brain's cases -> 5 categories, saved; a claim works once only; a library case runs as ONLY
    its part of the stream (--section -> asis, captions shifted to 0:00); Studio queues index jobs with tools/library.py."""
    import ucf.library as L
    from ucf import brain as B, transcript as T
    from ucf.runspec import build_run_command
    tmp = Path(tempfile.mkdtemp())
    old = (L.LOCAL, L.token, B.stream_and_save)
    try:
        L.LOCAL = tmp / "lib"
        L.token = lambda: ""
        B.stream_and_save = lambda *a, **k: json.dumps({"cases": [
            {"name": "John Doe", "charge": "DWI 3rd", "category": "DWI & Traffic", "sub": "DWI", "in": "0:10:00", "out": "0:25:30", "score": 8, "story": "x"},
            {"name": "Short", "charge": "theft", "category": "Theft & Fraud", "in": "0:30:00", "out": "0:31:00", "score": 5},
            {"name": "Odd", "charge": "meth", "category": "drugs/narcotics", "in": "0:40:00", "out": "0:52:00", "score": 6}]})
        cases = L.find_cases(["0:10:00 hello"], {"brain": "mock"})
        assert [c["category"] for c in cases] == ["DWI & Traffic", "Drugs"], cases     # < 2 min dropped, category normalised
        rec = {"id": "abcdefghijk", "url": "u", "title": "t", "date": "20261201", "cases": [dict(c, id=f"abcdefghijk_{i}") for i, c in enumerate(cases)]}
        L.save_stream(rec)
        streams, claims = L.load_all()
        assert len(L.table(streams, claims)) == 2
        assert L.claim("abcdefghijk_0", "audit_style", "ali") is True
        assert L.claim("abcdefghijk_0", "overruled", "bob") is False                    # never twice
        streams, claims = L.load_all()
        assert L.table(streams, claims)[0]["claim"]["style"] == "audit_style"
        assert L.video_id("https://www.youtube.com/watch?v=abcdefghijk&t=5s") == "abcdefghijk"
        seg = T.shift([{"start": 50, "end": 70, "text": "a"}, {"start": 100, "end": 130, "text": "b"}, {"start": 300, "end": 310, "text": "c"}], 60, 120)
        assert [(round(s["start"]), round(s["end"])) for s in seg] == [(0, 10), (40, 60)], seg
        cmd = build_run_command("py", "https://youtu.be/x", "audit_style", "asis", {"section": "0:10:00-0:25:30"})
        assert cmd[cmd.index("--section") + 1] == "0:10:00-0:25:30"
        assert "--channel" in build_run_command("py", "https://www.youtube.com/@court", "", "index")
        assert "--channel" not in build_run_command("py", "https://www.youtube.com/watch?v=abcdefghijk", "", "index")
        src = (ROOT / "run_stream.py").read_text(encoding="utf-8")
        assert "fetch_section" in src and "transcript.shift" in src
    finally:
        L.LOCAL, L.token, B.stream_and_save = old
        shutil.rmtree(tmp, ignore_errors=True)


def t65_picture_end_and_ov_cta():
    """2026-12-02 Overruled: a YouTube copy whose PICTURE stops before its sound gave videos with layout + voice but no footage:
    the picture end is measured and only that part is planned. CTAs alternate SUBSCRIBE / COMMENT every 3 min."""
    from ucf import download as D
    from ucf.render_ov import OVRenderer
    tmp = Path(tempfile.mkdtemp())
    try:
        f = tmp / "short.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=12", "-f", "lavfi", "-i",
                        "sine=d=30", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(f)], check=True)
        pe = D.picture_end(f)
        assert pe is not None and 11 <= pe <= 12.1, pe
        assert "picture_end" in (ROOT / "run_stream.py").read_text(encoding="utf-8")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ev = OVRenderer.schedule_subs(None, [(60, 1500)], 1600, [])
    kinds = [k for k, s, e in sorted(ev, key=lambda x: x[1]) if k in ("pill", "comment")]
    assert kinds[:4] == ["pill", "comment", "pill", "comment"], kinds
    return "picture end measured (12 s picture / 30 s sound); subscribe + comment reminders alternate every 3 min"


def t59_callout_vs_ruling():
    """2026-11-23 Bexar run: "the court is finding violations ... and cause number 49 true" (a ruling inside the case) was
    taken for a new case being called (C-04) and the whole video failed. Only a real call-out counts now."""
    from ucf.validate import is_callout
    assert not is_callout("So the court is finding violations of two and two ending and cause number 49 true.")
    assert not is_callout("In cause number 3 how do you plead")
    assert is_callout("The court is calling cause number 2023CR1234, State of Texas versus Smith")
    assert is_callout("cause number 2024CR55 state versus Jones")
    sys.path.insert(0, str(ROOT / "tools" / "studio"))
    import server as SV
    srv = SV.QuietServer.__new__(SV.QuietServer)
    try:
        raise ConnectionAbortedError(10053, "aborted")
    except ConnectionAbortedError:
        srv.handle_error(None, ("127.0.0.1", 1))          # must not print a traceback
    # boundary evidence knows Texas ruling wording (2026-11-25: a 57 min docket gave "0 rulings"); requests are not rulings
    from ucf.evidence import _find, RULING
    hit = lambda t: bool(_find([{"start": 0, "end": 1, "text": t}], RULING))   # noqa: E731
    for t in ("the court is finding violations of two and two ending and cause number 49 true", "four years in the Texas Department",
              "180 days in county jail", "I'll continue you on probation", "I am revoking your probation"):
        assert hit(t), t
    for t in ("the State asks to revoke his probation", "we ask that you continue him on probation", "he was on deferred adjudication"):
        assert not hit(t), t
    return "a ruling that names a cause number is not a call-out; closed browser tabs are not tracebacks"


def main():
    print("H Labs self-test matrix")
    check(1, "environment", t1_environment)
    check(2, "imports", t2_imports)
    check(3, "transcript + whisper", t3_transcript)
    check(4, "scan", t4_scan)
    check(5, "validator (good plan)", t5_validator_good)
    check(6, "validator (bad plan blocked)", t6_validator_bad)
    check(7, "vo splitter", t7_vo_splitter)
    check(8, "brain plumbing", t8_brain_plumbing)
    check(9, "renderer units", t9_renderer_units)
    if QUICK:
        RESULTS.append((10, "end-to-end render", True, "skipped (--quick)", 0.0))
        print("  SKIP  10 end-to-end render (--quick)")
    else:
        print("  ... test 10 renders the full 28 min video, this takes a few minutes")
        check(10, "end-to-end render", t10_end_to_end)
    check(11, "v10 title validator", t11_title_validator_v10)
    check(12, "mode all orchestration", t12_mode_all_orchestration)
    check(13, "boundary engine", t13_boundary_engine)
    check(14, "overlay scheduler", t14_overlay_sched)
    check(15, "hive provider + fallback", t15_hive_and_fallback)
    check(16, "overlay burn visible", t16_overlay_burn)
    check(17, "zoom layouts", t17_zoom_layouts)
    check(18, "court audio cleanup", t18_audio_cleanup)
    check(19, "captions", t19_captions)
    check(20, "faces", t20_faces)
    check(21, "regressions", t18_regressions)
    check(22, "watermark", t22_watermark)
    check(23, "brain retry (Hive only)", t23_brain_retry)
    check(24, "download fallback", t24_download_fallback)
    check(25, "nvenc option levels", t25_nvenc_levels)
    check(26, "Pass A salvage + C-04 location", t26_pass_a_salvage)
    check(27, "processing time", t27_processing_time)
    check(28, "end of run: cleanup + upload list", t28_finish)
    check(29, "download picks best quality", t29_download_quality)
    check(30, "Windows run fixes (names, 360p cache, thumbnail lock)", t30_windows_run_fixes)
    check(31, "CPU load limits", t31_load_limits)
    check(32, "clips only + editor guide", t32_clips_only)
    check(33, "run_stream smoke (all + clips)", t33_run_smoke)
    check(34, "bulk queue", t34_bulk_queue)
    check(35, "render cache invalidation", t35_render_cache)
    check(36, "template menu (clips only is its own entry)", t36_template_menu)
    check(38, "long docket: script fixes overlaps / holes", t38_long_docket_autofix)
    check(39, "network retry + one failed video does not stop the run", t39_network_and_failed_video)
    check(40, "judge-neutral voice-over + on-screen text", t40_judge_neutral)
    check(41, "download never below 720p", t41_min_720p)
    check(42, "H Labs Studio queue + web API", t42_studio)
    check(43, "whisper crash fallback (C++ runtime)", t43_whisper_crash_fallback)
    check(44, "own video / 5 min cases / as-is re-edit", t44_local_mincase_asis)
    check(45, "render speed: one pass less, stills once, SSD temp", t45_render_speed)
    check(46, "config / plan schema + errors say why", t46_schema_and_errors)
    check(47, "renderer de-duplication: shared steps, identical frames", t47_renderer_shared_steps)
    check(48, "smoke test (post-update PC check)", t48_smoke_test)
    check(49, "resume a stopped run, disk + VRAM checks, one command builder", t49_resume_and_checks)
    check(50, "events.jsonl + run_report + whisper device (GPU/CPU)", t50_events_and_whisper_device)
    check(51, "download only (best quality, batch)", t51_download_only)
    check(53, "Studio settings: API keys + media library", t53_studio_settings)
    check(54, "case document + retention scheduler", t54_casedoc_and_engage)
    check(57, "ffmpeg / yt-dlp never wait on the console", t57_tools_never_read_console)
    check(58, "Studio Update button (restart + what changed)", t58_studio_update)
    check(59, "C-04: a ruling is not a new case; quiet Studio on closed tabs", t59_callout_vs_ruling)
    check(76, "Trial Tales v11 style pack", t76_trial_tales_v11)
    check(77, "API key with look-alike letters", t77_key_lookalike_letters)
    check(78, "jury stream + v11 last-resort repairs", t78_jury_stream_last_resort)
    check(79, "local AI voice when ai33 refuses", t79_local_voice_fallback)
    check(80, "v11: half-written part from a stopped run is made again", t80_v11_broken_leftover_part)
    check(81, "v11: metadata sheet after the render (titles list only)", t81_v11_sheet_after_render)
    check(82, "courtroom camera is not a 4-tile Zoom grid", t82_courtroom_camera_not_a_grid)
    check(84, "case types + shipped Judge Boyd transcripts", t84_case_types_and_shipped_transcripts)
    check(85, "channel lanes + case autopilot + Excel record", t85_channel_lanes_autopilot_record)
    check(86, "v11 competitor editing + title/thumbnail rules", t86_v11_competitor_editing)
    check(88, "JSF Labs voice for every channel + channel voice ids", t88_jsflabs_voice)
    check(89, "JSF Labs voice cloning from Studio", t89_jsflabs_clone)
    check(87, "Sovereign Files v11 pack + script checks", t87_sovereign_files_pack)
    check(90, "Studio Sovereign Files page (jobs, texts, prompt)", t90_studio_sovereign_files)
    check(91, "autopilot downloads + indexes the whole channel, category libraries, channel category change", t91_autopilot_download_categories)
    check(92, "report 14: labels / title tags filled, short VO warns, stub reply asked again", t92_report14_labels_patterns_stubs)
    check(93, "autopilot download: fallback tries after an empty file, a failing stream rests", t93_autopilot_download_retry)
    check(83, "v11 docket repairs (chapter order, call-out snap, tiny video joins)", t83_v11_docket_repairs)
    check(75, "judge drop-down: each judge's own call-out", t75_judge_call_outs)
    check(74, "four failed runs of 2026-12-08", t74_four_logs_2026_12_08)
    check(73, "subscribe reminders: only kinds each look draws", t73_subscribe_kinds_per_look)
    check(72, "A-Z audit fixes", t72_audit_fixes)
    check(71, "empty case list from the brain is asked again", t71_empty_inventory_asked_again)
    check(70, "own file: sound check + chapters made by the script", t70_own_file_sound_and_chapters)
    check(69, "empty transcript: made again, never planned", t69_empty_transcript_never_planned)
    check(68, "timing fixed by the script (overlays, hook) + no 3x download of the same format", t68_timing_fixed_by_script)
    check(67, "30/60 min plan: script repairs + wording rules never stop the video", t67_bundle_plan_repairs)
    check(66, "case library: 5 categories, claim once, section runs", t66_case_library)
    check(65, "footage never missing (picture end) + Overruled CTAs", t65_picture_end_and_ov_cta)
    check(64, "a case is not lost over title / overlay rules only", t64_soft_packaging_kept)
    check(63, "brain stub reply (no cases) never crashes the run", t63_brain_stub_reply)
    check(62, "private repo: each PC updates with its own key", t62_private_repo_access)
    check(61, "Studio: send failed runs to the developer (GitHub issue)", t61_send_to_developer)
    check(52, "documentary kit: music ducking, SFX, speaker captions, paper cards, stock library", t52_shared_doc_kit)
    bad = [r for r in RESULTS if not r[2]]
    print("\n" + "=" * 60)
    print(f"RESULT: {sum(1 for r in RESULTS if r[2])}/{len(RESULTS)} passed" + (f"  FAILURES: {[r[1] for r in bad]}" if bad else "  - ALL GREEN"))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
