"""Case autopilot (2026-12-14): the library feeds every channel on its own.

One run (Studio does it every N hours when it is switched on, or "Run now"; tools/autopilot.py from a terminal):
  1. new livestreams of the court channel (config autopilot.channel) are indexed: captions / the shipped transcript /
     whisper on this PC (the PC's own download in "streams_folder" when it has the stream, else only the audio)
  2. old streams: the shipped Judge Boyd transcripts (data/transcripts) and the streams already in "streams_folder"
     that are not in the library yet, a few per run (each one is one brain call; whisper for a local file)
  3. every channel gets the best FREE cases of its own lane (styles/<id>/style.json "cases"), claimed in the library first
     (atomic: a case is never made twice, by any PC), then queued as that one case in that channel's style
  4. the Excel record is written again: state/library/H Labs case record.xlsx (+ a copy in output/)

Settings: config.local.json "autopilot" (Studio > Case library > Autopilot writes them):
  {"enabled": false, "channel": "https://www.youtube.com/@...", "every_hours": 6, "check_last": 5,
   "backfill_per_run": 8, "max_waiting": 6, "download": false, "download_per_run": 2, "min_free_gb": 60,
   "keep_going": true, "keep_going_minutes": 20, "make_videos": false}
  make_videos false (the default): the autopilot only downloads, indexes and keeps the category libraries - it claims
  and queues nothing; the plan still shows which free case each channel would get.

2026-12-17 (owner: "channel ke sarri videos download kra ur sath sath index chalti rahai ... daily new streams bi"):
  - download on: every new stream and, a few per run, the OLD streams of the channel (newest first, going back) are
    downloaded whole into "streams_folder" (default: <H Labs>/streams), named "<date> <title> [<id>].mp4", and indexed
    from that file. Downloading stops (indexing goes on) while the drive has less than min_free_gb free.
  - the whole channel list (every past livestream) is read once a day; streams not in the library yet are the backlog
    (shipped transcripts first: no whisper needed), so indexing never runs out before the channel does.
  - keep_going: while backlog is left, the next run starts keep_going_minutes later (indexing / downloading only);
    choosing cases for the channels still happens every every_hours.
"""
import json
import shutil
import time
from pathlib import Path

from . import channels, library

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state" / "autopilot.json"
DEFAULTS = {"enabled": False, "channel": "https://www.youtube.com/channel/UCiBt-ijBAoKLiWNwOYogbAQ",   # Judge Stephanie Boyd
            "every_hours": 6, "check_last": 5, "backfill_per_run": 8, "max_waiting": 6,
            "download": False, "download_per_run": 2, "min_free_gb": 60, "keep_going": True, "keep_going_minutes": 20,
            "make_videos": False}       # 2026-12-17 owner: "abhi autopilot pr video edit nah hoo just cases nikalna ha"
LIST_EVERY_H = 24                     # the whole channel list is read again once a day


def settings(cfg):
    return dict(DEFAULTS, **(cfg.get("autopilot") or {}))


def state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(d):
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(d, indent=1), encoding="utf-8")


def route_due(cfg, now=None):
    st = state()
    last = st.get("last_route_ts", st.get("last_run_ts", 0))
    return (now or time.time()) - last >= float(settings(cfg)["every_hours"]) * 3600


def due(cfg, now=None):
    """A full run every every_hours; in between, while old streams are left (keep_going), an index / download run."""
    s = settings(cfg)
    if not s["enabled"]:
        return False
    if route_due(cfg, now):
        return True
    st = state()
    return bool(s.get("keep_going") and st.get("more") and
                (now or time.time()) - st.get("last_run_ts", 0) >= float(s.get("keep_going_minutes", 20)) * 60)


def streams_folder(cfg):
    f = str(cfg.get("streams_folder") or "").strip().strip('"')
    return Path(f) if f else ROOT / "streams"


def free_gb(path):
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free / 1e9
    except OSError:
        return 0.0


def channel_list(cfg, s, ui=print, now=None):
    """Every past livestream of the court channel, newest first; read again once a day (kept in state)."""
    st = state()
    cl = st.get("channel_list") or {}
    if cl.get("channel") == s["channel"] and (now or time.time()) - cl.get("ts", 0) < LIST_EVERY_H * 3600 and cl.get("streams"):
        return cl["streams"]
    found = library.channel_streams(s["channel"], cfg, None)
    ui(f"channel list: {len(found)} livestream(s)")
    st = state()
    st["channel_list"] = {"channel": s["channel"], "ts": now or time.time(), "streams": found}
    _save_state(st)
    return found


