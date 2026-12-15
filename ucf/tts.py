"""Voiceover synthesis with fallbacks. Output: 48 kHz stereo WAV. Cached by text hash.
Hard rule (UMF): more than `tts_confirm_chars` characters in one run needs an explicit yes first."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from . import vo as V


def _to_wav(src, dst):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ar", "48000", "-ac", "2", str(dst)], check=True)


def dur(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout.strip()
    try:
        return float(out.splitlines()[0])
    except (ValueError, IndexError):
        # audit 2026-12-05: a broken / half-copied file gave "ValueError: could not convert string to float: ''"
        raise RuntimeError(f"cannot read the length of {Path(path).name} - is the file complete and a video / audio file?") from None


def _ai33(text, out_wav, cfg, tmp):
    script = Path(os.path.expanduser(cfg["ai33_script"]))
    if not script.is_absolute():
        script = Path(__file__).resolve().parent.parent / script
    if not script.exists():
        raise RuntimeError(f"ai33_tts.py not found at {script}")
    txt = tmp / "vo.txt"
    txt.write_text(text, encoding="utf-8")
    mp3 = tmp / "vo.mp3"
    r = subprocess.run([sys.executable, str(script), "tts", "--voice", cfg["ai33_voice"], "--text-file", str(txt),
                        "--out", str(mp3)], capture_output=True, text=True, timeout=900)   # 900: room for the network retries
    if r.stdout:
        print(r.stdout.rstrip(), flush=True)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "").strip().splitlines()[-1][:300] if (r.stderr or r.stdout).strip()
                           else f"exit {r.returncode}")
    _to_wav(mp3, out_wav)


def _jsflabs(text, out_wav, cfg, tmp):
    """JSF Labs (2026-12-15: the main voice for every channel; ai33 is an optional backup). Voice id per channel."""
    from . import jsflabs
    raw, _ = jsflabs.synth(text, cfg.get("jsflabs_voice"), tmp / "vo", speed=float(cfg.get("jsflabs_speed") or 1.0),
                           model=cfg.get("jsflabs_model") or None)
    _to_wav(raw, out_wav)


def _voicestudio(text, out_wav, cfg, tmp):
    body = json.dumps({"model": "tts-1", "input": text, "voice": cfg["voicestudio_voice"],
                       "response_format": "mp3"}).encode()
    req = urllib.request.Request(cfg["voicestudio_url"], data=body, headers={"Content-Type": "application/json"})
    mp3 = tmp / "vo.mp3"
    with urllib.request.urlopen(req, timeout=300) as r:
        mp3.write_bytes(r.read())
    _to_wav(mp3, out_wav)


def _say(text, out_wav, cfg, tmp):
    if not shutil.which("say"):
        raise RuntimeError("`say` not available (macOS only)")
    aiff = tmp / "vo.aiff"
    subprocess.run(["say", "-v", cfg["say_voice"], "-o", str(aiff), text], check=True)
    _to_wav(aiff, out_wav)


def _dummy(text, out_wav, cfg, tmp):
    """Test provider: a quiet tone as long as the line would take to read."""
    d = V.est_seconds(text)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=f=220:d={d:.2f}:r=48000",
                    "-af", "volume=0.05", "-ac", "2", str(out_wav)], check=True)


# ---- local AI voice (2026-12-11): Piper, offline neural TTS on the CPU - used when ai33 refuses the key / has no credits.
# The voice model (~60-110 MB) is downloaded once into models/piper/ (config "piper_voice", e.g. en_US-ryan-high).
PIPER_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/{lang}/{loc}/{name}/{q}/{voice}{ext}"
_PIPER = {}


def piper_model(cfg, download=True):
    """-> path of the .onnx voice, downloaded on first use."""
    voice = cfg.get("piper_voice") or "en_US-ryan-high"
    d = Path(__file__).resolve().parent.parent / "models" / "piper"
    onnx = d / f"{voice}.onnx"
    if onnx.exists() and (d / f"{voice}.onnx.json").exists():
        return onnx
    if not download:
        return None
    loc, name, q = voice.split("-", 2)
    d.mkdir(parents=True, exist_ok=True)
    for ext in (".onnx.json", ".onnx"):
        url = PIPER_URL.format(lang=loc.split("_")[0], loc=loc, name=name, q=q, voice=voice, ext=ext)
        print(f"  local voice: downloading {voice}{ext} (one time)...", flush=True)
        part = d / f"{voice}{ext}.part"
        with urllib.request.urlopen(url, timeout=120) as r, open(part, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        os.replace(part, d / f"{voice}{ext}")
    return onnx


def piper_ok():
    try:
        import importlib.util
        return importlib.util.find_spec("piper") is not None
    except (ImportError, ValueError):
        return False


def _piper(text, out_wav, cfg, tmp):
    import threading
    import wave
    try:
        from piper import PiperVoice
    except ImportError:
        raise RuntimeError("piper-tts not installed (menu 8 / Setup installs it)") from None
    with _PIPER.setdefault("lock", threading.Lock()):
        if "voice" not in _PIPER:
            _PIPER["voice"] = PiperVoice.load(str(piper_model(cfg)))
        raw = tmp / "piper.wav"
        with wave.open(str(raw), "wb") as wf:
            syn = None
            if cfg.get("piper_length_scale"):
                from piper import SynthesisConfig
                syn = SynthesisConfig(length_scale=float(cfg["piper_length_scale"]))
            _PIPER["voice"].synthesize_wav(text, wf, syn_config=syn)
    _to_wav(raw, out_wav)


def _sapi(text, out_wav, cfg, tmp):
    """Windows' own voice (System.Speech) - last local backup, plainer than Piper."""
    if os.name != "nt":
        raise RuntimeError("Windows voice only on Windows")
    txt = tmp / "vo.txt"
    txt.write_text(text, encoding="utf-8")
    raw = tmp / "sapi.wav"
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          "try { $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Male) } catch {}; $s.Rate = 0; "
          f"$s.SetOutputToWaveFile('{raw}'); $s.Speak([IO.File]::ReadAllText('{txt}')); $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, capture_output=True, timeout=300)
    _to_wav(raw, out_wav)


