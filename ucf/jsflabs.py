"""JSF Labs voice (2026-12-15, owner: "ai33 ki jagah jsflabs sub channels ke voiceovers ke liye").

Docs: https://www.jsflabs.io/docs/api/introduction
  POST https://www.jsflabs.io/api/v1/text-to-speech   {text, voice_id, speed[, model]}   header x-api-key: jsf_...
  Synchronous: the reply has data.audio_url (hosted WAV, mastered to -14 LUFS, for default voices; MP3 for cloned jsf_fi).
  GET  /api/v1/voices?language=&gender=&search=&page=&limit=   free, does not cost characters.
  Errors: {"success": false, "error": {"code", "message", "retryAfterSeconds"?}}. 50 generations / minute per key.
The key lives in ~/.config/umf/jsflabs.env as JSFLABS_API_KEY=jsf_... (Studio > Settings or H Labs.bat menu 4) - never in the
repo, logs or chat. The voice id is per channel: Studio > Settings > Channel voices (config.local.json "jsflabs_voices").
"""
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://www.jsflabs.io/api/v1"
KEY_VAR, KEY_FILE = "JSFLABS_API_KEY", "jsflabs.env"
UA = "H-Labs/1.0"
RETRY = {"RATE_LIMITED", "ENGINE_UNAVAILABLE", "MODEL_UNAVAILABLE", "GENERATION_TIMEOUT", "GENERATION_FAILED",
         "AUDIO_SAVE_FAILED", "AUTH_SERVICE_ERROR", "INTERNAL_ERROR", "VOICE_LOOKUP_FAILED"}
KEY_REFUSED = {"MISSING_API_KEY", "INVALID_KEY_FORMAT", "INVALID_API_KEY", "SUBSCRIPTION_INACTIVE", "KEY_EXPIRED"}


class JSFError(RuntimeError):
    def __init__(self, code, message, http=0):
        super().__init__(f"JSF Labs {code}: {message}" if message else f"JSF Labs {code}")
        self.code, self.http = code, http


def api_key():
    from . import config
    config.load_env()
    v = config.api_key(KEY_VAR, KEY_FILE)
    if not v:
        raise JSFError("MISSING_API_KEY", f"{KEY_VAR} missing - add the JSF Labs key in Studio > Settings > API keys "
                                          f"(or H Labs.bat menu 4, file ~/.config/umf/{KEY_FILE})")
    if not v.startswith("jsf_"):
        raise JSFError("INVALID_KEY_FORMAT", "the JSF Labs key starts with jsf_ - copy it again from the JSF Labs dashboard")
    return v


def _call(method, path, body=None, key=None, timeout=300):
    """-> (http status, reply JSON, headers). Never raises for an HTTP error (the reply says what went wrong)."""
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode("utf-8") if body is not None else None,
                                 headers={"x-api-key": key or api_key(), "Content-Type": "application/json",
                                          "Accept": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "{}"), dict(r.headers)
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode("utf-8") or "{}")
        except ValueError:
            j = {}
        return e.code, j if isinstance(j, dict) else {}, dict(e.headers or {})
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise JSFError("NOT_REACHABLE", f"www.jsflabs.io not reachable ({getattr(e, 'reason', e)})")


def _err(code, j):
    e = (j.get("error") or {}) if isinstance(j, dict) else {}
    return e.get("code") or f"HTTP_{code}", e.get("message") or "", e


def synth(text, voice_id, out, *, speed=1.0, model=None, tries=4, ui=print):
    """text -> audio file next to out (.wav or .mp3, as the reply says). Returns (path, characters billed)."""
    voice_id = (voice_id or "").strip()
    if not voice_id.startswith("jsf_"):
        raise JSFError("INVALID_VOICE_ID", f"voice id {voice_id!r} is not a JSF Labs voice id (jsf_default_... or jsf_...) "
                                           "- set it in Studio > Settings > Channel voices")
    body = {"text": text, "voice_id": voice_id, "speed": float(speed or 1.0)}
    if model:
        body["model"] = model
    key = api_key()
    last = None
    for i in range(tries):
        code, j, hdr = _call("POST", "/text-to-speech", body, key)
        if code == 200 and j.get("success"):
            d = j.get("data") or {}
            fmt = (d.get("format") or "wav").lower()
            dst = Path(out).with_suffix(".mp3" if fmt == "mp3" else ".wav")
            for k in range(3):
                try:
                    with urllib.request.urlopen(urllib.request.Request(d["audio_url"], headers={"User-Agent": UA}),
                                                timeout=300) as r:
                        dst.write_bytes(r.read())
                    break
                except (urllib.error.URLError, TimeoutError, OSError) as e:
                    if k == 2:
                        raise JSFError("DOWNLOAD_FAILED", f"audio made but the download failed ({e})")
                    time.sleep(3 * (k + 1))
            return dst, int(d.get("characters") or len(text))
        c, msg, e = _err(code, j)
        last = JSFError(c, msg, code)
        if c not in RETRY and code < 500:
            break
        ra = e.get("retryAfterSeconds", hdr.get("Retry-After"))
        try:
            wait = float(ra) if ra is not None else 5.0 * (i + 1)
        except (TypeError, ValueError):
            wait = 5.0 * (i + 1)
        ui(f"    JSF Labs {c} - trying again in {wait:.0f} s")
        time.sleep(min(wait, 90))
    raise last or JSFError("GENERATION_FAILED", "no answer")


