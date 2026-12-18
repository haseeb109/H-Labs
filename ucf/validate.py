"""Programmatic version of the master prompt's FINAL LINE checklist.
validate(plan, stream_len, segs=None, cfg=None) -> (errors, warnings). Errors block the render."""
import json
import re

from . import timeline as TL
from . import validate_v10 as V10
from . import vo as V
from .config import style_path
from .timeutil import parse_tc, fmt_dur, fmt_tc

HOOK_BANNED = [r"cause number", r"\b20\d\d\s?cr\s?\d+", r"the court is calling", r"state versus", r"state vs",
               r"parties announce", r"for the record", r"\bdiscovery\b", r"wave the reading", r"any objection",
               r"off the record", r"may i approach", r"raise your right hand", r"do you solemnly swear",
               r"\bplea\b", r"\bpleas\b", r"\bplea cap", r"\bscheduling\b", r"\breset\b"]
ADJ_LABELS = {"monster", "cocky", "arrogant", "heartless", "shocking", "evil", "crazy", "rude", "brazen",
              "entitled", "angry", "insane", "disrespectful", "clueless", "cold", "ruthless", "dangerous",
              "vile", "disgusting", "unhinged", "delusional", "stubborn"}
APPEARANCE = ["tattoo", "hair", "weight", "overweight", "fat ", "skinny", "outfit", "clothes", "clothing", "dress"]
ACRONYMS = {"DWI", "DUI", "DNA", "USA", "TV", "CPS", "ICE", "FBI", "DA", "AI", "MRI", "THC", "PTSD", "OMG"}
STOP = set("a an the and or of to in on at for with from by is are was were be been it its this that his her their "
           "he she they him them as but not no so then than into over after before up down out off".split())
EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF]")
VAGUE_Q = [r"what will the judge", r"what happens", r"what does the judge", r"will the judge decide",
           r"what is the outcome", r"what will happen"]
RULE_LEAK = [r"RULES\s*\(do not print", r"never list the hook", r"5-8 chapters only", r"story beats",
             r"first at 00:00", r"one chapter minimum"]


# "cause number" alone is not a call-out: in a ruling the judge reads the causes of the SAME case ("the court is finding
# violations ... in cause number 49 true", 2026-11-23 Bexar run: the whole video failed on that line). A call-out names a case
# that is being called / announced; a finding / plea / paragraph sentence is part of this case.
_CALL_STRONG = re.compile(r"\b(court is calling|now calling|calling (the )?(case|cause|matter|number)|parties announce|"
                          r"call(ing)? cause (no|number))\b", re.I)
_CALL_CAUSE = re.compile(r"\bcause (no|number)\b", re.I)
_CALL_CONTEXT = re.compile(r"\b(calling|call|state of texas (versus|vs|v)\b|state (versus|vs)\b|announce|ready|present for)", re.I)
_NOT_CALL = re.compile(r"\b(true|not true|finding|finds|found|violat\w*|paragraph|plead\w*|plea|motion|revok\w*|adjudicat\w*|"
                       r"sentenc\w*|probation|condition)\b", re.I)


from . import judges as J

# a case START, any known court (no judge chosen / found): "calling", "State of Ohio versus", "case number", "we're here on" ...
_IN_CALL = J._rx(J._GENERIC)
_STRICT_CALL = re.compile(r"\bcalling\b|\bCR\s?\d{3,}|\bcause (no|number)", re.I)


