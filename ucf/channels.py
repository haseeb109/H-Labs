"""Channel lanes (2026-12-14): every channel (editing style) has its OWN case categories, so the case library feeds each
channel the cases that fit it and no case is ever made twice (library claims).

A style's lane lives in its style.json:
    "cases": {"categories": ["DWI & Traffic", "Drugs"],          # library categories this channel takes ("*" = any)
              "hearings":   ["Plea & sentencing", "Probation violation"],   # hearing types ("*" = any)
              "min_score": 5, "min_minutes": 8, "max_minutes": 60,
              "per_cycle": 1,                                     # cases the autopilot queues for it each time it runs
              "lead": "category",                                 # or "hearing": the lane is led by its hearing types
              "lane": "one line: what this channel is about"}
No "cases" block / "enabled": false -> the autopilot never picks cases for that style (an editor still can, by hand).

route() picks, for each channel, the best free cases of ITS lane: higher score first, then the newest stream. A case that fits
several channels goes to the one whose lane lists its category / hearing first, then to the channel with fewer cases so far.
record() writes the Excel record: which case went to which channel, counts per category x channel.
"""
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_HEARINGS = {"Status / setting"}        # a reset / setting is never a video unless a lane asks for it by name


def profiles():
    """{style_id: lane} for every style whose style.json has an enabled "cases" block."""
    out = {}
    for f in sorted((ROOT / "styles").glob("*/style.json")):
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        c = s.get("cases")
        if not isinstance(c, dict) or c.get("enabled") is False:
            continue
        out[f.parent.name] = {"name": s.get("name", f.parent.name), "categories": list(c.get("categories") or ["*"]),
                              "hearings": list(c.get("hearings") or ["*"]), "min_score": float(c.get("min_score", 5)),
                              "min_minutes": float(c.get("min_minutes", 6)), "max_minutes": float(c.get("max_minutes", 90)),
                              "per_cycle": int(c.get("per_cycle", 1)), "lane": str(c.get("lane", "")),
                              "lead": str(c.get("lead", "category"))}
    return out


def fit(case, lane):
    """-> a number (bigger = better fit) or None when the case is not this channel's."""
    cat, hear = case.get("category", ""), case.get("hearing", "")
    cats, hears = lane["categories"], lane["hearings"]
    if "*" not in cats and cat not in cats:
        return None
    if hear and "*" not in hears and hear not in hears:
        return None
    if hear in SKIP_HEARINGS and hear not in hears:
        return None
    try:
        score, mins = float(case.get("score") or 0), float(case.get("minutes") or 0)
    except (TypeError, ValueError):
        return None
    if score < lane["min_score"] or not lane["min_minutes"] <= mins <= lane["max_minutes"]:
        return None
    f = score
    if cat in cats:
        f += 2 if cats.index(cat) == 0 else 1
    if hear and hear in hears:
        f += 1 if hears.index(hear) == 0 else 0.5
    return f


def primary(case, lane):
    """The case is what this channel is FOR: its first category (or any, "*"); a lane with "lead": "hearing" (Overruled:
    probation violations of every offence) is led by its hearing types instead."""
    cats, hears = lane["categories"], lane["hearings"]
    if lane.get("lead") == "hearing":
        return "*" in hears or case.get("hearing") in hears
    return cats[0] == "*" or case.get("category") == cats[0]


def counts(claims):
    """Cases each style has had so far: {style: n}."""
    n = {}
    for c in claims.values():
        n[c.get("style", "?")] = n.get(c.get("style", "?"), 0) + 1
    return n


def route(rows, lanes, quota=None, done=None):
    """rows: library.table(...) rows. -> [(row, style)] for free cases only, at most quota[style] (else lane per_cycle) each."""
    quota = dict(quota or {k: v["per_cycle"] for k, v in lanes.items()})
    done = dict(done or {})
    free = [r for r in rows if not r.get("claim")]
    free.sort(key=lambda r: str(r.get("date") or ""), reverse=True)
    free.sort(key=lambda r: -float(r.get("score") or 0))           # stable: score first, newest stream first inside a score
    picked, taken, used = [], {k: 0 for k in lanes}, set()
    for first_pass in (True, False):            # 1: each channel's OWN lane first (its first category / first hearing)
        for r in free:                          # 2: what is left over fills a channel from its other categories
            if r["id"] in used:
                continue
            best = []
            for sid, lane in lanes.items():
                if taken[sid] >= quota.get(sid, 0):
                    continue
                if first_pass and not primary(r, lane):
                    continue
                f = fit(r, lane)
                if f is not None:
                    best.append((-f, done.get(sid, 0) + taken[sid], sid))
            if best:
                sid = min(best)[2]
                picked.append((r, sid))
                used.add(r["id"])
                taken[sid] += 1
            if all(taken[k] >= quota.get(k, 0) for k in lanes):
                return picked
    return picked


