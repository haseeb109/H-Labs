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
   "backfill_per_run": 8, "max_waiting": 6}
"""
import json
import shutil
import time
from pathlib import Path

from . import channels, library

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state" / "autopilot.json"
DEFAULTS = {"enabled": False, "channel": "https://www.youtube.com/channel/UCiBt-ijBAoKLiWNwOYogbAQ",   # Judge Stephanie Boyd
            "every_hours": 6, "check_last": 5, "backfill_per_run": 8, "max_waiting": 6}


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


def due(cfg, now=None):
    s = settings(cfg)
    if not s["enabled"]:
        return False
    last = state().get("last_run_ts", 0)
    return (now or time.time()) - last >= float(s["every_hours"]) * 3600


def _in_library():
    return {p.stem for p in (library.LOCAL / "streams").glob("*.json")}


def backlog(cfg):
    """Old streams this PC can index without YouTube captions: shipped transcripts + its own downloaded files."""
    from .transcript import BUNDLED
    have, out = _in_library(), []
    try:
        idx = json.loads((BUNDLED / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        idx = {}
    for vid, info in sorted(idx.items(), key=lambda kv: str(kv[1].get("date", "")), reverse=True):
        if vid not in have:
            out.append({"id": vid, "url": f"https://www.youtube.com/watch?v={vid}", "why": "shipped transcript"})
    folder = str(cfg.get("streams_folder") or "").strip().strip('"')
    if folder and Path(folder).is_dir():
        import re
        for p in sorted(Path(folder).rglob("*")):
            m = re.search(r"\[([\w-]{11})\]", p.name) if p.suffix.lower() in library.MEDIA_EXT else None
            if m and m.group(1) not in have and all(o["id"] != m.group(1) for o in out):
                out.append({"id": m.group(1), "url": f"https://www.youtube.com/watch?v={m.group(1)}", "why": f"on this PC: {p.name}"})
    return out


def run(cfg, add_job=None, waiting=0, ui=print, plan_only=False):
    """One autopilot run. add_job(url, style, mode, options) -> queues a job (Studio); None = claim nothing, only plan.
    waiting = autopilot jobs still queued (no new ones while max_waiting are waiting). -> summary dict"""
    s = settings(cfg)
    out = {"time": time.strftime("%Y-%m-%d %H:%M"), "new_streams": 0, "backfilled": 0, "queued": [], "errors": [], "plan": []}
    lanes = channels.profiles()
    if not plan_only:
        # 1. new livestreams
        if s["channel"]:
            try:
                found = library.channel_streams(s["channel"], cfg, int(s["check_last"]))
                have = _in_library()
                for f in found:
                    if f["id"] in have:
                        continue
                    ui(f"new stream: {f['title'][:80] or f['id']}")
                    try:
                        library.index_stream(f["url"], cfg, ui=ui, whisper=True)
                        out["new_streams"] += 1
                    except Exception as e:  # noqa - one stream never stops the run
                        out["errors"].append(f"{f['id']}: {str(e).splitlines()[0][:160] if str(e) else repr(e)}")
            except Exception as e:  # noqa - offline / channel moved: the old streams still feed the channels
                out["errors"].append(f"channel list: {str(e).splitlines()[0][:160] if str(e) else repr(e)}")
        # 2. old streams, a few per run
        for b in backlog(cfg)[: int(s["backfill_per_run"])]:
            ui(f"old stream ({b['why']}): {b['id']}")
            try:
                library.index_stream(b["url"], cfg, ui=ui, whisper=True)
                out["backfilled"] += 1
            except Exception as e:  # noqa
                out["errors"].append(f"{b['id']}: {str(e).splitlines()[0][:160] if str(e) else repr(e)}")
    # 3. route free cases to the channels
    streams, claims = library.load_all()
    rows = library.table(streams, claims)
    room = max(0, int(s["max_waiting"]) - int(waiting))
    quota = {k: v["per_cycle"] for k, v in lanes.items()}
    plan = channels.route(rows, lanes, quota=quota, done=channels.counts(claims))
    out["plan"] = [{"case": r["id"], "channel": lanes[sid]["name"], "style": sid, "category": r.get("category"),
                    "hearing": r.get("hearing", ""), "score": r.get("score"), "name": r.get("name"), "link": r.get("link")}
                   for r, sid in plan]
    if add_job and not plan_only:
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
    if not plan_only:
        st = state()
        hist = (st.get("history") or [])[-29:] + [{k: out[k] for k in ("time", "new_streams", "backfilled", "queued", "errors")}]
        _save_state({"last_run_ts": time.time(), "last": out, "history": hist})
    return out
