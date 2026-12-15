"""Sovereign Files voice: JSF Labs text-to-speech (https://www.jsflabs.io/docs/api/text-to-speech).

POST https://www.jsflabs.io/api/v1/text-to-speech  {text, voice_id, speed[, model]}  header x-api-key: jsf_...
Synchronous: the reply has data.audio_url (hosted WAV for default voices, mastered to -14 LUFS; MP3 for cloned jsf_fi).
The key lives in ~/.config/umf/jsflabs.env as JSFLABS_API_KEY=jsf_... - never in the repo or in chat.
"""
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://www.jsflabs.io/api/v1"
KEY_VAR, KEY_FILE = "JSFLABS_API_KEY", "jsflabs.env"
RETRY = {"RATE_LIMITED", "ENGINE_UNAVAILABLE", "MODEL_UNAVAILABLE", "GENERATION_TIMEOUT", "GENERATION_FAILED",
         "AUDIO_SAVE_FAILED", "AUTH_SERVICE_ERROR", "INTERNAL_ERROR", "VOICE_LOOKUP_FAILED"}
UA = "H-Labs/1.0"


def api_key():
    v = (os.environ.get(KEY_VAR) or "").strip()
    if not v:
        f = Path.home() / ".config" / "umf" / KEY_FILE
        if f.exists():
            for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip().lstrip("﻿")
                if line.startswith(KEY_VAR + "="):
                    v = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not v:
        raise RuntimeError(f"{KEY_VAR} missing. Put it in ~/.config/umf/{KEY_FILE} as {KEY_VAR}=jsf_... "
                           "(copy it from the JSF Labs dashboard; never paste it in chat or in the repo).")
    if not v.startswith("jsf_") or not v.isascii():
        raise RuntimeError(f"{KEY_VAR} in ~/.config/umf/{KEY_FILE} does not look like a JSF Labs key (it starts with jsf_). "
                           "Copy it again from the dashboard.")
    return v


def _call(method, path, body=None, key=None, timeout=300):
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
        return e.code, j, dict(e.headers or {})


def synth(text, voice_id, out, *, speed=1.0, model=None, tries=4, ui=print):
    """text -> audio file at out (extension from the reply's format). Returns (path, characters billed)."""
    if not (voice_id or "").startswith("jsf_"):
        raise RuntimeError(f"voice id {voice_id!r} is not a JSF Labs voice id (jsf_default_... or jsf_...)")
    body = {"text": text, "voice_id": voice_id, "speed": speed}
    if model:
        body["model"] = model
    key = api_key()
    last = ""
    for i in range(tries):
        code, j, hdr = _call("POST", "/text-to-speech", body, key)
        if code == 200 and j.get("success"):
            d = j["data"]
            fmt = (d.get("format") or "wav").lower()
            out = Path(out).with_suffix("." + ("mp3" if fmt == "mp3" else "wav"))
            dl = urllib.request.Request(d["audio_url"], headers={"User-Agent": UA})
            for k in range(3):
                try:
                    with urllib.request.urlopen(dl, timeout=300) as r:
                        out.write_bytes(r.read())
                    break
                except (urllib.error.URLError, TimeoutError) as e:
                    if k == 2:
                        raise RuntimeError(f"JSF Labs audio made but download failed: {e}")
                    time.sleep(3 * (k + 1))
            return out, int(d.get("characters") or len(text))
        err = (j.get("error") or {}) if isinstance(j, dict) else {}
        c, msg = err.get("code") or f"HTTP {code}", err.get("message") or ""
        last = f"{c}: {msg}"
        if c not in RETRY and code < 500:
            break
        wait = float(err.get("retryAfterSeconds") or hdr.get("Retry-After") or 5 * (i + 1))
        ui(f"  JSF Labs {c} - retry in {wait:.0f} s")
        time.sleep(min(wait, 90))
    raise RuntimeError(f"JSF Labs text-to-speech failed ({last})")


def voices(**q):
    """One page of the default voice catalog (free): language=en, gender=male, search=..., page, limit."""
    from urllib.parse import urlencode
    code, j, _ = _call("GET", "/voices" + ("?" + urlencode(q) if q else ""))
    if code != 200 or not j.get("success"):
        raise RuntimeError(f"JSF Labs voices failed: {(j.get('error') or {}).get('code') or code}")
    return j
