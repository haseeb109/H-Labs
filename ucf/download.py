"""yt-dlp wrappers. Must run on a residential IP (the Mac / HP laptop) - cloud IPs get bot-blocked."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


_OWN = {}


def _own_ytdlp():
    """True when the Python running H Labs has its own yt_dlp package."""
    if "ok" not in _OWN:
        import importlib.util
        _OWN["ok"] = importlib.util.find_spec("yt_dlp") is not None
    return _OWN["ok"]


def _cmd(cfg, extra=None):
    """yt-dlp command prefix. `extra` (list) replaces config yt_dlp_extra_args (used by the download fallbacks)."""
    # 2026-12-10 (HP Victus): a yt-dlp from the PC's own Python on PATH (2026.07.04, 5 months old) was picked before H Labs'
    # own (2026.12.06) -> 403 / "page needs to be reloaded" on every try. The yt-dlp of THIS Python (the .venv Setup keeps
    # up to date) always wins; a yt-dlp on PATH is only the fallback when this Python has none.
    base = [sys.executable, "-m", "yt_dlp"] if _own_ytdlp() else ([shutil.which("yt-dlp")] if shutil.which("yt-dlp") else
                                                                   [sys.executable, "-m", "yt_dlp"])
    if shutil.which("node") and not shutil.which("deno"):
        base += ["--js-runtimes", "node"]
    if cfg.get("cookies_file"):
        base += ["--cookies", str(Path(cfg["cookies_file"]).expanduser())]
    for e in (cfg.get("yt_dlp_extra_args") or []) if extra is None else extra:
        base += [str(e)]
    return base


# 2026-12-05 (ZWZ10lo41_Y): a 70 min stream took 35 min to download - YouTube slowed one long connection to ~250 KB/s.
# Pieces of 10 MB (a fresh request each) dodge that slow-down; -N 4 fetches 4 fragments at once on fragmented (live) formats.
SPEED = ["--http-chunk-size", "10M", "-N", "4"]

_HELP = []


def _supports(flag):
    """True when the installed yt-dlp knows `flag` (older versions abort on unknown options)."""
    if not _HELP:
        r = subprocess.run(_cmd({}, extra=[]) + ["--help"], capture_output=True, text=True)
        _HELP.append(r.stdout or "")
    return flag in _HELP[0]


def _best_of(d, cfg):
    """(height, kbps) of the best video format in a yt-dlp -J result (same rule as video_format: no AV1, <= max_height)."""
    vids = [f for f in d.get("formats") or [] if f.get("vcodec") not in (None, "none") and f.get("height")
            and not str(f.get("vcodec", "")).startswith("av01") and int(f["height"]) <= int(cfg.get("max_height", 1080))]
    best_h = max((int(f["height"]) for f in vids), default=0)
    best_vbr = max((float(f.get("vbr") or f.get("tbr") or 0) for f in vids if int(f["height"]) == best_h), default=0)
    return best_h, best_vbr


def _best_codec(d, cfg):
    """Codec family ('vp9' / 'avc1' / ...) of the highest-bitrate format at the best height (what the download should get)."""
    h, _ = _best_of(d, cfg)
    vids = [f for f in d.get("formats") or [] if f.get("vcodec") not in (None, "none") and int(f.get("height") or 0) == h
            and not str(f.get("vcodec", "")).startswith("av01")]
    if not vids:
        return ""
    f = max(vids, key=lambda f: float(f.get("vbr") or f.get("tbr") or 0))
    return _family(f.get("vcodec"))


def _family(codec):
    c = str(codec or "").lower()
    return "vp9" if c.startswith(("vp9", "vp09")) else "h264" if c.startswith(("avc", "h264")) else c.split(".")[0]


def info(url, cfg):
    """Stream metadata. Some YouTube clients only list 360p (SABR), so the format list is read with the next strategy until one
    shows the minimum height (min_height, 720) - the best list seen is used."""
    r, d, best_h, best_vbr, last_err = None, None, 0, 0, ""
    for _name, extra in _strategies(cfg):             # same fallbacks as the download
        r = subprocess.run(_cmd(cfg, extra) + ["-J", "--no-playlist", url], capture_output=True, text=True)
        if r.returncode != 0:
            last_err = r.stderr
            continue
        dd = json.loads(r.stdout)
        h, vbr = _best_of(dd, cfg)
        dd["_best_codec"] = _best_codec(dd, cfg)
        if d is None or h > best_h:
            d, best_h, best_vbr = dd, h, vbr
        if best_h >= int(cfg.get("min_height", 720)):
            break
    if d is None and not online():
        if not wait_online(cfg, "reading the stream info"):
            raise RuntimeError(NO_NET.format(mins=float(cfg.get("net_wait_minutes", 15))))
        return info(url, cfg)
    if d is None:
        raise RuntimeError("yt-dlp could not read the URL:\n" + last_err[-1500:] + _hint(last_err) + ytdlp_note())
    return {"id": d["id"], "title": d.get("title", ""), "duration": float(d.get("duration") or 0),
            "best_height": best_h, "best_kbps": round(best_vbr), "best_codec": d.get("_best_codec", ""),
            "upload_date": d.get("upload_date", ""), "channel": d.get("channel", ""),
            "is_live": bool(d.get("is_live")), "was_live": bool(d.get("was_live")),
            "url": d.get("webpage_url", url)}


def ytdlp_note():
    """One line for an error that survived every strategy: which yt-dlp is in use and how it is changed (runtime\\ytdlp_active.txt
    is written by Setup: 'newest' or 'pinned (why)')."""
    try:
        import yt_dlp
        ver = yt_dlp.version.__version__
    except Exception:  # noqa: BLE001
        ver = "?"
    try:
        active = (Path(__file__).resolve().parent.parent / "runtime" / "ytdlp_active.txt").read_text(encoding="utf-8").strip().splitlines()[0]
    except (OSError, IndexError):
        active = ""
    return (f"\nyt-dlp in use: {ver}" + (f" ({active})" if active else "")
            + " - menu 8 updates it; if the newest is broken Setup falls back to the pinned one (tools\\win\\ytdlp_pin.txt).")


def _hint(stderr):
    if "Sign in to confirm" in stderr or "bot" in stderr.lower():
        return ("\nHINT: YouTube is blocking this IP. Run this on your own computer (not a server/VPN). "
                "Last resort: set config.json cookies_file to a BURNER account's cookies.txt - never a main account.")
    return ""


def _strategies(cfg):
    """Ways to ask YouTube for the video, in order. YouTube changes which player clients work every few weeks (the 'android'
    client currently returns no URLs / 'page needs to be reloaded'), so a failed download tries the next one automatically.
    -> [(name, extra args replacing config yt_dlp_extra_args)]"""
    sleep = ["--sleep-requests", "1"]
    solver = ["--remote-components", "ejs:github"] if _supports("--remote-components") else []   # JS challenge solver (needs node)
    return [("configured clients", None),
            ("yt-dlp default clients", solver + sleep),
            ("tv + web_safari clients", ["--extractor-args", "youtube:player_client=tv,web_safari,mweb"] + solver + sleep)]


def video_format(cfg):
    """yt-dlp -f for the stream. NO codec filter on the first choice: YouTube's H.264 (avc1) 720p of a Zoom stream is often
    ~0.5 Mbps while the VP9 720p of the same stream is ~1.7 Mbps (3x the detail) - an avc1-only filter made `-S res,br` pick the
    starved one every time. AV1 is left out (slow to decode on CPU, not in every ffmpeg build); VP9 goes into the mp4 untouched."""
    h, lo = int(cfg.get("max_height", 1080)), int(cfg.get("min_height", 720))
    rng = f"[height>={lo}][height<={h}]"            # never below min_height: a client that only offers 360p fails -> next strategy
    return (f"bv*{rng}[vcodec!^=av01]+ba[ext=m4a]/bv*{rng}[vcodec!^=av01]+ba/"
            f"bv*{rng}+ba/b{rng}")


def picture_end(path):
    """Seconds where the PICTURE of a file ends (its last video packet), or None. A live-stream copy from YouTube can have
    its picture stop minutes before its sound: the renderers then showed layout + text + voice with no footage (2026-12-02,
    Overruled). Read from the end of the file only (fast on a 3 h stream)."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", "99999999%",
                            "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=120)
        vals = [float(x) for x in r.stdout.split() if x.replace(".", "", 1).isdigit()]
        return max(vals) if vals else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def probe_video(path):
    """-> (height, video bits per second) of a downloaded stream, (0, 0) when unreadable."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=height,bit_rate:format=duration",
                            "-of", "json", str(path)], capture_output=True, text=True)
        d = json.loads(r.stdout or "{}")
        st, dur = (d.get("streams") or [{}])[0], float((d.get("format") or {}).get("duration") or 0)
        vbr = float(st.get("bit_rate") or 0) or (Path(path).stat().st_size * 8 / dur - 130_000 if dur else 0)
        return int(st.get("height") or 0), vbr
    except (OSError, ValueError, subprocess.SubprocessError):   # no ffprobe / unreadable file: "unknown" (the callers re-download)
        return 0, 0


def _codec(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of",
                            "csv=p=0", str(path)], capture_output=True, text=True, timeout=60)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def worse_than_available(path, meta, min_height=720):
    """Reason string when a downloaded file is clearly below what YouTube offers for this stream, or below min_height (else '')."""
    bh, bk = int(meta.get("best_height") or 0), float(meta.get("best_kbps") or 0)
    h, vbr = probe_video(path)
    if h and min_height and h < min_height - 10:
        return f"{h}p - below the {min_height}p minimum"
    if not bh:
        return ""
    if h and h < bh - 10:
        return f"{h}p but YouTube has {bh}p"
    # 2026-12-03: YouTube's listed bitrate of a format is a ceiling, not what a still Zoom picture really uses. The SAME format
    # (same height + codec) at a lower real bitrate is the best copy there is - downloading it 3 times took 16 minutes.
    if meta.get("best_codec") and _family(_codec(path)) == meta["best_codec"]:
        return ""
    if h and vbr and bk and vbr < bk * 1000 * 0.6:
        return f"{vbr / 1e6:.2f} Mbps but YouTube has {bk / 1000:.2f} Mbps"
    return ""


def describe(path):
    """-> (one line 'source: 1280x720 vp9 30fps 1.68 Mbps', low_bitrate_bool) for a downloaded stream."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=codec_name,width,height,avg_frame_rate,bit_rate:format=bit_rate,duration",
                            "-of", "json", str(path)], capture_output=True, text=True)
        d = json.loads(r.stdout or "{}")
        st, fo = (d.get("streams") or [{}])[0], d.get("format") or {}
        size = Path(path).stat().st_size
        dur = float(fo.get("duration") or 0)
        vbr = float(st.get("bit_rate") or 0) or (size * 8 / dur - 130_000 if dur else 0)   # webm/vp9 streams often have no bit_rate
        num, _, den = str(st.get("avg_frame_rate", "0/1")).partition("/")
        fps = float(num) / float(den or 1) if float(den or 1) else 0
        h = int(st.get("height") or 0)
        low = bool(vbr) and h >= 700 and vbr < 900_000
        line = (f"source: {st.get('width')}x{h} {st.get('codec_name')} {fps:.0f}fps {vbr / 1e6:.2f} Mbps video"
                + ("   <- low bitrate (normal for a still Zoom picture; the tool re-downloads by itself only when YouTube "
                   "really has a better copy)" if low else ""))
        return line, low
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return f"source: could not read ({e})", False