def calls_cases(segs, n_used=0, rx=_STRICT_CALL):
    """True when this court announces its cases the way the IN rule expects (`rx`: the chosen judge's call-out, else
    "calling CR####"). A court that never says it (1 call-out in a 1:38 stream) cannot satisfy the rule - a warning there."""
    hits = sum(1 for x in segs or [] if rx.search(x.get("text") or ""))
    return hits >= max(2, n_used // 2)


def is_callout(text, cfg=None):
    """True when a transcript line calls / announces a (new) case, not when it only mentions a cause number.
    With a judge chosen (cfg _judge) that judge's own call-out words decide (Boyd: the original rule below)."""
    t = text or ""
    nc = J.new_case_re(cfg)
    if nc is not None:
        return bool(nc.search(t))
    if _CALL_STRONG.search(t):
        return True
    return bool(_CALL_CAUSE.search(t) and _CALL_CONTEXT.search(t) and not _NOT_CALL.search(t))


def _tc(v, where, errs):
    try:
        return parse_tc(v)
    except (TypeError, ValueError):
        errs.append(f"{where}: bad timecode {v!r}")
        return None


def _words_clean(t):
    return [w.strip(".,!?\"'()[]:;") for w in t.split() if re.search(r"[A-Za-z0-9]", w)]


def _title_halves(title):
    if " — " in title:
        a, b = title.split(" — ", 1)
        return a.strip(), b.strip()
    return title.strip(), ""


def _caps_words(t):
    out = []
    for w in re.findall(r"[A-Za-z][A-Za-z'’]+", t):
        if len(w) >= 3 and w.isupper() and w not in ACRONYMS:
            out.append(w)
    return out


# words in a case "name" that are not a person's name ("Unnamed female defendant", "Kevin Rodriguez (counsel appointment)")
_NAME_GENERIC = {"unnamed", "unknown", "female", "male", "defendant", "defendants", "counsel", "appointment", "attorney",
                 "state", "versus", "juvenile", "minor", "case", "hearing", "probation", "plea", "bond", "jury", "trial"}


def _clean_name(name):
    """'Kevin Rodriguez (counsel appointment)' -> 'kevin rodriguez'; 'Mr. Satanawa' -> 'mr satanawa'."""
    n = re.sub(r"\(.*?\)", " ", str(name or "")).lower()
    return " ".join(re.sub(r"[^\w\s'-]", " ", n).split())


def names_other(text_low, other_name, mine):
    """Does this VO text name the OTHER case's person? Full name, or their surname - unless someone IN this video has the same
    surname (two Vasquez cases on one docket) or the 'name' is only generic words ('Unnamed female defendant')."""
    nm = _clean_name(other_name)
    toks = [x for x in nm.split() if len(x) >= 4 and x not in _NAME_GENERIC]
    last = toks[-1] if toks and toks[-1] not in mine else None
    return bool((len(toks) >= 2 and re.search(r"\b" + re.escape(nm) + r"\b", text_low))
                or (last and re.search(r"\b" + re.escape(last) + r"\b", text_low)))


def _doc_fill_vo(v, cases):
    """Documentary styles ask the brain for many doc fields and it sometimes leaves vo1 / vo_final / a bridge empty
    (2026-11-23: case_file_doc run failed 3 tries on 'vo1 is empty'). Fill them from the doc / case text it did write."""
    d = v.get("doc") or {}
    c0 = cases[0] if cases else {}
    def put(key, *cands):
        cur = (v.get(key) or {}).get("text", "") if isinstance(v.get(key), dict) else ""
        if cur.strip():
            return
        for t in cands:
            t = t.get("text", "") if isinstance(t, dict) else (t or "")
            if isinstance(t, str) and t.strip():
                v[key] = {"text": t.strip(), "auto": True}
                return
    put("vo1", d.get("backstory"), d.get("cold_open"), " ".join(x for x in (c0.get("story"), c0.get("question")) if x))
    put("vo_final", d.get("impact_quote") and f"{d.get('impact_quote')} {d.get('tagline') or ''}",
        " ".join(x for x in (c0.get("ends_on"), "What would you have done? Tell us in the comments.") if x))
    if isinstance(v.get("vo_final"), dict) and "?" not in v["vo_final"].get("text", ""):
        v["vo_final"]["text"] += " What would you have done? Tell us in the comments."
    brs = {b.get("after_case_id"): b for b in v.get("bridges", []) if isinstance(b, dict)}
    for a, b in zip(cases, cases[1:]):
        if not (brs.get(a["id"]) or {}).get("text", "").strip():
            t = f"{a.get('ends_on') or 'That case is decided.'} Next, {b.get('name', 'another defendant')}: {b.get('charge') or b.get('what_it_is') or 'a new case'}."
            v.setdefault("bridges", [])
            v["bridges"] = [x for x in v["bridges"] if x.get("after_case_id") != a["id"]] + [{"after_case_id": a["id"], "text": t, "auto": True}]


# Documentary styles (renderer "doc"): the renderer only needs the case range, the hook window and text it can fall back from,
# so the packaging rules written for the classic channels (VO word bands, title banks, chapters, quiz, thumbnail text,
# overlay counts) are reported but never block a video there (2026-11-24: a 19 min case was lost after 9 brain calls over
# "vo1 is 20 words"). What still blocks: the case itself (range, call-out, ruling) and a video that points at the wrong case.
_DOC_HARD_VIDEO = re.compile(r"needs 1-5 cases|unknown/invalid case ids|only 'used' cases|is already in video|"
                             r"V-01 mode all = exactly one case|names '.*' who is NOT in this video")


def doc_split(errs):
    """-> (blocking, not blocking) for the documentary renderer."""
    hard, soft = [], []
    for e in errs:
        # "video 1: ..." and "video 1 [karma]: T-03 ..." (title rules carry the title's style; 2026-11-25 they stayed
        # blocking and a 19 min case went through 3 attempts again)
        video_level = re.match(r"video [^:]*:", e) and not _DOC_HARD_VIDEO.search(e)
        overlay = re.search(r"\boverlay\b.*: O-0\d|: O-0\d ", e)
        (soft if video_level or overlay else hard).append(e)
    return hard, soft


# A case whose packaging still broke only title / overlay rules after every brain attempt is accepted (mode all,
# plan["soft_ok_cases"]): an 18 min case was lost over one title without a CAPS word (2026-12-02, report #4).
SOFT_RULE = re.compile(r"\]: T-\d\d|: T-\d\d |\bO-0\d\b")


def soft_only(errs):
    return bool(errs) and all(SOFT_RULE.search(e) for e in errs)


# 30 / 60 min bundles (2026-12-03): one long video stopped over a title without a CAPS word, a 42-word VO line and two bridges
# sharing 5 words after every brain round. Those are wording rules (the video still plays right): after all rounds they are
# accepted and listed for a check before upload. Case times, phases order, chapters, VO missing etc. stay blocking.
BUNDLE_SOFT = re.compile(r"\]: T-\d\d|: T-\d\d |\bO-0\d\b|words, must be \d+-\d+ \(real count\)|share a 5-word run"
                         r"|thumbnail text .* repeats the (primary )?title")


def bundle_soft(errs):
    """-> (blocking, accepted) for a bundle plan after the last brain round."""
    hard = [e for e in errs if not BUNDLE_SOFT.search(e)]
    return hard, [e for e in errs if BUNDLE_SOFT.search(e)]


def autofix(plan, segs=None, cfg=None):
    """Mechanical repairs the brain keeps getting wrong (no wording changed) -> list of notes.
    - C-02 phases out of time order: sorted by time
    - a case of a video with no chapter: one chapter at its IN (labelled from the case) when the video has room (<= 8)"""
    notes = []
    if not isinstance(plan, dict):
        return notes
    cases = [c for c in plan.get("cases") or [] if isinstance(c, dict)]
    by_id = {c.get("id"): c for c in cases}
    for c in cases:
        ph = c.get("phases")
        if isinstance(ph, list) and len(ph) > 1:
            try:
                keyed = [(parse_tc(p.get("tc")), i, p) for i, p in enumerate(ph)]
            except (AttributeError, TypeError, ValueError):
                continue
            new = [p for _t, _i, p in sorted(keyed, key=lambda x: (x[0], x[1]))]
            if new != ph:
                c["phases"] = new
                notes.append(f"case {c.get('id')}: phases put in time order")
    if cfg and cfg.get("_jury") and segs is not None:
        # a jury-trial stream (title says JURY): a used case with no call-out near its IN is the trial continuing
        rx = J.start_re(cfg)
        for c in cases:
            if c.get("status") != "used" or c.get("resume"):
                continue
            try:
                a = parse_tc(c.get("in"))
            except (AttributeError, TypeError, ValueError):
                continue
            if not rx.search(" ".join(x["text"] for x in segs if a - 3 <= x["start"] <= a + 30)):
                c["resume"] = True
                notes.append(f"case {c.get('id')}: jury trial (stream title) with no call-out at {c.get('in')} -> resume")
    for v in plan.get("videos") or []:
        if isinstance(v, dict) and v.get("chapters") is None and v.get("case_ids"):
            v["chapters"] = []                             # 2026-12-05: the brain left chapters out -> the script makes them
        if not isinstance(v, dict) or not isinstance(v.get("chapters"), list):
            continue
        ids = [i for i in v.get("case_ids") or [] if i in by_id]
        chs = v["chapters"]

        def owner(ch):
            try:
                t = parse_tc(ch.get("tc"))
            except (AttributeError, TypeError, ValueError):
                return None
            return next((i for i in ids if parse_tc(by_id[i]["in"]) <= t <= parse_tc(by_id[i]["out"])), None)
        have = {owner(ch) for ch in chs}
        for i in ids[1:]:                                  # the first case always has the video's first chapter
            if i in have or len(chs) >= 8:
                continue
            c = by_id[i]
            what = _short(str(c.get("charge") or c.get("headline") or "the hearing"), 34)
            chs.append({"tc": c["in"], "label": f"{_first(c)} faces {what}"[:60]})
            notes.append(f"video {v.get('n')}: chapter added for case {i} at {c['in']}")
        try:
            chs.sort(key=lambda ch: (ids.index(owner(ch)) if owner(ch) in ids else 99, parse_tc(ch.get("tc"))))
        except (AttributeError, TypeError, ValueError):
            pass
    for v in plan.get("videos") or []:
        if isinstance(v, dict) and isinstance(v.get("chapters"), list):
            try:
                n = fill_chapters(v, by_id, cfg or {})
            except Exception:  # noqa - a plan too broken to time: the validator names what is wrong
                n = 0
            if n:
                notes.append(f"video {v.get('n')}: {n} chapter(s) added from the case moments (5-8 needed)")
            n = fix_title_judge(v, plan.get("judge_name") or (cfg or {}).get("judge_name"))
            if n:
                notes.append(f"video {v.get('n')}: judge's full name put in {n} title(s)")
    from . import v11 as V11
    if V11.on(cfg):                    # 2026-12-17 report 14: labels / title tags the brain left out, filled before the check
        notes += V11.fill_case_labels(plan, segs)
        notes += V11.fix_title_patterns(plan)
    if segs:
        for c in cases:
            if c.get("status") == "used":
                notes += [f"case {c.get('id')}: {n}" for n in fix_overlays(c, segs, cfg or {})]
        for v in plan.get("videos") or []:
            ids = [i for i in (v.get("case_ids") or []) if i in by_id] if isinstance(v, dict) else []
            if ids:
                h = fix_hook(v, by_id[ids[0]], segs, cfg or {})
                if h:
                    notes.append(f"video {v.get('n')}: {h}")
    return notes


def _short(text, n):
    """text cut at a word boundary to at most n characters (no half words in a chapter label)."""
    text = re.sub(r"\s*\(.*?\)\s*", " ", text).strip()
    if len(text) <= n:
        return text
    return text[:n].rsplit(" ", 1)[0].rstrip(",;:-")


def _first(c):
    return (str(c.get("name") or "The defendant").split() or ["The defendant"])[0]


def fill_chapters(v, by_id, cfg):
    """V-04 needs 5-8 chapters (4-8 under 12:00). The brain sometimes sends 0-3; the script adds chapters at the case
    moments it already knows (case IN, the call, the middle, the ruling), each one a story beat, in play order, never in a
    removed span or the last 60 s, at least 30 s apart. Existing chapters are kept. -> number added."""
    ids = [i for i in v.get("case_ids") or [] if i in by_id]
    chs = v["chapters"]
    if not ids:
        return 0
    tl = TL.build(v, by_id, cfg)
    lo = 4 if tl["total"] < 720 else 5
    if len(chs) >= lo:
        return 0

    def out_t(t):
        cid = TL.find_case_for_tc(v, by_id, t)
        return None if cid is None else TL.src_to_out(tl, cid, t)
    taken = []
    for ch in chs:
        try:
            o = out_t(parse_tc(ch.get("tc")))
        except (AttributeError, TypeError, ValueError):
            o = None
        if o is not None:
            taken.append(o)
    cands = []                                      # (priority, case order, tc, label): every case IN first, then rulings ...
    for k, i in enumerate(ids):
        c = by_id[i]
        a, b = parse_tc(c["in"]), parse_tc(c["out"])
        nm = _first(c)
        what = _short(str(c.get("charge") or c.get("headline") or "the hearing"), 34)
        ph = {p.get("phase"): p.get("tc") for p in c.get("phases") or [] if isinstance(p, dict)}
        cands.append((0, k, a, f"{nm} faces {what}"))
        for pri, key, lab, frac in ((1, "ruling", f"The judge rules on {nm}", 0.75), (2, "call", f"{nm} stands before the judge", 0.25),
                                    (3, None, f"{nm} gives their side", 0.45)):
            try:
                t = parse_tc(ph[key]) if key else a + (b - a) * frac
            except (KeyError, TypeError, ValueError, AttributeError):
                t = a + (b - a) * frac
            t = _kept_near(t, a, b, out_t)            # a moment inside a removed span -> the nearest kept second
            if t is not None and a < t < b:
                cands.append((pri, k, t, lab))
    added = 0
    for _pri, _k, t, lab in sorted(cands, key=lambda x: (x[0], x[1])):
        if len(chs) >= lo:
            break
        o = out_t(t)
        if o is None or o > tl["total"] - 60 or any(abs(o - x) < 30 for x in taken):
            continue
        chs.append({"tc": fmt_tc(t), "label": lab[:60]})
        taken.append(o)
        added += 1
    if added:
        chs.sort(key=lambda ch: (out_t(parse_tc(ch["tc"])) if out_t(parse_tc(ch["tc"])) is not None else 1e9))
    return added


def _kept_near(t, a, b, out_t, step=10.0):
    """t itself when it plays in the video, else the nearest source second inside (a, b) that does (None: nothing)."""
    for d in range(0, int((b - a) / step) + 1):
        for x in ((t,) if d == 0 else (t - d * step, t + d * step)):
            if a < x < b and out_t(x) is not None:
                return x
    return None


def fix_title_judge(v, judge):
    """T-03: a title that says 'Judge Boyd' where the rule wants the full 'Judge Stephanie Boyd' -> the full name, when the
    title stays within 95 characters. -> number of titles changed."""
    judge = (judge or "").strip()
    parts = judge.split()
    if len(parts) < 3 or parts[0].lower() != "judge":
        return 0
    short = f"{parts[0]} {parts[-1]}"
    n = 0
    for t in v.get("titles") or []:
        tx = (t.get("text") or "") if isinstance(t, dict) else ""
        if judge.lower() in tx.lower() or len(re.findall(re.escape(short), tx, re.I)) != 1:
            continue
        new = re.sub(re.escape(short), judge, tx, count=1, flags=re.I)
        if len(new) <= 95:
            t["text"] = new
            n += 1
    return n


def validate(plan, stream_len, segs=None, cfg=None):
    E, W = _validate(plan, stream_len, segs, cfg)
    ok_ids = set((plan or {}).get("soft_ok_cases") or [])
    if ok_ids:
        vids = {str(v.get("n")) for v in plan.get("videos", []) if set(v.get("case_ids") or []) & ok_ids}
        keep = []
        for e in E:
            m = re.match(r"(case|video) (\d+)\b", e)
            if m and (SOFT_RULE.search(e) or BUNDLE_SOFT.search(e)) and ((m.group(1) == "case" and int(m.group(2)) in ok_ids) or
                                               (m.group(1) == "video" and m.group(2) in vids)):
                W.append(f"(accepted - check before upload) {e}")
            else:
                keep.append(e)
        E = keep
    if (cfg or {}).get("_renderer") == "doc":
        E, soft = doc_split(E)
        W = W + [f"(documentary style - not blocking) {e}" for e in soft]
    return E, W


def _validate(plan, stream_len, segs=None, cfg=None):
    cfg = cfg or {}
    mode = cfg.get("mode")
    v10_titles = cfg.get("title_system", "v10") == "v10"
    from . import v11 as V11
    v11 = V11.on(cfg)                  # Trial Tales v11 style pack: its own case / video rules (ucf/v11.py)
    E, W = [], []
    cases = plan.get("cases", [])
    videos = plan.get("videos", [])
    by_id = {}
    banks = V10.parse_banks(style_path(cfg, cfg["_title_rules"]).read_text(encoding="utf-8")
                            if cfg.get("_title_rules") else "")

    # ---------- cases ----------
    spans = []
    _calls = None                    # does this court say its call-out words? (worked out once, only when an IN needs it)
    _start_rx = J.start_re(cfg)
    _call_eg = (J.profile(cfg) or {}).get("example") or "'calling CR####'"
    for c in cases:
        cid = c.get("id")
        w = f"case {cid} ({c.get('name')})"
        if cid in by_id:
            E.append(f"{w}: duplicate id")
        by_id[cid] = c
        a, b = _tc(c.get("in"), w + " in", E), _tc(c.get("out"), w + " out", E)
        if a is None or b is None:
            continue
        if not (0 <= a < b <= stream_len + 5):
            E.append(f"{w}: range {c['in']}-{c['out']} outside stream (0-{fmt_tc(stream_len)}) or reversed")
            continue
        c["_dur"] = b - a
        if v11 and (c.get("_parts") or c.get("_cuts")):
            c["_dur"] = TL.case_len(c)
            spans += [(pa, pb, cid) for pa, pb in TL.case_parts(c)]   # a joined case: its parts, not the stream between them
        else:
            spans.append((a, b, cid))
        # LOCKED: a case starts where the judge CALLS it ("calling CR2469 ...") unless it is a jury-trial resume
        if segs is not None and c.get("status") == "used" and not c.get("resume"):
            near = " ".join(x["text"] for x in segs if a - 3 <= x["start"] <= a + 30)
            if not _start_rx.search(near):
                if _calls is None:
                    _calls = calls_cases(segs, sum(1 for x in cases if x.get("status") == "used"),
                                         _start_rx if J.profile(cfg) else _STRICT_CALL)
                (E if _calls else W).append(
                    f"{w}: IN {c['in']} is not where the judge calls the case (no call-out like {_call_eg} within 30 s) - "
                    "start at the call-out, or set \"resume\": true for a jury-trial continuation")
        if c.get("status") not in ("used", "carried", "rejected", "skipped"):
            E.append(f"{w}: status must be used|carried|rejected|skipped")
        if c.get("status") == "skipped" and mode != "all":
            E.append(f"{w}: status 'skipped' only exists in mode all (use rejected/carried)")
        if c["_dur"] < 120 and c.get("status") not in ("rejected", "skipped"):
            E.append(f"{w}: only {fmt_dur(c['_dur'])} of hearing - under 2:00 is not a case (reject it as 'under 2:00')")
        if mode == "all":
            mc = float(cfg.get("min_case_minutes", 8.0)) * 60
            kept = c["_dur"] - sum(parse_tc(r["out"]) - parse_tc(r["in"]) for r in (list(c.get("removes") or []) + ([c["remove"]] if c.get("remove") else []))
                                   if r.get("in") and r.get("out"))
            if c.get("status") == "used" and kept < mc and not v11:       # v11 joins short same-category cases
                E.append(f"{w}: C-07 mode all keeps only cases with >= {cfg.get('min_case_minutes', 8):.0f} min of hearing "
                         f"(kept {fmt_dur(kept)}) - mark it skipped")
            if c.get("status") == "skipped" and kept >= mc:
                W.append(f"{w}: C-07 skipped but {fmt_dur(kept)} >= the {cfg.get('min_case_minutes', 8):.0f} min threshold")
            if c.get("status") == "used" and segs is not None and not cfg.get("_asis"):   # as-is: other hearings stay inside
                # "recall_ok": ["1:12:40"] = the brain says that call-out is THIS case called again (after a break), not a new case
                ok_at = [t for t in (_tc(x, w + " recall_ok", []) for x in (c.get("recall_ok") or [])) if t is not None]
                hit = next((x for x in segs if a + 30 < x["start"] < b - 1 and is_callout(x["text"], cfg)
                            and not any(abs(x["start"] - t) <= 15 for t in ok_at)), None)
                if hit:
                    E.append(f"{w}: C-04 at {fmt_tc(hit['start'], False)} the transcript says \"{hit['text'].strip()[:90]}\" - if that is a "
                             f"DIFFERENT case, end this case before {fmt_tc(hit['start'], False)} and start the other case there; if it is "
                             f"THIS case called again, add \"recall_ok\": [\"{fmt_tc(hit['start'], False)}\"] to this case")
        # v10 case rules (phases, virality, interrupted) + overlays truth rules
        if v11:
            V10.check_case_v10(c, dict(cfg, mode="v11"), E, W)       # phases / segments; v11 scores instead of virality
            V11.check_case(c, cfg, E, W, segs)
        elif v10_titles:
            V10.check_case_v10(c, cfg, E, W)
            if c.get("status") == "used" and not cfg.get("_cases_only"):
                V10.check_overlays(c, segs, cfg, E, W)   # overlays are a Pass B deliverable in mode all
        if c.get("status") == "rejected":
            rr = (c.get("reject_reason") or "").lower()
            if c["_dur"] >= 120 and not re.search(r"procedur|no hearing|scheduling|reset|bond paperwork|appearance", rr):
                E.append(f"{w}: rejected with {fmt_dur(c['_dur'])} - the ONLY reject reasons are pure procedure or under 2:00. "
                         f"A short case is a passenger, never a reject")
        rems = list(c.get("removes") or []) + ([c["remove"]] if c.get("remove") else [])
        last_rb = a
        for rem in sorted(rems, key=lambda r: parse_tc(r["in"]) if r.get("in") else 0):
            ra, rb = _tc(rem.get("in"), w + " remove.in", E), _tc(rem.get("out"), w + " remove.out", E)
            if ra is not None and rb is not None:
                if not (a < ra < rb < b):
                    E.append(f"{w}: REMOVE range must sit inside the case range")
                if ra < last_rb:
                    E.append(f"{w}: REMOVE ranges overlap")
                if rb - ra <= 120:
                    E.append(f"{w}: REMOVE must be a recess/dead stretch LONGER than 2:00 (got {fmt_dur(rb - ra)}); tighten IN/OUT instead")
                if ra - last_rb < 20:
                    E.append(f"{w}: kept piece before {rem.get('in')} is only {fmt_dur(ra - last_rb)} - keep pieces must be 20 s or longer")
                last_rb = rb
        if c.get("ruling_deferred"):
            pass
        elif c.get("status") in ("used", "carried"):
            r = _tc(c.get("ruling_tc"), w + " ruling_tc", E) if c.get("ruling_tc") else None
            if r is None:
                E.append(f"{w}: ruling_tc missing (or set ruling_deferred true)")
            elif not (a <= r <= b + 1):
                E.append(f"{w}: ruling_tc {c['ruling_tc']} is outside the case range")
        if c.get("status") == "used":
            for k in ("charge", "facing", "question"):
                if not (c.get(k) or "").strip():
                    E.append(f"{w}: '{k}' is empty (needed for the INTRO card)")
            res = c.get("result") or {}
            for k in ("sentence", "conditions"):
                if not str(res.get(k, "")).strip():
                    E.append(f"{w}: result.{k} is empty (needed for the RESULT card)")
            q = (c.get("question") or "").strip()
            if q:
                if not q.endswith("?"):
                    E.append(f"{w}: THE QUESTION must be a question ending in '?'")
                if any(re.search(p, q.lower()) for p in VAGUE_Q):
                    E.append(f"{w}: THE QUESTION is too vague ('{q}') - name the specific open loop")
                if len(q.split()) > 16:
                    W.append(f"{w}: THE QUESTION is long ({len(q.split())} words) - keep it one short line")
            if not (c.get("cause_no") or "").strip():
                W.append(f"{w}: cause_no empty - card will omit 'Cause No.'")
    spans.sort()
    for (a1, b1, i1), (a2, b2, i2) in zip(spans, spans[1:]):
        if a2 < b1 - 1:
            E.append(f"cases {i1} and {i2} overlap ({fmt_tc(a2)} < {fmt_tc(b1)})")

    # ---------- coverage proof ----------
    gaps = plan.get("gaps", [])
    gspans = []
    for g in gaps:
        ga, gb = _tc(g.get("in"), "gap in", E), _tc(g.get("out"), "gap out", E)
        if ga is not None and gb is not None and gb > ga:
            gspans.append((ga, gb))
    allsp = sorted([(a, b) for a, b, _ in spans] + gspans)
    merged = []
    for a, b in allsp:
        if merged and a <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    covered = sum(b - a for a, b in merged)
    unmapped = stream_len - covered
    pts = [0.0] + [x for m in merged for x in m] + [stream_len]
    holes = [(pts[i], pts[i + 1]) for i in range(0, len(pts) - 1, 2) if pts[i + 1] - pts[i] > 1]
    for a, b in holes:
        if b - a > 180:
            E.append(f"coverage: {fmt_tc(a)}-{fmt_tc(b)} ({fmt_dur(b - a)}) is neither a case nor a classified GAP "
                     f"(Pass 2 requires every gap over 3:00 to be classified CASE or NON-CASE)")
    plan["_unmapped"] = max(0.0, unmapped)
    if unmapped > 0.10 * stream_len:
        W.append(f"coverage: {fmt_dur(unmapped)} of the stream is unmapped ({100 * unmapped / stream_len:.0f}%)")

    # ---------- Overruled look extras (style pack "overruled") ----------
    if cfg.get("_cases_only"):
        plan["_stats"] = {                                # Pass A (mode all): cases are all that exists yet
            "found": sum(c.get("_dur", 0) for c in cases),
            "used": sum(c.get("_dur", 0) for c in cases if c.get("status") == "used"),
            "carried": 0,
            "rejected": sum(c.get("_dur", 0) for c in cases if c.get("status") == "rejected"),
            "unmapped": plan.get("_unmapped", 0),
        }
        return E, W
    if cfg.get("_look") == "ov":
        from .timeutil import parse_tc as _ptc
        for v in videos:
            vw = f"video {v.get('id', v.get('n', '?'))}"
            tks = sorted(((_ptc(t["tc"]), t) for t in v.get("takes", []) if t.get("tc")), key=lambda x: x[0])
            for k, (tc, t) in enumerate(tks):
                if len((t.get("text") or "").split()) > 26:
                    E.append(f"{vw}: take at {t['tc']} is over 26 words")
                if k and tc - tks[k - 1][0] < 150:
                    E.append(f"{vw}: takes at {tks[k - 1][1]['tc']} and {t['tc']} are less than 2.5 min apart")
            for x in v.get("exchanges", []):
                if len((x.get("q") or "").split()) > 22 or len((x.get("a") or "").split()) > 18:
                    E.append(f"{vw}: exchange at {x.get('tc')} too long (q<=22, a<=18 words)")
            if "subscribe" not in ((v.get("vo_final") or {}).get("text", "")).lower():
                E.append(f"{vw}: vo_final must contain a subscribe line (Overruled)")
            if not v.get("quiz"):
                W.append(f"{vw}: no quiz for the closing docket board")
        for c in cases:
            if c.get("status") == "used" and not c.get("proceeding"):
                W.append(f"case {c.get('id')}: no 'proceeding' label (will default)")

    # ---------- videos ----------
    used_ids = {c["id"] for c in cases if c.get("status") == "used"}
    seen = {}
    pending = 0
    title_judge = 0
    for v in videos:
        n = v.get("n")
        w = f"video {n}"
        ids = v.get("case_ids") or []
        if not (1 <= len(ids) <= (6 if v11 else 5)):
            E.append(f"{w}: needs 1-{6 if v11 else 5} cases, has {len(ids)}")
        bad = [i for i in ids if i not in by_id or "_dur" not in by_id[i]]
        if bad:
            E.append(f"{w}: unknown/invalid case ids {bad}")
            continue
        for i in ids:
            if by_id[i].get("status") != "used":
                E.append(f"{w}: case {i} has status {by_id[i].get('status')!r}, only 'used' cases can be in a video")
            if i in seen:
                E.append(f"{w}: case {i} is already in video {seen[i]}")
            seen[i] = n
        # shape normalisation: the brain sometimes sends vo_final/vo1/hook as plain strings,
        # or community_post/pinned_comment as {"text": ...}
        for key in ("vo_final", "vo1"):
            if isinstance(v.get(key), str):
                v[key] = {"text": v[key]}
        for key in ("community_post", "pinned_comment"):
            if isinstance(v.get(key), dict):
                v[key] = v[key].get("text") or json.dumps(v[key], ensure_ascii=False)
        if isinstance(v.get("hook"), str):
            v["hook"] = {"in": v.get("hook_in", ""), "out": v.get("hook_out", ""), "headline": v["hook"]}
        vc = [by_id[i] for i in ids]
        lead = vc[0]
        total_cases = sum(TL.case_len(c) for c in vc)
        if mode == "all" and not v11:
            if len(ids) != 1:
                E.append(f"{w}: V-01 mode all = exactly one case per video, got {len(ids)}")
            if v.get("bridges"):
                E.append(f"{w}: V-01 mode all has no bridges (bridges must be [])")
        hook_len = None
        # --- runtime
        hk = v.get("hook") or {}
        ha, hb = _tc(hk.get("in"), w + " hook.in", E), _tc(hk.get("out"), w + " hook.out", E)
        if v11:
            V11.check_video(v, vc, segs, dict(cfg, _titles_soft=bool(plan.get("_titles_soft") or cfg.get("_titles_soft"))),
                            plan.get("judge_name") or cfg.get("judge_name", ""), E, W)
            hook_len = (hb - ha) if ha is not None and hb is not None else None
        if ha is not None and hb is not None and not v11:
            hook_len = hb - ha
            hmin, hmax = cfg.get("hook_min", 10), cfg.get("hook_max", 15)
            if not (hmin - 0.4 <= hook_len <= hmax + 0.5):
                E.append(f"{w}: hook is {hook_len:.1f}s - must be {hmin:.0f}-{hmax:.0f} s")
            la, lb = parse_tc(lead["in"]), parse_tc(lead["out"])
            floor = la + 0.4 * (lb - la)
            if not (ha >= floor - 1 and hb <= lb + 1):
                E.append(f"{w}: hook {hk['in']}-{hk['out']} must be inside the BACK 60% of the lead case range "
                         f"({fmt_tc(floor)}-{lead['out']})")
            if segs is not None:
                real = " ".join(s["text"] for s in segs if ha - 0.5 <= s["start"] < hb).lower()
                hk["spoken_actual"] = real
                for p in HOOK_BANNED:
                    if re.search(p, real):
                        E.append(f"{w}: hook contains banned material /{p}/ - pick a hook with a real challenge/number/break")
                if len(real.split()) < 12:
                    W.append(f"{w}: hook clip has only {len(real.split())} words of speech")
            else:
                for p in HOOK_BANNED:
                    if re.search(p, (hk.get("spoken") or "").lower()):
                        E.append(f"{w}: hook text contains banned material /{p}/")
        intro = float(v.get("intro_seconds", 6))
        if cfg.get("_renderer") != "tt" and not (5 <= intro <= 8):
            E.append(f"{w}: channel intro must be 5-8 s, got {intro}")
        if cfg.get("_renderer") == "tt" and not v11:
            hl = str(hk.get("headline", "")).strip()
            nhl = len(hl.split())
            if not (3 <= nhl <= 9):
                E.append(f"{w}: hook.headline (bottom caption of the teaser) must be 3-9 words, got {nhl}: {hl!r}")
            elif hl.endswith((".", ",")):
                E.append(f"{w}: hook.headline must not end with a period/comma")
        vo_est = 0.0
        if cfg.get("_renderer") == "tt":
            intro = float(cfg.get("intro_seconds_tt", 7.47))
            tcfg = dict(TL.DEFAULTS)
            tcfg.update({"wps": cfg.get("wps", 2.6), "_renderer": "tt"})
            vo_est = sum(TL.est_clips_dur(b.get("text", ""), tcfg) for b in v.get("bridges", [])) + \
                TL.est_clips_dur((v.get("vo_final") or {}).get("text", ""), tcfg)
        runtime = total_cases + (hook_len or 12) + intro + vo_est
        v["_cases_total"] = total_cases
        v["_runtime_rule"] = runtime
        rmin, rmax = cfg.get("runtime_min", 20 * 60), cfg.get("runtime_max", 40 * 60)
        # v11 after cleaning (dead air cut): the band is a target - the brain planned it on the raw case lengths
        _cleaned = v11 and any(c.get("_cuts") for c in vc)
        if mode == "all":
            pass                                   # V-05: no runtime band in mode all - a case is one video, never chopped
        elif len(ids) == 1:
            if runtime < rmin:
                (W if _cleaned else E).append(f"{w}: solo case is {fmt_dur(total_cases)} - runtime floor is {fmt_dur(rmin)}")
            elif total_cases < 25 * 60:
                W.append(f"{w}: solo case under 25:00 ({fmt_dur(total_cases)}) - only 25:00+ cases are normally solo")
            elif runtime > rmax + 5 and not cfg.get("allow_long_solo", True):
                E.append(f"{w}: single case runtime {fmt_dur(runtime)} is over {fmt_dur(rmax)}")
        else:
            if runtime < rmin:
                (W if _cleaned else E).append(f"{w}: runtime {fmt_dur(runtime)} below the {fmt_dur(rmin)} floor - keep adding cases")
            if runtime > rmax + 5:
                (W if _cleaned else E).append(f"{w}: bundle runtime {fmt_dur(runtime)} is over {fmt_dur(rmax)} - move a case to another video")
            if lead["_dur"] < 360:
                E.append(f"{w}: lead case {lead['name']} is only {fmt_dur(lead['_dur'])}; leads must be 6:00+ (short cases are passengers)")
        if lead.get("monetisation") == "LIMITED":
            W.append(f"{w}: flagship case is MONETISATION: LIMITED - avoid making it the thumbnail-facing lead")
        if not v11:                                    # v11: ucf/v11.check_video above owns VO / quiz / titles / thumbnail
            # --- voiceovers
            texts = {}
            doc = cfg.get("_renderer") == "doc"
            if doc:
                _doc_fill_vo(v, [c for i in ids for c in cases if c["id"] == i])
            if cfg.get("_renderer") != "tt" or (v.get("vo1") or {}).get("text"):
                texts["vo1"] = (v.get("vo1") or {}).get("text", "")
            brs = {b.get("after_case_id"): b for b in v.get("bridges", [])}
            for i in range(len(ids) - 1):
                b = brs.get(ids[i])
                if not b:
                    E.append(f"{w}: missing VO-BRIDGE after case {ids[i]}")
                else:
                    texts[f"bridge{i + 1}"] = b.get("text", "")
            extra = [k for k in brs if k not in ids[:-1]]
            if extra:
                E.append(f"{w}: bridges reference seams that do not exist: {extra}")
            texts["final"] = (v.get("vo_final") or {}).get("text", "")
            limits = {"vo1": (25, 35), "final": (45, 55)}
            if doc:      # documentary: the cards/doc carry the story, VO length only needs to be sane
                limits = {"vo1": (12, 60), "final": (25, 90), "bridge": (15, 60)}
            if cfg.get("_renderer") == "tt":
                limits["final"] = (45, 70)          # read as 2 sentence-aligned clips, each <= 18 s
                limits["bridge"] = (35, 40)          # one recap clip, <= 18 s
            others = [c for c in cases if c["id"] not in ids]
            mine = {t for c in cases if c["id"] in ids for t in _clean_name(c.get("name")).split()}
            for k, t in texts.items():
                lo, hi = limits.get(k, limits["bridge"] if k.startswith("bridge") and "bridge" in limits else (35, 45))
                nw = V.n_words(t)
                if not t.strip():
                    E.append(f"{w}: {k} is empty")
                    continue
                if not (lo <= nw <= hi):
                    (W if doc else E).append(f"{w}: {k} is {nw} words, must be {lo}-{hi} (real count)")
                low = t.lower()
                for ph in V.BANNED_VO:
                    if ph in low:
                        E.append(f"{w}: {k} uses banned phrase '{ph}'")
                for c in others:
                    if names_other(low, c.get("name"), mine):
                        E.append(f"{w}: {k} names '{c['name']}' who is NOT in this video")
                if cfg.get("_renderer") == "tt":
                    for sn in V.clip_issues(t, V.CLIP_TARGET, cfg.get("wps", 2.6)):
                        E.append(f"{w}: {k} has a sentence too long for one <=18 s AI clip: {sn[:60]!r}")
                    if k.startswith("bridge") and V.est_seconds(t, cfg.get("wps", 2.6)) > V.CLIP_TARGET + 0.7:
                        E.append(f"{w}: {k} reads ~{V.est_seconds(t, cfg.get('wps', 2.6)):.1f}s - a recap clip must stay <= 18 s")
                if k.startswith("bridge") and (len(V.sentences(t)) < 2):
                    E.append(f"{w}: {k} needs at least 2 sentences (close the last case, open the next)")
            # reuse between VOs
            keys = list(texts)
            for i, ka in enumerate(keys):
                for kb in keys[i + 1:]:
                    sa = {V.norm_sentence(s) for s in V.sentences(texts[ka])}
                    sb = {V.norm_sentence(s) for s in V.sentences(texts[kb])}
                    if sa & sb:
                        E.append(f"{w}: {ka} and {kb} share an identical sentence - every VO must be NEW words")
                    elif V.ngrams(texts[ka]) & V.ngrams(texts[kb]):
                        (W if doc else E).append(f"{w}: {ka} and {kb} share a 5-word run - reword")
            # comment ask / subscribe ask in final
            fl = texts["final"].lower()
            if "comment" not in fl and "which are you" not in fl and "side" not in fl and "?" not in fl:
                W.append(f"{w}: VO-FINAL has no visible comment ask")
            if not re.search(r"subscribe|follow|like", fl):
                (E if mode == "all" else W).append(f"{w}: V-03 VO-FINAL needs a like/subscribe ask"
                                                   if mode == "all" else f"{w}: VO-FINAL has no like/subscribe ask")
            # --- quiz
            qz = v.get("quiz") or {}
            if not str(qz.get("question", "")).strip() or not all(str((qz.get("options") or {}).get(k, "")).strip() for k in "ABC"):
                E.append(f"{w}: quiz needs a question and options A, B, C")
            # --- title
            title, bt = v.get("title", ""), v.get("backup_title", "")
            if v10_titles:
                case_text = ""
                if segs is not None:
                    sa, sb = parse_tc(vc[0]["in"]), max(parse_tc(c["out"]) for c in vc)
                    case_text = " ".join(s["text"] for s in segs if parse_tc(vc[0]["in"]) - 1 <= s["start"] <= sb + 1)
                V10.check_titles_v10(v, lead, case_text, plan.get("judge_name") or cfg.get("judge_name", "Judge Boyd"),
                                     banks, E, W)
            for label, t in (("title", title), ("backup_title", bt)):
                if v10_titles:
                    break                                        # v10 validates titles[] instead (group T)
                if not t:
                    E.append(f"{w}: {label} missing")
                    continue
                nch, nw = len(t), len(_words_clean(t.replace("—", " ")))
                if not (65 <= nch <= 90):
                    E.append(f"{w}: {label} is {nch} characters (must be 65-90): {t!r}")
                if not (13 <= nw <= 17):
                    E.append(f"{w}: {label} is {nw} words (must be 13-17): {t!r}")
                if t.count(" — ") != 1 or ":" in t or "|" in t:
                    E.append(f"{w}: {label} must use exactly one ' — ' em dash and no colon/pipe: {t!r}")
                if "*" in t or EMOJI.search(t):
                    E.append(f"{w}: {label} has asterisks or emoji")
                first = (re.findall(r"[A-Za-z]+", t) or [""])[0].lower()
                if first in ADJ_LABELS:
                    E.append(f"{w}: {label} opens on an adjective label ('{first}') - never")
                setup, payoff = _title_halves(t)
                caps = _caps_words(t)
                if len(caps) != 1:
                    E.append(f"{w}: {label} needs exactly ONE all-caps power word, found {caps}")
                elif caps[0] not in _caps_words(payoff):
                    E.append(f"{w}: {label}: the ALL-CAPS word must be in the payoff half (after the em dash)")
                if any(a in t.lower() for a in APPEARANCE):
                    W.append(f"{w}: {label} may be built on appearance - check")
                if not re.search(r"\d", t):
                    W.append(f"{w}: {label} has no number - add one if the case gives one")
                if label == "title" and "judge boyd" in t.lower():
                    title_judge += 1
            if title and bt and not v10_titles:
                s1, p1 = _title_halves(title)
                s2, p2 = _title_halves(bt)
                norm = lambda x: re.sub(r"[^a-z0-9 ]", "", x.lower()).strip()
                if norm(s1) == norm(s2) or norm(p1) == norm(p2):
                    E.append(f"{w}: title and backup share a half - they must differ on BOTH halves")
                f1 = (norm(s1).split() or [""])[0]
                f2 = (norm(s2).split() or [""])[0]
                if f1 == f2:
                    E.append(f"{w}: backup must use a DIFFERENT setup opener (both start with '{f1}')")
            # --- thumbnail
            th = v.get("thumbnail") or {}
            tx = (th.get("text") or "").strip()
            tw = _words_clean(tx)
            if not (2 <= len(tw) <= 5):
                E.append(f"{w}: thumbnail text must be 2-5 words, got {len(tw)}: {tx!r}")
            gold = (th.get("gold_word") or "").strip().strip(".,!?\"'").lower()
            if not gold or gold not in [x.lower() for x in tw]:
                E.append(f"{w}: gold_word must be exactly one word from the thumbnail text")
            if th.get("placement") not in ("top", "bottom"):
                E.append(f"{w}: thumbnail placement must be top|bottom")
            tset = {x.lower() for x in tw} - STOP
            hset = {x.lower() for x in _words_clean(title.replace("—", " "))} - STOP
            if tset and len(tset & hset) / len(tset) >= 0.5:
                E.append(f"{w}: thumbnail text {tx!r} repeats the title - it must ADD information")
            wa, wb = _tc(th.get("window_in"), w + " thumb.window_in", E), _tc(th.get("window_out"), w + " thumb.window_out", E)
            if wa is not None and wb is not None:
                if not (1.5 <= wb - wa <= 6):
                    W.append(f"{w}: thumbnail window should be about 3 s")
                if not any(parse_tc(c["in"]) <= wa and wb <= parse_tc(c["out"]) + 1 for c in vc):
                    E.append(f"{w}: thumbnail window must sit inside one of this video's case ranges")
        # --- description / metadata
        d = v.get("description") or {}
        for k in ("first_line", "what_happens", "search_question", "answer", "related_question"):
            if not str(d.get(k, "")).strip():
                E.append(f"{w}: description.{k} is empty")
        blob = " ".join(str(x) for x in d.values())
        for p in RULE_LEAK:
            if re.search(p, blob, re.I):
                E.append(f"{w}: chapter-rule text leaked into the description (/{p}/)")
        sq, ans = (d.get("search_question") or "").lower(), (d.get("answer") or "").lower()
        if sq and ans and ans[:len(sq)] == sq:
            E.append(f"{w}: description answer repeats the question as its first words")
        if d.get("answer") and not (70 <= V.n_words(d["answer"]) <= 140):
            W.append(f"{w}: description answer is {V.n_words(d['answer'])} words (aim ~100)")
        tags = v.get("tags") or []
        if not (10 <= len(tags) <= 18):
            W.append(f"{w}: expected 12-15 case-specific tags, got {len(tags)}")
        for k in ("pinned_comment", "community_post"):
            if not str(v.get(k, "")).strip():
                E.append(f"{w}: {k} missing")
        if v.get("community_post") and not (28 <= V.n_words(v["community_post"]) <= 55):
            W.append(f"{w}: community_post is {V.n_words(v['community_post'])} words (aim ~40)")
        if (v.get("publish") or {}).get("slot") not in ("9am ET", "1pm ET", "6pm ET"):
            E.append(f"{w}: publish.slot must be '9am ET' | '1pm ET' | '6pm ET'")
        if v.get("verdict_pending") or any(c.get("ruling_deferred") for c in vc):
            pending += 1
            if not v.get("followup_owed"):
                E.append(f"{w}: ruling is pending - followup_owed is required")
        # --- chapters (estimated timeline)
        try:
            tl = TL.build(v, by_id, cfg)
        except Exception as ex:  # noqa
            E.append(f"{w}: cannot build timeline: {ex}")
            continue
        chs = v.get("chapters") or []
        ch_lo = 4 if tl["total"] < 720 else 5                   # V-04: 4-8 under 12:00, else 5-8
        if not (ch_lo <= len(chs) <= 8):
            E.append(f"{w}: V-04 chapters must be {ch_lo}-8, got {len(chs)}")
        covered_cases = set()
        last_out = -1
        for ch in chs:
            ct = _tc(ch.get("tc"), w + " chapter tc", E)
            if ct is None:
                continue
            cid = TL.find_case_for_tc(v, by_id, ct)
            if cid is None:
                E.append(f"{w}: chapter {ch.get('tc')} is not inside any case range of this video")
                continue
            covered_cases.add(cid)
            o = TL.src_to_out(tl, cid, ct)
            if o is None:
                E.append(f"{w}: chapter {ch.get('tc')} falls inside the removed span")
                continue
            if o <= last_out:
                E.append(f"{w}: chapters must be in play order")
            last_out = o
            if o > tl["total"] - 60:
                E.append(f"{w}: chapter {ch.get('tc')} lands in the final 60 s of the video")
            lab = ch.get("label", "")
            if re.search(r"\bcase \d|\bhook\b|\bintro\b|\bvo\b|voice", lab, re.I) or not lab.strip():
                E.append(f"{w}: chapter label {lab!r} must be a story beat (not Case n / hook / intro / VO)")
        first = chs[0] if chs else None
        if first and _tc(first.get("tc"), "ch0", []) is not None and abs(parse_tc(first["tc"]) - parse_tc(lead["in"])) > 1.0:
            E.append(f"{w}: first chapter must be the first case's IN ({lead['in']})")
        if set(ids) - covered_cases:
            E.append(f"{w}: every case needs at least one chapter (missing {sorted(set(ids) - covered_cases)})")
        v["_est_total"] = tl["total"]

    # ---------- plan-level ----------
    if not cfg.get("_single_video"):
        for c in cases:
            if c.get("status") == "used" and c["id"] not in seen:
                E.append(f"case {c['id']} ({c['name']}) is 'used' but in no video")
    if pending > 1:
        W.append(f"{pending} verdict-pending videos in one plan (max 1 per week)")
    if videos and title_judge not in (0, len(videos)) and abs(title_judge / len(videos) - 0.5) > 0.5:
        pass
    usable = sum(c["_dur"] for c in cases if c.get("status") in ("used", "carried") and "_dur" in c)
    carried = sum(c["_dur"] for c in cases if c.get("status") == "carried" and "_dur" in c)
    rmin_ = cfg.get("runtime_min", 20 * 60)
    if usable >= rmin_ and not videos:
        E.append(f"YOU MUST BUILD: {fmt_dur(usable)} of usable hearings exist but no video was built")
    if carried >= rmin_ + 120:
        E.append(f"{fmt_dur(carried)} is carried forward - that is enough for another video; build it instead of carrying")
    for c in cases:
        if c.get("status") == "carried" and c.get("monetisation") != "LIMITED":
            pass
    plan["_stats"] = {
        "found": sum(c.get("_dur", 0) for c in cases),
        "used": sum(c.get("_dur", 0) for c in cases if c.get("status") == "used"),
        "carried": carried,
        "rejected": sum(c.get("_dur", 0) for c in cases if c.get("status") == "rejected"),
        "unmapped": plan["_unmapped"],
    }
    return E, W


# ---------------------------------------------------------------- script repairs of TIMING (2026-12-03)
# HZWINDFWMN0 (Justice Served): a 14 min case was lost after 3 fresh attempts x 3 repair rounds - every round the brain sent
# the same overlay times (O-02 window, O-03 spacing) and a hook on "reset". Timing is arithmetic, not writing: the script
# fixes it before the validator judges the reply, so the brain only gets the wording problems back.
def fix_overlays(case, segs, cfg):
    """case["overlays"] repaired in place: tc pulled into IN+40..OUT-30, too-close / same-kind-in-a-row ones dropped,
    over-long text cut, emoji / stray '?' removed, coming_up ref_tc moved into the case, unfindable evidence cleared.
    -> list of notes."""
    ovs = case.get("overlays")
    if not isinstance(ovs, list) or not ovs:
        return []
    notes = []
    try:
        a, b = parse_tc(case["in"]), parse_tc(case["out"])
    except (KeyError, TypeError, ValueError):
        return []
    ocfg = cfg.get("overlays") or {}
    gap = float(ocfg.get("min_gap_s", 180))
    look = "ov" if cfg.get("_look") == "ov" else "tt"
    kinds = {"fact", "coming_up", "so_far", "watch", "verdict_q"} | ({"take"} if look == "ov" else set())
    ctext = " ".join(s["text"] for s in segs if a - 1 <= s["start"] <= b + 1) if segs else ""
    lo, hi = a + 40, b - 30
    keep = []
    for o in sorted((o for o in ovs if isinstance(o, dict)), key=lambda o: _sec(o.get("tc"), 0)):
        if o.get("kind") not in kinds or _sec(o.get("tc")) is None or hi <= lo:
            notes.append(f"overlay {o.get('tc')} dropped (kind / time unusable)")
            continue
        t = min(max(_sec(o["tc"]), lo), hi)
        if t != _sec(o["tc"]):
            notes.append(f"overlay {o['tc']} moved to {fmt_tc(t)}")
            o["tc"] = fmt_tc(t)
        if keep and (t - _sec(keep[-1]["tc"]) < gap or keep[-1].get("kind") == o.get("kind")):
            notes.append(f"overlay {o['tc']} ({o.get('kind')}) dropped (too close to / same kind as the one before)")
            continue
        maxw = 26 if o["kind"] == "take" else int(ocfg.get("max_words", 20))
        words = str(o.get("text") or "").split()
        txt = " ".join(words[:maxw])
        txt = EMOJI.sub("", txt)
        if o["kind"] != "verdict_q":
            txt = txt.replace("?", "")
        o["text"] = txt.strip()
        if o["kind"] == "coming_up" and o.get("ref_tc") is not None:
            rt = _sec(o.get("ref_tc"))
            if rt is None or not (t + 45 <= rt <= b):
                o["ref_tc"] = fmt_tc(min(b, t + 45)) if t + 45 <= b else None
        if o.get("evidence") and ctext and not V10.quote_in_transcript(o["evidence"], ctext):
            o["evidence"] = ""
        keep.append(o)
    if len(keep) != len(ovs) or notes:
        case["overlays"] = keep
    return notes


def _sec(v, default=None):
    try:
        return parse_tc(v)
    except (TypeError, ValueError, AttributeError):
        return default


def fix_hook(v, lead, segs, cfg):
    """Hook missing / wrong length / outside the back 60% / on banned words -> the script picks the best clean window itself
    (most words, no banned phrase, nearest the ruling). The brain's own hook is kept when it is valid. -> note or ''."""
    if not segs or not isinstance(v, dict):
        return ""
    hk = v.get("hook") if isinstance(v.get("hook"), dict) else {"headline": v.get("hook") if isinstance(v.get("hook"), str) else ""}
    la, lb = _sec(lead.get("in")), _sec(lead.get("out"))
    if la is None or lb is None:
        return ""
    hmin, hmax = float(cfg.get("hook_min", 10)), float(cfg.get("hook_max", 15))
    floor = la + 0.4 * (lb - la)

    def clean(x, y):
        txt = " ".join(s["text"] for s in segs if x - 0.5 <= s["start"] < y).lower()
        return txt if not any(re.search(p, txt) for p in HOOK_BANNED) else None

    ha, hb = _sec(hk.get("in")), _sec(hk.get("out"))
    if ha is not None and hb is not None and hmin - 0.4 <= hb - ha <= hmax + 0.5 and ha >= floor - 1 and hb <= lb + 1 \
            and clean(ha, hb) is not None:
        return ""
    target = _sec(lead.get("ruling_tc")) or (floor + lb) / 2
    best = None
    starts = sorted({s["start"] for s in segs if floor <= s["start"] <= lb - hmin})
    for x in starts:
        y = min(x + (hmin + hmax) / 2, lb)
        if y - x < hmin:
            continue
        txt = clean(x, y)
        if txt is None:
            continue
        score = len(txt.split()) - abs(x - target) / 30.0
        if best is None or score > best[0]:
            best = (score, x, y)
    if not best:
        return ""
    hk.update({"in": fmt_tc(best[1]), "out": fmt_tc(best[2])})
    v["hook"] = hk
    return f"hook set by the script to {hk['in']}-{hk['out']} (the brain's was {'missing' if ha is None else 'not usable'})"