LOCAL_ORDER = ["piper", "sapi"]
PROVIDERS = {"jsflabs": _jsflabs, "ai33": _ai33, "voicestudio": _voicestudio, "say": _say, "dummy": _dummy, "piper": _piper, "sapi": _sapi}


def synth(text, cache_dir, cfg):
    """One voice line -> wav. A network blip (voice provider not reachable) gets one more round after a short wait before giving up."""
    import time
    try:
        return _synth_once(text, cache_dir, cfg)
    except RuntimeError as e:
        if not any(k in str(e) for k in ("not reachable", "10060", "10054", "timed out", "Connection", "URLError")):
            raise
        print("  voice provider not reachable - waiting 30 s and trying once more...", flush=True)
        time.sleep(30)
        return _synth_once(text, cache_dir, cfg)


import threading
_LOCKS, _LOCKS_GUARD = {}, threading.Lock()


def _lock(key):
    """One lock per voice line: the background pre-fetch (run_stream) and the renderer never make the same line twice at the
    same time (same temp folder, same cache file)."""
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


def _synth_once(text, cache_dir, cfg):
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    order = cfg.get("tts_order", ["jsflabs", "ai33", "voicestudio", "say"])
    errs = []
    # One cache file per provider: a backup voice (e.g. macOS `say` while ai33 was down) is never reused
    # once the preferred provider works again. The ai33 key is unchanged, so existing ai33 caches still hit.
    for name in order:
        voice = cfg.get("jsflabs_voice", "") if name == "jsflabs" else cfg.get("ai33_voice", "")   # ai33 caches keep their key
        key = hashlib.sha1((name + voice + text).encode()).hexdigest()[:16]
        wav = cache_dir / f"{key}.wav"
        if wav.exists() and wav.stat().st_size > 1000:
            return wav
        with _lock(str(wav)):
            if wav.exists() and wav.stat().st_size > 1000:      # made by the other thread while this one waited
                return wav
            got = _make(name, text, wav, cache_dir, key, cfg, errs)
        if got:
            return got
    raise RuntimeError("all TTS providers failed -> " + " | ".join(errs))


def _make(name, text, wav, cache_dir, key, cfg, errs):
    """One provider attempt (caller holds the line's lock) -> wav, or None with the error noted in errs."""
    tmp = cache_dir / f"tmp_{key}"
    tmp.mkdir(exist_ok=True)
    try:
        PROVIDERS[name](text, wav, cfg, tmp)
        if wav.exists() and wav.stat().st_size > 1000:
            shutil.rmtree(tmp, ignore_errors=True)
            return wav
    except Exception as e:  # noqa
        errs.append(f"{name}: {e}")
    shutil.rmtree(tmp, ignore_errors=True)
    return None


def _atempo(src, dst, factor):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-filter:a", f"atempo={factor:.4f}",
                    "-ar", "48000", "-ac", "2", str(dst)], check=True)


def synth_clips(text, cache_dir, cfg, warn=print):
    """Synthesize `text` as one or more AI-voice clips, EVERY clip <= cfg['vo_clip_max'] seconds (default 18).
    Strategy: split at sentence boundaries first (~16.5 s each), then measure the real audio; a clip that is
    still too long is sped up slightly (<= 12 %) or split again. Returns list of WAV paths."""
    cmax = float(cfg.get("vo_clip_max", V.CLIP_MAX))
    out = []

    def fit(t, depth=0):
        wav = synth(t, cache_dir, cfg)
        d = dur(wav)
        if d <= cmax:
            out.append(wav)
            return
        sents = V.sentences(t)
        if len(sents) >= 2 and depth < 4:
            mid = V.split_clips(t, max_s=max(6.0, d / 2 + 1), wps=V.n_words(t) / max(d, 1) )
            if len(mid) < 2:
                half = len(sents) // 2
                mid = [" ".join(sents[:half]), " ".join(sents[half:])]
            for m in mid:
                fit(m, depth + 1)
            return
        factor = d / (cmax - 0.2)
        if factor > 1.25:
            warn(f"    ! one sentence reads {d:.1f}s - shorten the VO text (clip limit {cmax:.0f}s)")
        fast = wav.with_name(wav.stem + "_fit.wav")
        with _lock(str(fast)):
            if not (fast.exists() and fast.stat().st_size > 1000):
                _atempo(wav, fast, min(factor, 1.25))
        out.append(fast)

    for part in V.split_clips(text, float(cfg.get("vo_clip_target", V.CLIP_TARGET)), float(cfg.get("wps", 2.6))):
        fit(part)
    return out


def chars_needed(plan, only=None, tt=False):
    n = 0
    for v in plan.get("videos", []):
        if only and v["n"] not in only:
            continue
        if isinstance(v.get("doc"), dict):            # documentary styles narrate more than vo1 / vo_final
            from .doc_pack import tts_chars
            n += tts_chars(v)
            continue
        n += len((v.get("vo_final") or {}).get("text", "")) + sum(len(b.get("text", "")) for b in v.get("bridges", []))
        n += sum(len(x.get("text", "")) for x in v.get("explainers") or [] if isinstance(x, dict))   # Trial Tales v11
        if not tt or "explainers" in v:                    # v11 speaks vo1 (the setup of case 1)
            n += len((v.get("vo1") or {}).get("text", ""))
    return n