def lanes_for(row, lanes):
    """Every channel a case would fit (for the Studio table / record), best first."""
    out = [(fit(row, ln), sid) for sid, ln in lanes.items()]
    return [lanes[s]["name"] for f, s in sorted((x for x in out if x[0] is not None), reverse=True)]


def record(streams, claims, path=None, lanes=None):
    """The Excel case record: Summary (category x channel), Cases (every case, its channel), Streams. -> path."""
    from . import xlsx
    from .library import CATEGORIES, LOCAL
    from .case_types import HEARINGS
    lanes = lanes if lanes is not None else profiles()
    names = {}
    for f in (ROOT / "styles").glob("*/style.json"):
        try:
            names[f.parent.name] = json.loads(f.read_text(encoding="utf-8")).get("name", f.parent.name)
        except (OSError, ValueError):
            pass
    path = Path(path or LOCAL / "H Labs case record.xlsx")
    rows, streams = [], sorted(streams, key=lambda s: str(s.get("date", "")), reverse=True)
    for s in streams:
        for c in s.get("cases", []):
            cl = claims.get(c.get("id")) or {}
            ch = names.get(cl.get("style"), cl.get("style", "")) if cl else ""
            rows.append([s.get("date", ""), s.get("title", ""), c.get("id", ""), c.get("name", ""), c.get("charge", ""),
                         c.get("category", ""), c.get("hearing", ""), c.get("score", ""), c.get("minutes", ""),
                         c.get("in", ""), c.get("out", ""), "taken" if cl else "free", ch, cl.get("editor", ""),
                         cl.get("pc", ""), cl.get("date", ""), ", ".join(lanes_for(c, lanes)), c.get("story", ""), c.get("link", "")])
    chans = sorted({r[12] for r in rows if r[12]} | {ln["name"] for ln in lanes.values()})
    summary = []
    for cat in list(CATEGORIES):
        mine = [r for r in rows if r[5] == cat]
        summary.append([cat, len(mine), sum(1 for r in mine if r[11] == "free")] + [sum(1 for r in mine if r[12] == ch) for ch in chans])
    summary.append(["TOTAL", len(rows), sum(1 for r in rows if r[11] == "free")] + [sum(1 for r in rows if r[12] == ch) for ch in chans])
    by_hear = []
    for h in list(HEARINGS):
        mine = [r for r in rows if r[6] == h]
        by_hear.append([h, len(mine), sum(1 for r in mine if r[11] == "free")] + [sum(1 for r in mine if r[12] == ch) for ch in chans])
    lane_rows = [[ln["name"], sid, ", ".join(ln["categories"]), ", ".join(ln["hearings"]), ln["min_score"], ln["per_cycle"],
                  sum(1 for r in rows if r[12] == ln["name"]),
                  sum(1 for s in streams for c in s.get("cases", []) if not claims.get(c.get("id")) and fit(c, ln) is not None),
                  ln["lane"]] for sid, ln in lanes.items()]
    xlsx.write(path, [
        (f"Summary {time.strftime('%Y-%m-%d')}", ["Category", "Cases found", "Still free"] + [f"Made for {c}" for c in chans], summary),
        ("By hearing", ["Hearing", "Cases found", "Still free"] + [f"Made for {c}" for c in chans], by_hear),
        ("Channels", ["Channel", "Style id", "Categories", "Hearings", "Min score", "Per autopilot run", "Cases made",
                      "Free cases that fit", "Lane"], lane_rows),
        ("Cases", ["Stream date", "Stream", "Case id", "Defendant", "Charge", "Category", "Hearing", "Score", "Minutes", "In",
                   "Out", "Status", "Channel", "Editor", "PC", "Taken on", "Fits channels", "Story", "Link"], rows),
        ("Streams", ["Date", "Title", "Stream id", "Cases", "Indexed", "Link"],
         [[s.get("date", ""), s.get("title", ""), s.get("id", ""), len(s.get("cases", [])), s.get("indexed", ""), s.get("url", "")]
          for s in streams]),
    ])
    return path
