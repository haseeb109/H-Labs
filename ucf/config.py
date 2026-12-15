"""Config + secrets. Keys live in ~/.config/umf/*.env (chmod 600) - never in the repo or in chat."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "channel_name": "Trial Tales",
    "style": "trial_tales",                            # id inside styles/<id>/style.json (editing style pack)
    "style_dir": "styles/trial_tales",
    "intro_seconds_tt": 7.47,                          # length of assets/channel_intro.mp4 (your gavel animation)
    "vo_clip_max": 18.0,                               # EVERY AI-voice clip stays <= this many seconds
    "vo_clip_target": 17.0,
    "wps": 2.6,
    "use_hyperframes": True,                           # animated overlays via HyperFrames (falls back to static PNGs)
    "logo_file": "assets/logo_source.jpg",            # your channel logo (square). Better: a 512px+ PNG
    "logo_corner": "top-left",                         # top-left | top-right | bottom-right | bottom-left
    "logo_size": 132,                                  # watermark width in px (on 1920x1080)
    "logo_opacity": 0.92,
    "logo_on_intro": True,                             # big logo on the generated intro / corner logo on your own intro file
    "coming_up_tag": True,                             # small "COMING UP" label on the hook teaser
    "channel_intro_file": "assets/channel_intro.mp4",   # your 5-8 s animation; if missing a title card is generated
    "output_dir": "output",
    "media_library": "",
    "broll_source": "auto",                            # auto = Pexels/Pixabay library first, then your folder | api | folder
    "broll_folder": "",                                # your own B-roll folder (any videos, sub-folders ok): random picks
    "broll_fetch_count": 8,                            # clips fetched per new tag when the library folder is empty                               # B-roll / music / SFX library (broll/<tag>, music/<mood>, sfx/<kind>)
    "work_dir": "work",
    "state_dir": "state",
    # --- brain (Master Prompt v9) ---
    "brain": "hive",                       # hive (DeepSeek V4.1 Flash via Hive) | anthropic | deepseek | openai | manual | mock
                                           #   manual = you paste the prompt into Claude and give --plan
                                           #   mock   = offline replay (tests only)
    "model": "claude-sonnet-5-5",          # active model; run_stream swaps in provider_models[brain] if left at the default
    "provider_models": {"hive": "deepseek-ai/deepseek-v4.1-flash-1017", "anthropic": "claude-sonnet-5-5",
                        "deepseek": "deepseek-flash", "openai": "gpt-4o"},
    "max_tokens": 32000,
    "effort": "medium",                    # anthropic thinking depth: low | medium | high | xhigh | max | "" (= model default)
                                           #   at the model default (high) Pass A spent ~59k of 64k tokens thinking
    "max_repair_rounds": 2,
    # --- stream handling ---
    "cookies_file": "",                    # ONLY a burner account's cookies.txt, and only if YouTube blocks downloads
    "max_height": 1080,
    "min_height": 720,                     # never work from a stream below this (owner rule): a lower download is retried, then refused
    "hw_decode": "auto",                   # auto (GPU decodes the source when the GPU encodes: NVENC -> cuda) | off | cuda | d3d11va
    "process_priority": "below_normal",   # below_normal (PC stays responsive) | normal | idle - ffmpeg / whisper inherit it
    "cpu_threads": 0,                      # 0 = auto (75% of logical cores) | a number | "all" - x264 encode + whisper
    "notify_when_done": True,              # desktop notification + sound when a run ends (or stops on an error)
    "open_output_after_run": True,         # open the output folder at the end of a run
    "face_precheck": True,                 # skip the face detector on frames that cannot hold a face (flat tile, no skin
                                           #   colour): faster thumbnails. false = check every frame, as before 2026-11-16
    "render_temp_dir": "",                 # "" = render pieces next to each video | an SSD folder (e.g. "C:/HLabsTemp", set in
                                           #   config.local.json) when H Labs sits on a hard disk: less disk wait per video
    "cleanup_after_run": "always",         # always (default) | ask | never - delete the downloaded stream + render temp files (never the videos)
    "watermark": True,                      # anti-copy watermark in every video (see ucf/watermark.py); --no-watermark switches it off for one run
    "watermark_text": "",                   # "" = channel_name of the style
    "watermark_opacity": 0.25,
    "watermark_size": 34,                   # px on a 1080p frame
    "watermark_every": 9.0,                 # seconds per position
    "watermark_fade": 0.8,
    "watermark_margin": 48,
    "download_sort": "res,br",              # yt-dlp -S sort for the stream download: highest resolution, then highest bitrate (any codec)
    "captions": "auto",                    # auto = YouTube captions first, whisper if missing/sparse | whisper
    "whisper_model": "base.en",
    # --- rendering ---
    "encoder": "auto",                     # auto | libx264 | h264_videotoolbox | h264_nvenc
    "x264_preset": "medium",               # only used when no GPU encoder is available: medium (best) | fast | veryfast (quicker renders)
    "x264_crf": 16,                        # lower = better quality / bigger file (16 is near-transparent)
    "runtime_min": 20 * 60,                # a video is 20-30 min (owner rule, Oct 2026)
    "runtime_max": 30 * 60,
    "allow_long_solo": True,               # one strong 25+ min case may exceed the cap (Master Prompt Rule 4)
    "hook_min": 10.0,                       # hook teaser 10-15 s (owner rule, Oct 2026)
    "hook_max": 15.0,
    "cut_pad_in": 0.0,
    "cut_pad_out": 0.5,
    "final_min_hold": 12.0,
    "final_max_hold": 60.0,
    "vo_lead": 0.35,
    "vo_tail": 0.6,
    "loudness_lufs": -14,
    "burn_captions": False,                # word-by-word captions burned into the video (ucf/captions.py) - off by owner choice
    "audio_cleanup": True,                 # court speech: band-limit + even out speakers + denoise + soft gate
    # --- v10: run modes, titles, overlays, boundary, reports ---
    "mode": "60",                          # "30" | "60" | "all" (preset bands below; legacy custom band if unset)
    "modes": {
        "30": {"runtime_min": 20 * 60, "runtime_max": 40 * 60},      # v9 native band
        "60": {"runtime_min": 50 * 60, "runtime_max": 70 * 60},
        "all": {"min_case_minutes": 8.0},
    },
    "min_case_minutes": 8.0,               # mode "all": minimum hearing per standalone video
    "judge_name": "Judge Boyd",            # brand name for titles; brain confirms/corrects from transcript
    "title_system": "v10",                 # "v10" = 5 titles | "v9" = legacy 2-title rules
    "overlays": {"enabled": True, "every_s": 270, "min_gap_s": 180, "skip_head_s": 40, "skip_tail_s": 30,
                 "dur_s": 7.0, "max_words": 20},
    "boundary": {"enabled": True, "window_s": 120, "vision_check": False, "vision_model": "claude-sonnet-5-5",
                 "ocr": "auto",            # auto | rapidocr | ocrmac | off
                 "weights": {"next_call": 3.0, "wrap_up": 2.0, "tile_count": 1.5, "tile_label": 1.5,
                             "last_name": 1.0, "silence": 1.0, "before_ruling": -4.0, "call_inside": -5.0}},
    "brain_two_pass": "auto",              # auto (= on for mode all) | on | off
    "brain_pass_a": "",                    # hybrid: provider for Pass A inventory ("" = same as brain)
    "brain_pass_b": "",                    # hybrid: provider for Pass B packaging ("" = same as brain)
    "brain_fallback": "",                  # OFF (owner decision 2026-10-29: everything runs on Hive, no Claude fallback). A provider name here
                                           #   would retry a failed case on that brain - leave it empty.
    "brain_parallel_b": 3,                 # Pass B (packaging) cases sent to the brain at the same time (1 = one by one, as before)
    "brain_attempts": 3,                   # fresh conversations per pass on the same brain before a pass counts as failed (mode all)
    "prompt_examples": "auto",             # gold Pass A/B examples in the prompt: auto = every brain except anthropic
    "reuse_guard": True,                   # warn when a case was already rendered on another style
    # --- voice ---
    "tts_order": ["jsflabs", "ai33", "voicestudio", "say"],   # 2026-12-15: JSF Labs first; ai33 only when its key is set
    "jsflabs_voice": "",              # JSF Labs voice id (jsf_default_... / jsf_...); per channel: "jsflabs_voices" below
    "jsflabs_voices": {},             # {style id: voice id} - Studio > Settings > Channel voices (config.local.json, this PC)
    "jsflabs_speed": 1.0,
    "jsflabs_model": "",
    "piper_voice": "en_US-ryan-high",          # local AI voice (ucf/tts.py _piper) when ai33 cannot be used
    "voice_local_fallback": True,              # ai33 refuses the key / no credits -> render with the local voice
    "ai33_voice": "elevenlabs_nPczCjzI2devNBz1zQrb",      # Brian (deep). Andres documentary: elevenlabs_z9ihBMCAnrOeGUbPDiwi
    "ai33_script": "tools/ai33_tts.py",                 # bundled copy of your UMF ai33.pro helper (reads ~/.config/umf/ai33.env)
    "voicestudio_url": "http://127.0.0.1:3900/v1/audio/speech",
    "voicestudio_voice": "alloy",
    "say_voice": "Daniel",
    "tts_confirm_chars": 5000,             # more than this per run needs --confirm-tts (after you said yes in chat)
    # --- metadata ---
    "base_tags": ["judge boyd", "judge stephanie boyd", "judge boyd sentencing", "judge boyd courtroom",
                  "courtroom drama", "courtroom drama texas", "court cam", "courtroom footage", "real courtroom",
                  "court hearing", "sentencing day", "187th district court"],
    "source_credit": "Source footage: public proceedings of the 187th District Court, Bexar County, Texas "
                     "(livestream: {source_url}). Re-edited with original narration and on-screen context for commentary and education.",
}


def _find_style_dir(sid):
    """styles/<sid>/ if it holds a style.json, else scan packs for a matching id."""
    d = ROOT / "styles" / sid
    if (d / "style.json").exists():
        return d
    for d in sorted((ROOT / "styles").glob("*/style.json")) if (ROOT / "styles").exists() else []:
        try:
            if json.loads(d.read_text(encoding="utf-8")).get("id") == sid:
                return d.parent
        except (OSError, ValueError, AttributeError):       # an unreadable / broken pack must not hide the others
            continue
    return None


def load(path=None, style=None):
    """Merge order: engine DEFAULTS <- style pack (style.json) <- config.json <- config.local.json <- env. CLI flags win last.
    config.local.json = this PC's own settings (e.g. "x264_preset": "fast", "cpu_threads": 6). It is not in git, so a team PC can
    change settings without ever blocking an update (an edited config.json makes `git pull` refuse)."""
    from . import schema
    cfg = dict(DEFAULTS)
    p = Path(path) if path else ROOT / "config.json"
    try:
        user = json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}
    except ValueError as e:
        raise RuntimeError(f"{p.name} is not valid JSON ({e}) - fix it (a missing comma / quote is the usual cause)")
    notes = schema.check_config(user, p.name)
    local = ROOT / "config.local.json"
    if not path and local.exists():
        try:
            lc = json.loads(local.read_text(encoding="utf-8-sig"))
        except ValueError as e:
            raise RuntimeError(f"config.local.json is not valid JSON ({e}) - fix or delete it")
        notes += schema.check_config(lc, "config.local.json")
        user.update(lc)
    sid = style or user.get("style") or cfg["style"]
    d = _find_style_dir(str(sid))
    if d:
        cfg["style"], cfg["style_dir"] = str(sid), d.relative_to(ROOT).as_posix()
        try:
            s = json.loads((d / "style.json").read_text(encoding="utf-8"))
        except ValueError as e:
            raise RuntimeError(f"{d.name}/style.json is not valid JSON ({e}) - fix it")
        notes += schema.check_style(s, f"styles/{d.name}/style.json")
        cfg["_renderer"] = s.get("renderer", "tt")
        cfg["_look"] = s.get("look", "tt")                  # "ov" = Overruled renderer (same locked structure family)
        cfg["_prompt_extra"] = s.get("prompt_extra")
        cfg["_title_rules"] = s.get("title_rules")
        cfg["_prompt_modules"] = dict(s.get("prompt_modules") or {})   # shared prompt module -> the pack's own ("" = left out)
        cfg["_prompt_master"] = s.get("prompt_master", "prompts/master_v9.md")
        cfg["_prompt_addendum"] = s.get("prompt_addendum", "prompts/json_addendum.md")
        for k, v in (s.get("config") or {}).items():
            if k in ("logo_file", "channel_intro_file") and v and not Path(v).is_absolute():
                v = f"{cfg['style_dir']}/{v}"
            cfg[k] = v
    else:
        raise RuntimeError(f"editing style '{sid}' not found - expected styles/{sid}/style.json "
                           f"(available: {[d.parent.name for d in (ROOT / 'styles').glob('*/style.json')]})")
    for k, v in user.items():
        if not k.startswith("_"):
            cfg[k] = v
            if k == "mode":
                cfg["_mode_source"] = "config"
    if "_mode_source" not in cfg:
        cfg["_mode_source"] = "default"
    _v = (cfg.get("jsflabs_voices") or {}).get(str(sid)) if isinstance(cfg.get("jsflabs_voices"), dict) else None
    if _v:                                     # the channel's own JSF Labs voice (Studio > Settings > Channel voices)
        cfg["jsflabs_voice"] = str(_v).strip()
    # a typo in a key used to take the default silently (2026-11: "min_hieght" did nothing); a wrong type stops the run here,
    # before anything is downloaded, instead of as a TypeError deep inside ffmpeg / the brain call
    for n in notes:
        print(f"CONFIG {'ERROR' if n.startswith('ERROR:') else 'WARNING'}: {n.removeprefix('ERROR: ')}", flush=True)
    if schema.errors(notes):
        raise RuntimeError("config has a wrong value type (see CONFIG ERROR above) - fix the file named there and run again")
    load_env()
    return cfg


def apply_mode(cfg, cli_mode=None):
    """Resolve the run mode and its band. Precedence: CLI > config.json > DEFAULTS.
    No explicit mode anywhere -> the config.json band stands untouched (legacy behaviour).
    Returns the resolved mode ('custom' when the band came straight from config.json)."""
    mode = cli_mode or (cfg.get("mode") if cfg.get("_mode_source") in ("config", "cli") else None)
    if cli_mode:
        cfg["_mode_source"] = "cli"
    if mode and str(mode) in cfg.get("modes", {}):
        cfg["mode"] = str(mode)
        cfg.update(cfg["modes"][str(mode)])
    elif not mode:
        cfg["mode"] = "custom"
    return cfg["mode"]


def style_list():
    """All installed style pack ids."""
    root = ROOT / "styles"
    out = []
    for sj in sorted(root.glob("*/style.json")) if root.exists() else []:
        try:
            out.append(json.loads(sj.read_text(encoding="utf-8")).get("id", sj.parent.name))
        except (OSError, ValueError, AttributeError):       # broken style.json: listed by folder name, load() names the error
            out.append(sj.parent.name)
    return out


def style_path(cfg, rel=""):
    """Absolute path inside the active style pack."""
    d = Path(cfg["style_dir"])
    if not d.is_absolute():
        d = ROOT / d
    return d / rel if rel else d


# API keys are plain ASCII. A key pasted from a chat app, a PDF or typed on a Russian/Greek keyboard layout can carry
# look-alike letters (Cyrillic "Х" for "X") or invisible characters; Python then cannot even send the request
# ("'latin-1' codec can't encode character"). Invisible ones are dropped, look-alikes become the Latin letter.
_LOOKALIKE = dict(zip("АВЕКМНОРСТХаеорсхуіІјЈѕЅԁ" "ΑΒΕΖΗΙΚΜΝΟΡΤΥΧαο" "０１２３４５６７８９",
                      "ABEKMHOPCTXaeopcxyiIjJsSd" "ABEZHIKMNOPTYXao" "0123456789"))
_INVISIBLE = set("\u200b\u200c\u200d\u2060\ufeff\u00a0\u00ad\u202f")
KEY_NOTES = {}           # var -> "fixed" / "bad": what load_env found in that key (never the key itself)


def clean_secret(v):
    """(cleaned value, note). note "" = was fine, "fixed" = look-alike/invisible characters repaired,
    "bad" = still has characters an API key cannot have."""
    v = (v or "").strip().strip('"').strip("'")
    if v.isascii():
        return v, ""
    out = "".join(_LOOKALIKE.get(c, c) for c in v if c not in _INVISIBLE).strip()
    return out, ("fixed" if out.isascii() else "bad")


def api_key(var, env_file):
    """The key in os.environ[var], repaired by clean_secret; None when unset. Raises a plain message when the key has
    a character no API key can have (instead of urllib's "'latin-1' codec can't encode character")."""
    v, note = clean_secret(os.environ.get(var))
    if not v:
        return None
    if note == "bad":
        bad = sorted({f"'{c}' (U+{ord(c):04X})" for c in v if not c.isascii()})
        raise RuntimeError(f"{var} has a wrong character: {', '.join(bad)}. API keys use only English letters and "
                           f"digits. Copy the key again from the website (do not type it) and save it with menu 4 "
                           f"(or Studio > Settings), file ~/.config/umf/{env_file}.")
    return v


def load_env():
    d = Path.home() / ".config" / "umf"
    if not d.exists():
        return
    for f in d.glob("*.env"):
        for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip().lstrip("\ufeff")
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                k = k.strip()
                v, note = clean_secret(v)
                if note and k not in KEY_NOTES:
                    KEY_NOTES[k] = note
                    print(f"WARNING: {k} in {f.name} " + (
                        "had a look-alike or invisible character (e.g. a Cyrillic letter); repaired it. If the service "
                        "still says the key is wrong, copy the key again from the website and save it (menu 4)."
                        if note == "fixed" else
                        "has a character no API key can have. Copy the key again from the website and save it (menu 4)."),
                        file=sys.stderr)
                os.environ.setdefault(k, v)


def rel(cfg, key):
    p = Path(os.path.expanduser(cfg[key]))
    return p if p.is_absolute() else ROOT / p


def chromium_path():
    """Browser for the HTML graphics: HL_CHROMIUM, else the Edge / Chrome Setup picked when the Chromium download failed
    (runtime/chromium_path.txt), else None = Playwright's own Chromium."""
    v = os.environ.get("HL_CHROMIUM")
    if v:
        return v
    f = ROOT / "runtime" / "chromium_path.txt"
    try:
        p = f.read_text(encoding="utf-8").strip() if f.is_file() else ""
    except OSError:
        p = ""
    return p if p and Path(p).exists() else None