def online(hosts=("www.youtube.com", "www.google.com"), timeout=6):
    """True when this PC can reach the internet (a name lookup + a TCP connect to one of `hosts`)."""
    import socket
    for h in hosts:
        try:
            with socket.create_connection((h, 443), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def wait_online(cfg, why="", check=None):
    """2026-12-08 (9z80cTLOxHY): the PC's internet dropped at 30 % of a download; the 3 fallback tries ran in the same minute
    while it was still down and the run ended "YouTube may be offering only 360p" - the wrong cause. Now: no internet -> wait for
    it (config net_wait_minutes, default 15) instead of spending a try. -> True when online (again), False after the wait."""
    import time
    check = check or online
    if check():
        return True
    mins = float(cfg.get("net_wait_minutes", 15))
    print(f"\n  NO INTERNET on this PC{(' (' + why + ')') if why else ''} - waiting up to {mins:.0f} min for it to come back "
          "(the part already downloaded is kept)...", flush=True)
    end = time.time() + mins * 60
    while time.time() < end:
        time.sleep(10)
        if check():
            print("  internet is back - going on", flush=True)
            return True
    return False


NO_NET = ("no internet on this PC (the YouTube servers could not be reached for {mins:.0f} min). Check the internet / Wi-Fi / "
          "VPN and run again - the part already downloaded is kept, the next run goes on from there.")


def fetch_video(url, vid, workdir, cfg, meta=None):
    """Download the stream. With `meta` (from info()), a download that comes out below the best YouTube offers (some fallback
    clients only get 360p) is kept aside while the next strategy tries for the real quality; the best file wins."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    out = workdir / "source.mp4"
    low = workdir / "source_low.mp4"
    if out.exists() and out.stat().st_size > 10_000_000:
        return out
    fmt = video_format(cfg)
    sort = cfg.get("download_sort") or ""        # "res,br": highest resolution, then highest bitrate (any codec)
    tries = _strategies(cfg)
    short = workdir / "source_short.mp4"
    dur = float((meta or {}).get("duration") or 0)
    k, net_waits = 0, 0
    while k < len(tries):
        name, extra = tries[k]
        k += 1
        if k > 1:
            print(f"\n  download failed - trying again with {name} ({k}/{len(tries)})...", flush=True)
        r = subprocess.run(_cmd(cfg, extra) + (["-S", sort] if sort else []) + ["-f", fmt] + SPEED + ["--merge-output-format", "mp4", "--no-playlist",
                                        "-o", str(workdir / "source.%(ext)s"), "--newline", url])
        if r.returncode != 0 and not online():
            # the internet dropped, not YouTube: wait for it and run the SAME way again (yt-dlp goes on from the .part file)
            if net_waits >= 3 or not wait_online(cfg, "the download stopped"):
                raise RuntimeError(NO_NET.format(mins=float(cfg.get("net_wait_minutes", 15))))
            net_waits += 1
            k -= 1
            continue
        if r.returncode == 0 and out.exists():
            print("  " + describe(out)[0], flush=True)
            pe = picture_end(out) if dur else None
            if pe is not None and dur - pe > max(300, 0.1 * dur):
                # 2026-12-08 (h45EbiMwcCI): a 3:32 stream came down with only 0:14 of picture - the run then planned 14 minutes.
                # A broken copy is kept aside (the longest one wins) while the next way is tried for the whole stream.
                from .timeutil import fmt_tc
                print(f"  this copy is BROKEN: its picture ends at {fmt_tc(pe)} of {fmt_tc(dur)} - keeping it aside"
                      + (" and trying the next way for the whole stream" if k < len(tries) else ""), flush=True)
                if not short.exists() or (picture_end(short) or 0) < pe:
                    os.replace(out, short)
                else:
                    out.unlink()
                continue
            why = worse_than_available(out, meta or {}, int(cfg.get("min_height", 720)))
            if why:                                        # also on the LAST try: the end of this function decides (never < min)
                print(f"  this download is {why} - keeping it aside" + (" and trying the next way for the full quality"
                                                                          if k < len(tries) else ""), flush=True)
                if not low.exists() or probe_video(out)[0] > probe_video(low)[0]:
                    os.replace(out, low)
                else:
                    out.unlink()
                continue
            if low.exists():
                low.unlink()
            short.unlink(missing_ok=True)
            return out
    if short.exists() and not low.exists():        # only broken copies came: use the longest (run_stream warns + plans that part)
        os.replace(short, out)
        print("  (no whole copy could be downloaded - using the longest one; run again later for the rest)", flush=True)
        return out
    short.unlink(missing_ok=True)
    lo = int(cfg.get("min_height", 720))
    if low.exists():                               # nothing better came
        if probe_video(low)[0] >= lo - 10:         # above the minimum, only a lower bitrate: use the best copy we got
            os.replace(low, out)
            print("  (the full quality could not be downloaded - using the best copy: " + describe(out)[0] + ")", flush=True)
            return out
        low.unlink()
    best = int((meta or {}).get("best_height") or 0)
    if best and best < lo:
        raise RuntimeError(f"YouTube offers this stream at {best}p at most - below the {lo}p minimum, so it is not used. "
                           f"(To use it anyway on this PC: config.local.json -> {{\"min_height\": {best}}})")
    if not online():
        raise RuntimeError(NO_NET.format(mins=float(cfg.get("net_wait_minutes", 15))))
    raise RuntimeError(f"no {lo}p+ download of this stream after {len(tries)} tries (YouTube may be offering only 360p right now). "
                       "Update yt-dlp (H Labs.bat -> option 8) and run again; if it keeps failing send the first ERROR line." + _hint("")
                       + ytdlp_note())


def fetch_section(url, section, workdir, cfg):
    """Case library: download ONLY [a, b] seconds of the stream (yt-dlp --download-sections) -> workdir/source.mp4."""
    from .timeutil import fmt_tc
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    out = workdir / "source.mp4"
    if out.exists() and out.stat().st_size > 1_000_000:
        return out
    a, b = section
    sect = f"*{fmt_tc(a)}-{fmt_tc(b)}"
    sort = cfg.get("download_sort") or ""
    last = 1
    for _name, extra in _strategies(cfg):
        r = subprocess.run(_cmd(cfg, extra) + (["-S", sort] if sort else []) + ["-f", video_format(cfg)] + SPEED + ["--download-sections", sect,
                           "--merge-output-format", "mp4", "--no-playlist", "-o", str(workdir / "source.%(ext)s"), "--newline", url])
        last = r.returncode
        if r.returncode == 0 and out.exists():
            print("  " + describe(out)[0], flush=True)
            return out
    raise RuntimeError(f"could not download {sect[1:]} of this stream (yt-dlp exit {last}). Update yt-dlp (option 8) and try again."
                       + ytdlp_note())


def fetch_captions(url, workdir, cfg):
    """-> path to json3 auto-captions, or None. Audit 2026-12-05: only the configured client was asked - when YouTube refused
    it (bot check / client broken) the run went to whisper (5-25 min) although another client gets the captions in seconds.
    Now the same fallbacks as the download; the cleaned 'en' track wins over the raw 'en-orig' dump, also from the cache."""
    workdir = Path(workdir)

    def pick():
        if (workdir / "subs.en.json3").exists():
            return workdir / "subs.en.json3"
        return next(iter(sorted(workdir.glob("subs*.json3"))), None)
    got = pick()
    if got:
        return got
    for _name, extra in _strategies(cfg):
        subprocess.run(_cmd(cfg, extra) + ["--skip-download", "--write-auto-subs", "--write-subs", "--sub-langs", "en.*,en",
                                           "--sub-format", "json3", "--no-playlist", "-o", str(workdir / "subs"), url],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        got = pick()
        if got:
            return got
    return None