DL_TRIES, DL_REST_DAYS = 3, 7          # a stream that failed 3 runs in a row rests a week (never blocks the rest)


def _clean_leftovers(folder, vid):
    """Empty / half files of a failed try ("The downloaded file is empty" leaves a 0-byte file yt-dlp then trusts)."""
    for p in Path(folder).glob(f"*[[]{vid}[]]*"):
        try:
            if p.suffix in (".part", ".ytdl", ".temp") or ".part-Frag" in p.name or (p.is_file() and p.stat().st_size == 0):
                p.unlink()
        except OSError:
            pass


def dl_resting(vid):
    """True while a stream that keeps failing rests (DL_TRIES fails, then DL_REST_DAYS days)."""
    d = (state().get("dl_failed") or {}).get(vid) or {}
    return int(d.get("n", 0)) >= DL_TRIES and time.time() - float(d.get("ts", 0)) < DL_REST_DAYS * 86400


BOT_PAUSE_H = 6                        # YouTube's "Sign in to confirm you're not a bot": all downloads rest this long


class BotCheck(library.LibraryError):
    """YouTube's bot check: the PC's IP is held back for a while; no stream is to blame."""


def pause_downloads(hours=BOT_PAUSE_H):
    st = state()
    st["dl_paused_until"] = time.time() + hours * 3600
    _save_state(st)
    return st["dl_paused_until"]


def downloads_paused():
    """-> the time downloads may start again, or 0."""
    t = float(state().get("dl_paused_until") or 0)
    return t if t > time.time() else 0


def _dl_mark(vid, why=None):
    st = state()
    m = st.get("dl_failed") or {}
    if why is None:
        m.pop(vid, None)
    else:
        d = m.get(vid) or {}
        n = int(d.get("n", 0)) + 1 if time.time() - float(d.get("ts", 0)) < DL_REST_DAYS * 86400 else 1
        m[vid] = {"n": n, "ts": time.time(), "error": str(why)[:200]}
    st["dl_failed"] = m
    _save_state(st)


def download_stream(f, cfg, ui=print):
    """The whole stream into the streams folder ("<date> <title> [<id>].mp4"). -> Path, or None when it is already there.
    Report 2026-12-18 (_tlorTamUCE): "The downloaded file is empty" on the one try there was. Now: the same fallback clients
    as a normal run, then a last try without the 10 MB pieces / parallel fragments; leftovers are removed between tries."""
    import subprocess
    from . import download
    if library.local_media(f["id"], dict(cfg, streams_folder=str(streams_folder(cfg))), f.get("title", "")):
        return None
    folder = streams_folder(cfg)
    folder.mkdir(parents=True, exist_ok=True)
    ui(f"downloading {f.get('title', '')[:70] or f['id']} ...")
    tries = [(n, e, download.SPEED) for n, e in download._strategies(cfg)]
    tries.append(("plain download (no speed-up)", tries[-1][1] if len(tries) > 1 else None, []))
    tail = []
    for k, (name, extra, speed) in enumerate(tries):
        if k:
            ui(f"  download failed ({tail[0] if tail else '?'}) - trying again: {name} ({k + 1}/{len(tries)})")
        _clean_leftovers(folder, f["id"])
        r = subprocess.run(download._cmd(cfg, extra) + ["-f", download.video_format(cfg)] + speed +
                           ["--merge-output-format", "mp4", "--no-playlist", "--newline",
                            "-o", str(folder / "%(upload_date)s %(title).80B [%(id)s].%(ext)s"), f["url"]],
                           capture_output=True, text=True, timeout=8 * 3600)
        got = library.local_media(f["id"], dict(cfg, streams_folder=str(folder)), "")
        if not r.returncode and got and Path(got).stat().st_size > 0:
            _dl_mark(f["id"])
            return got
        err = (r.stderr or "").strip().splitlines()
        tail = [ln for ln in err if "ERROR" in ln][-1:] or err[-1:]
        if "Sign in to confirm" in (r.stderr or ""):
            # 2026-12-19 (ymgR_-TNu0s): YouTube's bot check is about this PC's IP, not the stream - every download pauses
            _clean_leftovers(folder, f["id"])
            until = pause_downloads()
            raise BotCheck(f"YouTube asks this PC to 'confirm you're not a bot' - downloads paused until "
                           f"{time.strftime('%H:%M', time.localtime(until))} (indexing goes on). {tail[0][:80] if tail else ''}")
        if "Private video" in (r.stderr or "") or "members" in (r.stderr or "").lower():
            break                                   # no other client gets past these
    _clean_leftovers(folder, f["id"])
    _dl_mark(f["id"], tail)
    raise library.LibraryError(f"{f['id']}: download failed after {k + 1} tries: {tail}")