def voices(language=None, gender=None, search=None, all_pages=True, key=None):
    """The default voice catalog (free) -> list of {voice_id, name, gender, language, language_name, locale, type}."""
    from urllib.parse import urlencode
    out, page = [], 1
    while True:
        q = {k: v for k, v in (("language", language), ("gender", gender), ("search", search)) if v}
        code, j, _ = _call("GET", "/voices?" + urlencode(dict(q, page=page, limit=200)), key=key, timeout=60)
        if code != 200 or not j.get("success"):
            c, msg, _e = _err(code, j)
            raise JSFError(c, msg, code)
        out += j.get("data") or []
        if not all_pages or not (j.get("pagination") or {}).get("has_more") or page >= 30:
            return out
        page += 1


def check_key():
    """Free check before a render: the key works (a one-voice catalog call). -> (ok, message)."""
    try:
        key = api_key()
        code, j, _ = _call("GET", "/voices?limit=1", key=key, timeout=60)
    except JSFError as e:
        return False, str(e)
    if code == 200 and j.get("success"):
        return True, "key ok"
    c, msg, _e = _err(code, j)
    return False, f"JSF Labs {c}: {msg}".strip()


# ---------------------------------------------------------------- voice cloning (2026-12-17)
# POST /api/v1/voice-clone (multipart: audio, name, gender, language) -> data.voiceId. Free, unlimited clones, but the key needs
# at least 10,000 available characters (402 UPGRADE_REQUIRED). Best sample: one clean voice, 10-30 s, no music or noise.
# Clone only a voice you have the right to use (your own, or a narrator who agreed) - never a real person without consent.
CLONE_GENDERS = ("Male", "Female", "Neutral", "Unspecified")


def prepare_sample(src, out_dir, max_s=30.0):
    """Any audio / video file -> a clean mono 44.1 kHz WAV of at most max_s seconds. -> (wav, seconds)."""
    import subprocess
    src, out_dir = Path(src), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    wav = out_dir / (src.stem[:60] + "_sample.wav")
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "44100",
                        "-t", f"{max_s:.0f}", "-af", "loudnorm=I=-18:TP=-2", str(wav)], capture_output=True, text=True)
    if r.returncode or not wav.exists():
        raise JSFError("BAD_SAMPLE", f"could not read the sample ({(r.stderr or '').strip()[-200:]})")
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(wav)],
                       capture_output=True, text=True).stdout.strip()
    try:
        secs = float(p.splitlines()[0])
    except (ValueError, IndexError):
        secs = 0.0
    if secs < 8:
        raise JSFError("SAMPLE_TOO_SHORT", f"the sample is {secs:.0f} s - use a clean 10-30 s recording of one voice")
    return wav, secs


def clone(sample, name, gender="Unspecified", language="en", key=None, timeout=300):
    """sample (WAV/MP3 <= 25 MB) -> {voiceId, name, language, gender, sampleUrl, createdAt}."""
    import uuid
    sample = Path(sample)
    name = (name or "").strip()
    if not 2 <= len(name) <= 80:
        raise JSFError("VALIDATION_ERROR", "the voice name must be 2-80 characters")
    if gender not in CLONE_GENDERS:
        gender = "Unspecified"
    language = (language or "en").strip().lower()[:2] or "en"
    data = sample.read_bytes()
    if len(data) > 25 * 1024 * 1024:
        raise JSFError("AUDIO_TOO_LARGE", "the sample is over 25 MB - use 10-30 s of audio")
    b = "----hlabs" + uuid.uuid4().hex
    parts = []
    for k, v in (("name", name), ("gender", gender), ("language", language)):
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8"))
    ctype = "audio/mpeg" if sample.suffix.lower() == ".mp3" else "audio/wav"
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="audio"; filename="{sample.name}"\r\n'
                 f"Content-Type: {ctype}\r\n\r\n".encode("utf-8") + data + b"\r\n")
    body = b"".join(parts) + f"--{b}--\r\n".encode()
    req = urllib.request.Request(BASE + "/voice-clone", method="POST", data=body,
                                 headers={"x-api-key": key or api_key(), "Content-Type": f"multipart/form-data; boundary={b}",
                                          "Accept": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code, j = r.status, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            code, j = e.code, json.loads(e.read().decode("utf-8") or "{}")
        except ValueError:
            code, j = e.code, {}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise JSFError("NOT_REACHABLE", f"www.jsflabs.io not reachable ({getattr(e, 'reason', e)})")
    if code in (200, 201) and j.get("success"):
        return j.get("data") or {}
    c, msg, e = _err(code, j)
    if c == "VALIDATION_ERROR" and e.get("fields"):
        msg = msg + " " + "; ".join(f"{k}: {v}" for k, v in e["fields"].items())
    raise JSFError(c, msg, code)


def clones(key=None):
    """The voices cloned with this key's account (free) -> list of {voice_id, name, gender, language, sample_url, created_at}."""
    out, page = [], 1
    while True:
        code, j, _ = _call("GET", f"/voices/clones?limit=100&page={page}", key=key, timeout=60)
        if code != 200 or not j.get("success"):
            c, msg, _e = _err(code, j)
            raise JSFError(c, msg, code)
        out += j.get("data") or []
        if not (j.get("pagination") or {}).get("has_more") or page >= 20:
            return out
        page += 1