def _in_library():
    return {p.stem for p in (library.LOCAL / "streams").glob("*.json")}


def backlog(cfg, channel_streams=None):
    """Old streams to index, cheapest first: shipped transcripts, then this PC's own downloaded files, then every other
    stream of the channel list (whisper on the download / the audio)."""
    from .transcript import BUNDLED
    have, out = _in_library(), []
    try:
        idx = json.loads((BUNDLED / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        idx = {}
    for vid, info in sorted(idx.items(), key=lambda kv: str(kv[1].get("date", "")), reverse=True):
        if vid not in have:
            out.append({"id": vid, "url": f"https://www.youtube.com/watch?v={vid}", "why": "shipped transcript"})
    folder = str(streams_folder(cfg))
    if folder and Path(folder).is_dir():
        import re
        for p in sorted(Path(folder).rglob("*")):
            m = re.search(r"\[([\w-]{11})\]", p.name) if p.suffix.lower() in library.MEDIA_EXT else None
            if m and m.group(1) not in have and all(o["id"] != m.group(1) for o in out):
                out.append({"id": m.group(1), "url": f"https://www.youtube.com/watch?v={m.group(1)}", "why": f"on this PC: {p.name}"})
    seen = {o["id"] for o in out}
    for f in channel_streams or []:
        if f["id"] not in have and f["id"] not in seen:
            out.append({"id": f["id"], "url": f["url"], "title": f.get("title", ""), "why": "channel"})
            seen.add(f["id"])
    return out


def run(cfg, add_job=None, waiting=0, ui=print, plan_only=False, force_route=False):
    """One autopilot run. add_job(url, style, mode, options) -> queues a job (Studio); None = claim nothing, only plan.
    waiting = autopilot jobs still queued (no new ones while max_waiting are waiting). -> summary dict"""
    s = settings(cfg)
    out = {"time": time.strftime("%Y-%m-%d %H:%M"), "new_streams": 0, "backfilled": 0, "downloaded": 0, "queued": [],
           "errors": [], "plan": [], "left": 0}
    lanes = channels.profiles()
    do_route = route_due(cfg) or plan_only or force_route
    cfg = dict(cfg, streams_folder=str(streams_folder(cfg)))      # downloads land where local_media() looks

    def err(where, e):
        out["errors"].append(f"{where}: {str(e).splitlines()[0][:160] if str(e) else repr(e)}")

    dl_left = int(s.get("download_per_run", 2)) if s.get("download") else 0

    def fetch(f):
        """download on: the whole stream first (indexing then uses that file), while the drive has room."""
        nonlocal dl_left
        if dl_left <= 0 or dl_resting(f["id"]):
            return
        until = downloads_paused()
        if until:
            if not out.get("dl_paused"):
                out["dl_paused"] = True
                err("download", f"paused until {time.strftime('%H:%M', time.localtime(until))} - YouTube's bot check "
                                "(indexing goes on; fewer streams per run helps)")
            dl_left = 0
            return
        gb = free_gb(cfg["streams_folder"])
        if gb < float(s.get("min_free_gb", 60)):
            if not out.get("disk_full"):
                out["disk_full"] = True
                err("download", f"only {gb:.0f} GB free on the streams drive (min {s.get('min_free_gb', 60)} GB) - "
                                "downloads wait, indexing goes on")
            dl_left = 0
            return
        try:
            if download_stream(f, cfg, ui):
                out["downloaded"] += 1
                dl_left -= 1
        except BotCheck as e:
            out["dl_paused"] = True
            dl_left = 0
            err("download", e)
        except Exception as e:  # noqa - one stream never stops the run
            err(f["id"], e)

    if not plan_only:
        allst = []
        # 1. new livestreams (the newest check_last): downloaded (download on) and indexed
        if s["channel"]:
            try:
                allst = channel_list(cfg, s, ui)
                fresh = library.channel_streams(s["channel"], cfg, int(s["check_last"]))
                known = {f["id"] for f in allst}
                allst = [f for f in fresh if f["id"] not in known] + allst
                have = _in_library()
                for f in fresh:
                    if f["id"] in have:
                        continue
                    ui(f"new stream: {f['title'][:80] or f['id']}")
                    fetch(f)
                    try:
                        library.index_stream(f["url"], cfg, ui=ui, whisper=True)
                        out["new_streams"] += 1
                    except Exception as e:  # noqa - one stream never stops the run
                        err(f["id"], e)
            except Exception as e:  # noqa - offline / channel moved: the old streams still feed the channels
                err("channel list", e)
        # 2. old streams: downloads (newest first, going back) and indexing, a few per run
        if dl_left > 0:
            for f in allst:
                if dl_left <= 0:
                    break
                fetch(f)
        todo = backlog(cfg, allst)
        n = int(s["backfill_per_run"])
        for b in todo[:n]:
            ui(f"old stream ({b['why']}): {b['id']}")
            try:
                library.index_stream(b["url"], cfg, ui=ui, whisper=True)
                out["backfilled"] += 1
            except Exception as e:  # noqa
                err(b["id"], e)
        out["left"] = max(0, len(todo) - n)
        if s.get("download"):
            out["left_to_download"] = sum(
                1 for f in allst if not library.local_media(f["id"], cfg, f.get("title", "")))
    if not do_route:
        st = state()
        st.update(last_run_ts=time.time(), more=bool(out["left"] or out.get("left_to_download")) and not out.get("disk_full"),
                  last_index=out)
        _save_state(st)
        return out
    # 3. route free cases to the channels
    streams, claims = library.load_all()
    rows = library.table(streams, claims)
    room = max(0, int(s["max_waiting"]) - int(waiting))
    quota = {k: v["per_cycle"] for k, v in lanes.items()}
    plan = channels.route(rows, lanes, quota=quota, done=channels.counts(claims))
    out["plan"] = [{"case": r["id"], "channel": lanes[sid]["name"], "style": sid, "category": r.get("category"),
                    "hearing": r.get("hearing", ""), "score": r.get("score"), "name": r.get("name"), "link": r.get("link")}
                   for r, sid in plan]
    if add_job and not plan_only and not s.get("make_videos"):
        ui("make videos is off - cases are only found and listed (the plan shows what each channel would get)")
    if add_job and not plan_only and s.get("make_videos"):
        from .access import pc_name
        for r, sid in plan:
            if room <= 0:
                ui("queue already holds enough autopilot cases - the rest waits for the next run")
                break
            try:
                if not library.claim(r["id"], sid, "autopilot", pc_name()):
                    continue                                        # another PC took it a moment ago
            except Exception as e:  # noqa
                out["errors"].append(f"claim {r['id']}: {str(e)[:160]}")
                continue
            add_job(r["url"], sid, "asis", {"voice": True, "watermark": True, "cleanup": True,
                                             "section": f"{r['in']}-{r['out']}", "autopilot": True})
            out["queued"].append({"case": r["id"], "channel": lanes[sid]["name"], "category": r.get("category"),
                                  "name": r.get("name")})
            ui(f"queued for {lanes[sid]['name']}: {r.get('name')} ({r.get('category')}, {r.get('hearing', '')}, score {r.get('score')})")
            room -= 1
    # 4. the record
    try:
        streams, claims = library.load_all()
        p = channels.record(streams, claims, lanes=lanes)
        out["record"] = str(p)
        try:
            (ROOT / "output").mkdir(exist_ok=True)
            shutil.copyfile(p, ROOT / "output" / p.name)
        except OSError as e:                                      # open in Excel right now: the copy waits for the next run
            out["errors"].append(f"record copy: {e}")
    except Exception as e:  # noqa
        out["errors"].append(f"record: {str(e)[:160]}")
    # 5. the category libraries: every category's free cases, best first (Excel + one JSON a category)
    try:
        streams, claims = library.load_all()
        out["categories"] = channels.category_libraries(streams, claims)
        try:
            (ROOT / "output").mkdir(exist_ok=True)
            shutil.copyfile(library.LOCAL / "categories" / "H Labs category libraries.xlsx",
                            ROOT / "output" / "H Labs category libraries.xlsx")
        except OSError as e:                                      # open in Excel: the copy waits for the next run
            out["errors"].append(f"category libraries copy: {e}")
    except Exception as e:  # noqa
        out["errors"].append(f"category libraries: {str(e)[:160]}")
    if not plan_only:
        st = state()
        hist = (st.get("history") or [])[-29:] + [{k: out.get(k) for k in ("time", "new_streams", "backfilled", "downloaded",
                                                                            "queued", "errors", "left")}]
        st.update(last_run_ts=time.time(), last_route_ts=time.time(), last=out, history=hist,
                  more=bool(out["left"] or out.get("left_to_download")) and not out.get("disk_full"))
        _save_state(st)
    return out
