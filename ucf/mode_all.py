"""v10 mode "all" orchestration: two-pass brain (Pass A inventory -> script -> Pass B per-case packaging),
virality ranking, and the plan assembly that run_stream.py renders.
Everything the brain writes is distrusted where it matters: totals, ranks, and title/backup_title are
script-computed here (spec 5.2 / 10)."""
import json
import re
from pathlib import Path

from . import validate as VAL
from . import validate_v10 as V10
from .config import style_path
from .timeutil import parse_tc, fmt_tc
from . import vo as V
from . import v11 as V11

ROOT = Path(__file__).resolve().parent.parent


def _slice_text(segs, a, b):
    return " ".join(s["text"] for s in segs if a - 1 <= s["start"] <= b + 1)


def finalize_cases(plan, cfg):
    """Script step between Pass A and Pass B: lengths, statuses, interrupted segment pick,
    virality totals + penalties + tie-break ranking. Mutates plan["cases"], returns the used list."""
    mc = float(cfg.get("min_case_minutes", 8.0)) * 60
    used = []
    for c in plan.get("cases", []):
        if c.get("status") == "skipped":
            continue
        a, b = parse_tc(c["in"]), parse_tc(c["out"])
        removes = sum(parse_tc(r["out"]) - parse_tc(r["in"]) for r in
                      (list(c.get("removes") or []) + ([c["remove"]] if c.get("remove") else []))
                      if r.get("in") and r.get("out"))
        kept = (b - a) - removes
        if c.get("interrupted") and c.get("segments"):
            segs = sorted(((parse_tc(s["in"]), parse_tc(s["out"])) for s in c["segments"]), key=lambda x: x[0] - x[1])
            a, b = segs[0]
            c["in"], c["out"] = fmt_tc(a, False), fmt_tc(b, False)
            kept = b - a
            if kept < mc:
                c["status"] = "skipped"
                c["reject_reason"] = f"interrupted, longest segment under {cfg.get('min_case_minutes', 8):g}:00"
        if c.get("status") != "rejected":
            if kept >= mc:
                # the script owns the threshold (spec 5.1): an over-cautious brain skip is corrected here
                c["status"] = "used"
                c["_dur"] = kept
                c.pop("reject_reason", None)
                used.append(c)
            elif c.get("status") == "used":
                c["status"] = "skipped"
                c["reject_reason"] = f"under {cfg.get('min_case_minutes', 8):g}:00"
    return used


def asis_merge(plan, stream_len):
    """As-is re-edit: whatever cases the brain listed, the plan holds ONE case = the whole video (0:00:00 - end), status used,
    nothing removed or set aside. The case facts (name, charge, result, phases, virality) come from the brain's main case."""
    if not isinstance(plan, dict):
        return plan
    cs = [c for c in plan.get("cases") or [] if isinstance(c, dict)]
    if not cs:
        return plan

    def span(c):
        try:
            return parse_tc(c["out"]) - parse_tc(c["in"])
        except (KeyError, TypeError, ValueError):
            return 0
    main = max(cs, key=lambda c: (c.get("status") == "used", span(c)))
    m = dict(main)
    for k in ("removes", "remove", "recall_ok", "reject_reason", "needs_review", "overlays"):
        m.pop(k, None)
    m.update({"id": 1, "status": "used", "resume": True, "interrupted": False, "segments": None,
              "in": "0:00:00", "out": fmt_tc(int(stream_len))})
    others = [c.get("name") for c in cs if c is not main and c.get("name") and c.get("name") != main.get("name")]
    if others:
        m["also_in_video"] = others
    ph = []
    for p in m.get("phases") or []:
        try:
            if 0 <= parse_tc(p.get("tc")) <= stream_len:
                ph.append(p)
        except (TypeError, ValueError):            # a phase without a readable tc is dropped
            continue
    m["phases"] = sorted(ph, key=lambda p: parse_tc(p["tc"]))
    out = dict(plan, cases=[m], gaps=[])
    out["asis"] = True
    return out


def rank_used(used):
    """Assign virality totals + ranks. LIMITED monetisation can never sit in the top 3."""
    for c in used:
        c.setdefault("virality", {})
        c["virality"]["total"] = V10.virality_total(c)
    ranked = sorted(used, key=lambda c: (-c["virality"]["total"],) + tuple(-x for x in _tb(c)))
    limited = [c for c in ranked if (c.get("monetisation") or "").upper() == "LIMITED"]
    top = [c for c in ranked if c not in limited]
    order = top[:3] + limited + top[3:]          # LIMITED pushed to rank 4+, original order kept after
    for i, c in enumerate(order, 1):
        c["rank"] = i
    return order


def _tb(c):
    f = (c.get("virality") or {}).get("factors") or {}
    return (f.get("surprise_ruling", 0) + f.get("judge_confrontation", 0), c.get("_dur", 0), -parse_tc(c["in"]))


def case_prompt(case, cfg, judge, unit=None):
    """Pass B prompt: packaging system + titles + overlays + the style's extras + THIS case + transcript slice.
    unit = the cases of one Trial Tales v11 video (same-category short cases joined), lead first."""
    # video_schema.md: without the exact field shapes the model invented its own (tc_in, list options, string
    # vo_final) and every case failed validation on 03p3ATnv6dY (2026-10-25)
    parts = [_shared("packaging.md", cfg), _shared("video_schema.md", cfg), _shared("titles_core.md", cfg)]
    from .brain import examples_on
    if examples_on(cfg):
        parts.insert(2, _shared("example_pass_b.md", cfg))
    tr = cfg.get("_title_rules")
    if tr:
        parts.append(style_path(cfg, tr).read_text(encoding="utf-8"))
    parts.append(_shared("overlays.md", cfg))
    if cfg.get("_prompt_extra"):
        parts.append(style_path(cfg, cfg["_prompt_extra"]).read_text(encoding="utf-8"))
    from . import v11 as V11
    fill = {"{JUDGE_NAME}": V11.short_judge(judge) if V11.on(cfg) else judge, "{CHANNEL}": cfg.get("channel_name", ""),
            "{MIN_CASE}": fmt_tc(float(cfg.get("min_case_minutes", 8.0)) * 60, False)}
    txt = "\n\n".join(p for p in parts if p)
    for k, v in fill.items():
        txt = txt.replace(k, v)
    if cfg.get("_dossier"):                      # documentary styles: the earlier hearings of this defendant (tools/dossier.py)
        from . import dossier as DOS
        txt += DOS.prompt_block(DOS.earlier(cfg["_dossier"], cfg.get("_upload", ""), ROOT / cfg.get("state_dir", "state")))
    if unit and len(unit) > 1:
        case_json = json.dumps([{k: v for k, v in x.items() if not k.startswith("_")} for x in unit], indent=1, ensure_ascii=False)
        txt += ("\n\n" + "═" * 64 + f"\n THE {len(unit)} CASES OF THIS VIDEO (JSON, play order: " +
                ", ".join(str(x["id"]) for x in unit) + ")\n" + "═" * 64 + "\n" + case_json
                + "\n\nNow output the single {\"video\": {...}} JSON object with case_ids in that order.")
        return txt
    case_json = json.dumps({k: v for k, v in case.items() if not k.startswith("_")}, indent=1, ensure_ascii=False)
    txt += ("\n\n" + "═" * 64 + "\n THE CASE (JSON)\n" + "═" * 64 + "\n" + case_json
            + "\n\nNow output the single {\"video\": {...}} JSON object.")
    return txt


def _shared(name, cfg):
    """A v10 prompt module from prompts/shared/ (ROOT-level, shared by every style pack). A style pack may replace one with its
    own file (style.json "prompt_modules": {"titles_core.md": "prompts/..."}; "" = the module is left out)."""
    over = (cfg or {}).get("_prompt_modules") or {}
    if name in over:
        if not over[name]:
            return ""
        from .config import style_path as _sp
        q = _sp(cfg, over[name])
        return q.read_text(encoding="utf-8") if q.exists() else ""
    p = ROOT / "prompts" / "shared" / name
    return p.read_text(encoding="utf-8") if p.exists() else ""


def case_slice_lines(lines, a, b):
    """Transcript compact lines inside [a - 20 s, b + 10 s] for a Pass B prompt."""
    out = []
    for ln in lines:
        m = None
        try:
            m = parse_tc(ln.split("]", 1)[0].strip("[] ") or "0:00:00")
        except ValueError:                         # a line without a leading [timecode]
            m = None
        if m is not None and a - 20 <= m <= b + 10:
            out.append(ln)
    return out


def _provider_cfg(cfg, provider):
    """cfg copy pointed at one provider (brain + its own model + max_tokens). mock/manual keep cfg as is."""
    from . import brain as B
    if provider in B.PROVIDERS:
        return B.cfg_for(cfg, provider)
    return dict(cfg, brain=provider)


def _fallback_for(cfg, used):
    """The provider to retry with, or None (no fallback set, same provider, or offline mock run)."""
    fb = cfg.get("brain_fallback") or ""
    return fb if fb and fb != used and used != "mock" else None


def _repair_cfg(cfg, prev_text, rnd, prev_out=0):
    """Repair rounds re-send the WHOLE JSON, so a sane reply is about as long as the previous one. A cheap model that loops would
    otherwise burn the full max_tokens (64k tokens ~ 8 minutes) before failing: cap the round at 1.3x the previous reply.
    prev_out = the previous call's real output tokens: a thinking model (DeepSeek v4.1) spends most of them on reasoning that is not
    in the saved text, so a cap from the text length alone (8000) cut every repair round off before the JSON was finished."""
    if rnd <= 0 or not prev_text:
        return cfg
    cap = max(8000, int(len(prev_text) / 3.0 * 1.3), int(prev_out * 1.3))
    mt = int(cfg.get("max_tokens") or 64000)
    return dict(cfg, max_tokens=cap) if cap < mt else cfg


def _pass_a_once(cfg_a, prompt_a, stream_len, segs, ui, work, tag="", soft=False):
    """Pass A with validator repair rounds on ONE provider, ONE conversation. -> (plan, errs). A reply that cannot be repaired
    (BrainStop: empty / cut off / refused) or an API error ends this attempt; `soft` = return the failure instead of raising."""
    from . import brain as B
    msgs_a = [{"role": "user", "content": prompt_a}]
    plan, errs, last_txt, last_out = None, [], "", 0
    full = False      # the next round writes the WHOLE inventory (after an empty / broken reply): no repair-round cap
    for rnd in range(int(cfg_a["max_repair_rounds"]) + 1):
        ui(f"  PASS A (inventory) {cfg_a.get('brain')} round {rnd + 1}...")
        cfg_a["_usage_label"] = f"pass A {tag}r{rnd + 1}"
        n_usage = len(B.USAGE)
        try:
            # 2026-12-08 (A6JHZw-Pqbk): after an EMPTY first reply (690 tokens) the cap (1.3x the previous reply, min 8000)
            # cut the real inventory off at 8000 tokens and a whole fresh attempt was spent
            txt = B.stream_and_save(msgs_a, cfg_a if full else _repair_cfg(cfg_a, last_txt, rnd, last_out),
                                    Path(work) / f"brain_reply_A_{tag}{rnd + 1}.txt" if work else None,
                                    on_text=lambda n: n % 400 == 0 and ui(f"    ...{n} chunks"))
        except (B.BrainStop, RuntimeError) as e:
            if not soft and not tag and not _fallback_for(cfg_a, cfg_a.get("brain")):
                raise                                   # no fallback configured: stop the run (old behaviour)
            return None, [f"{cfg_a.get('brain')}: {e}"]
        last_txt, full = txt, False
        last_out = B.USAGE[-1].get("output", 0) if len(B.USAGE) > n_usage else 0
        try:
            plan = B.extract_json(txt)
            if cfg_a.get("_asis"):
                plan = asis_merge(plan, stream_len)      # the script owns the as-is rule: one case, the whole video
        except (ValueError, KeyError, TypeError) as e:   # repair round: the reply goes back with the reason
            plan, errs = None, [f"Pass A: not valid JSON ({e})"]
            # only the LAST reply goes back (not every earlier round): on a 3-hour docket the growing conversation ran
            # past the model's context and the repair was cut off (BTI5Ydgo7-E, 2026-11-03)
            msgs_a = [msgs_a[0], {"role": "assistant", "content": txt}, {"role": "user", "content": errs[0]}]
            full = True
            continue
        if _empty_inventory(plan, stream_len, cfg_a):
            # 2026-12-05 (ZWZ10lo41_Y): Hive answered a 1:10 docket with NO cases (56 tokens); the hole filler then marked the
            # whole stream NON-CASE and the run ended "NOTHING TO MAKE". An empty list from a long stream is a stub reply.
            errs = [f"Pass A: your reply lists NO cases, but this is a {fmt_tc(stream_len)} court stream. Read the WHOLE "
                    "transcript and list EVERY defendant who is called up (in/out/name/phases), then the gaps - same schema."]
            ui(f"  {cfg_a.get('brain')} sent an EMPTY case list for a {fmt_tc(stream_len)} stream -> asking again")
            msgs_a = [msgs_a[0], {"role": "assistant", "content": txt}, {"role": "user", "content": errs[0]}]
            full = True
            continue
        errs, _w = VAL.validate(plan, stream_len, segs, cfg_a)
        if errs:
            plan, errs = _autofix(plan, errs, stream_len, segs, cfg_a, ui)
        if not errs:
            break
        more = rnd < int(cfg_a["max_repair_rounds"])
        ui(f"  validator: {len(errs)} problem(s)" + (" -> sending back" if more else " left after the last repair round"))
        for e in errs[:4]:
            ui("    - " + str(e)[:150])
        msgs_a = [msgs_a[0], {"role": "assistant", "content": json.dumps(plan, ensure_ascii=False)},
                  {"role": "user", "content": "The validator rejected this plan. Fix EVERY item and return the "
                   "COMPLETE corrected JSON (same schema):\n- " + "\n- ".join(errs[:40])}]
    return plan, errs


_COVER = re.compile(r"^coverage: (\d+:\d\d:\d\d)-(\d+:\d\d:\d\d) ")


def _empty_inventory(plan, stream_len, cfg_a):
    """True for a Pass A reply with no case at all from a stream longer than 15 min (not as-is): a stub, never 'nothing here'."""
    if cfg_a.get("_asis") or not isinstance(plan, dict) or (stream_len or 0) < 900:
        return False
    return not [c for c in plan.get("cases") or [] if isinstance(c, dict)]


def _autofix(plan, errs, stream_len, segs, cfg_a, ui):
    """Script fixes for the two stream-level mistakes the brain keeps making on long dockets, so no repair round is spent on them:
    * overlapping cases: a docket case ends where the next one is called -> the earlier case's OUT moves to the next IN
      (a 'case' that starts within 2:00 of the previous one is a duplicate and is dropped)
    * an unexplained hole > 3:00 between cases -> classified as a NON-CASE gap (it is never part of a video anyway)
    -> (plan, errs) - the fixed plan when it has fewer validator errors, else the plan unchanged."""
    import copy
    p = copy.deepcopy(plan)
    notes = []
    cs = []
    for c in p.get("cases", []):
        try:
            a0, b0 = parse_tc(c["in"]), parse_tc(c["out"])
        except (KeyError, TypeError, ValueError):
            continue
        if stream_len and b0 > stream_len + 5 and a0 < stream_len - 60:
            # 2026-12-08 (epg3Y1F6BWQ): the last case ran to 1:39:14 of a 1:38:56 stream - the case simply ends with the stream
            c["out"] = fmt_tc(stream_len)
            notes.append(f"{c.get('name')}: OUT {fmt_tc(b0, False)} -> {fmt_tc(stream_len, False)} (the end of the stream)")
    for c in p.get("cases", []):
        try:
            cs.append((parse_tc(c["in"]), parse_tc(c["out"]), c))
        except (KeyError, TypeError, ValueError):  # the validator reports the bad timecode; nothing to fix here
            continue
    cs.sort(key=lambda x: x[0])
    drop = set()
    keep = []
    for a, b, c in cs:
        if keep:
            pa, pb, pc = keep[-1]
            if a < pb - 1:
                if a - pa < 120:                                  # the same call-out twice: keep the longer one
                    loser = c if (b - a) <= (pb - pa) else pc
                    drop.add(id(loser))
                    notes.append(f"dropped duplicate case {loser.get('name')} ({loser.get('in')})")
                    if loser is pc:
                        keep[-1] = (a, b, c)
                    continue
                pc["out"] = fmt_tc(a)
                keep[-1] = (pa, a, pc)
                notes.append(f"{pc.get('name')}: OUT moved to {fmt_tc(a, False)} (next case starts there)")
        keep.append((a, b, c))
    if drop:
        p["cases"] = [c for c in p.get("cases", []) if id(c) not in drop]
    e2, _w = VAL.validate(p, stream_len, segs, cfg_a)
    holes = [m.groups() for m in (_COVER.match(str(e)) for e in e2) if m]
    if sum(parse_tc(b) - parse_tc(a) for a, b in holes) > 0.5 * max(stream_len or 0, 1):
        holes = []                       # half the stream unexplained = the brain skipped it; the repair round must answer
    if holes:
        p.setdefault("gaps", [])
        for a, b in holes:
            p["gaps"].append({"in": a, "out": b, "kind": "NON-CASE", "label": "unclassified (filled by the script)"})
            notes.append(f"hole {a}-{b} marked NON-CASE")
        e2, _w = VAL.validate(p, stream_len, segs, cfg_a)
    def stream_level(es):                       # errors that are not about one case (those a script fix or salvage can handle)
        return sum(1 for e in es if not _CASE_ERR.match(str(e)))
    if notes and (stream_level(e2), len(e2)) < (stream_level(errs), len(errs)):
        ui(f"  script fixed {len(notes)} thing(s): " + "; ".join(notes[:4]) + (" ..." if len(notes) > 4 else ""))
        return p, e2
    return plan, errs


def _pass_a_loop(cfg_a, prompt_a, stream_len, segs, ui, work, tag=""):
    """Pass A on ONE provider. A cheap model sometimes fails a repair round (loops until max_tokens): instead of going straight to the
    (paid) fallback provider, start a FRESH conversation on the same provider first (config brain_attempts, default 2; 1 for mock)."""
    attempts = 1 if cfg_a.get("brain") == "mock" else max(1, int(cfg_a.get("brain_attempts", 2)))
    plan, errs, best = None, [], None
    for att in range(attempts):
        last = att == attempts - 1
        if att:
            ui(f"  Pass A: starting a fresh attempt on {cfg_a.get('brain')} ({att + 1}/{attempts})...")
        plan, errs = _pass_a_once(cfg_a, prompt_a, stream_len, segs, ui, work, tag=f"{tag}try{att + 1}_" if att else tag, soft=not last)
        if plan is not None and not errs:
            return plan, []
        if plan is not None and (best is None or len(errs) < len(best[1])):
            best = (plan, errs)
        if plan is not None and not last:
            # only a few cases still wrong: set those aside now instead of spending another full attempt (~10 min on a long docket)
            saved = _salvage_cases(plan, errs, stream_len, segs, cfg_a, lambda *m: None)
            if saved is not None:
                aside = sum(1 for c in saved.get("cases", []) if c.get("needs_review"))
                used = sum(1 for c in plan.get("cases", []) if c.get("status") == "used")
                if aside <= max(1, int(0.2 * used)):
                    return _salvage_cases(plan, errs, stream_len, segs, cfg_a, ui), []
    if best:
        saved = _salvage_cases(best[0], best[1], stream_len, segs, cfg_a, ui)
        if saved is not None:
            return saved, []
        # 2026-12-08 (epg3Y1F6BWQ): the run ended on "Pass A: not valid JSON" - the LAST reply - while an earlier attempt had a
        # whole plan with 2 fixable errors. The best attempt (and its real errors) is what the next step / the log gets.
        return best
    return plan, errs


_CASE_ERR = re.compile(r"^case (\w+)[ :]")


def _salvage_cases(plan, errs, stream_len, segs, cfg_a, ui):
    """All attempts failed, but often only because of ONE case the brain cannot fix. When every remaining error belongs to a case,
    set those cases aside (needs_review, not rendered) and keep the rest of the stream instead of losing every video.
    -> the repaired plan, or None when that is not possible (a stream-level error, or nothing would be left)."""
    import copy
    ids = set()
    for e in errs:
        m = _CASE_ERR.match(str(e))
        if not m:
            return None
        ids.add(m.group(1))
    p = copy.deepcopy(plan)
    cases = p.get("cases", [])
    hit = [c for c in cases if str(c.get("id")) in ids]
    if not hit or len(hit) >= len([c for c in cases if c.get("status") == "used"]):
        return None
    for c in hit:
        c["status"], c["needs_review"] = "skipped", True
        c["reject_reason"] = "Pass A validator: " + next(str(e) for e in errs if _CASE_ERR.match(str(e)).group(1) == str(c.get("id")))[:200]
    if VAL.validate(p, stream_len, segs, cfg_a)[0]:
        return None
    for c in hit:
        ui(f"  ! {c.get('name')} ({c.get('in')}-{c.get('out')}) set aside (needs_review): the brain could not fix it - "
           "the other cases go on")
    return p


def _fill_titles(v):
    """title = the primary of the 5 titles, backup_title = the best-ranked other one (script-filled)."""
    ts = [t for t in (v.get("titles") or []) if isinstance(t, dict)]
    v["title"] = next((t.get("text") for t in ts if t.get("primary")), "")
    v["backup_title"] = next((t.get("text") for t in sorted(ts, key=lambda t: t.get("ctr_rank", 9))
                              if not t.get("primary")), "")
    return v


def _pass_b_loop(c, pb, prompt_b, plan, judge, stream_len, segs, cfg, ui, work, tag=""):
    """Pass B for one case on ONE provider: fresh attempts (config brain_attempts) around the validator repair rounds.
    A case that still fails is marked needs_review by the caller; it never stops the other cases."""
    attempts = 1 if pb.get("brain") == "mock" else max(1, int(cfg.get("brain_attempts", 2)))
    best = (None, ["no reply"])
    for att in range(attempts):
        if att:
            ui(f"  {c.get('name', '')}: fresh attempt {att + 1}/{attempts} on {pb.get('brain')}...")
        vobj, berrs = _pass_b_once(c, pb, prompt_b, plan, judge, stream_len, segs, cfg, ui, work,
                                   tag=f"{tag}try{att + 1}_" if att else tag)
        if vobj is not None and not berrs:
            return vobj, []
        if vobj is None:              # the brain itself failed (timeout / empty / no JSON): say why, the log showed nothing
            ui(f"  {c.get('name', '')}: attempt {att + 1} gave no usable reply - {str((berrs or ['?'])[0])[:160]}")
        # keep the best reply of all attempts (a later repair round is sometimes worse: vo1 empty again)
        if vobj is not None and (best[0] is None or len(berrs) < len(best[1])):
            best = (vobj, berrs)
    return best


def _pass_b_once(c, pb, prompt_b, plan, judge, stream_len, segs, cfg, ui, work, tag=""):
    """Pass B for one case, ONE provider, ONE conversation, with validator repair rounds. -> (video object, errs)."""
    from . import brain as B
    msgs_b = [{"role": "user", "content": prompt_b}]
    vobj, berrs, _last_b, _out_b = None, [], "", 0
    for rnd in range(int(cfg["max_repair_rounds"]) + 1):
        label = pb["_usage_label"] = f"pass B #{c.get('rank', '')} {c.get('name', '')[:10]} {tag}r{rnd + 1}"
        n_usage = len(B.USAGE)
        try:
            txt = B.stream_and_save(msgs_b, _repair_cfg(pb, _last_b, rnd, _out_b),
                                    Path(work) / f"brain_reply_B_{c['id']}_{tag}{rnd + 1}.txt" if work else None,
                                    on_text=lambda n: n % 400 == 0 and ui(f"    ...{n} chunks"))
        except (B.BrainStop, RuntimeError) as e:
            return None, [f"{pb.get('brain')}: {e}"]     # this case fails (needs_review); the run goes on
        _last_b = txt
        # this call's own usage row (other cases may be running at the same time, so not simply the last row)
        _out_b = next((r.get("output", 0) for r in reversed(B.USAGE[n_usage:]) if r.get("label") == label), 0)
        try:
            _j = B.extract_json(txt)
            # audit 2026-12-05: a reply that IS the video object (no {"video": ...} wrapper) was read as an empty video,
            # and a non-object "video" crashed this case further down. Both are read / sent back now.
            vobj = _j.get("video") if isinstance(_j.get("video"), dict) else (
                _j if isinstance(_j, dict) and ("titles" in _j or "hook" in _j or "vo1" in _j) else None)
            if vobj is None:
                raise ValueError('no "video" object in the reply')
        except (ValueError, AttributeError) as e:  # repair round: the reply goes back with the reason
            vobj, berrs = None, [f"Pass B: not valid JSON ({e})"]
            msgs_b = [msgs_b[0], {"role": "assistant", "content": txt}, {"role": "user", "content": berrs[0]}]
            continue
        if cfg.get("_renderer") == "doc":         # documentary: fill / drop what the brain got wrong before judging it
            from . import doc_pack as DP
            DP.sanitize(vobj, c, plan["cases"], segs, cfg)
        _unit = (c.get("_unit_cases") or [c])
        if isinstance(vobj, dict) and V11.on(cfg):
            for _n in V11.fix_video(vobj, _unit, segs, cfg, V11.ENV.get("env")):
                ui(f"  script fixed: {_n}")
        elif isinstance(vobj, dict):                # timing is arithmetic: the script fixes it, the brain gets only wording back
            _tmp = dict(c, overlays=vobj.get("overlays"))
            _notes = VAL.fix_overlays(_tmp, segs, cfg)
            if isinstance(vobj.get("overlays"), list):
                vobj["overlays"] = _tmp["overlays"]
            _h = VAL.fix_hook(vobj, c, segs, cfg)
            if _notes or _h:
                ui(f"  script fixed: " + "; ".join((_notes[:3] + ([_h] if _h else []))) + (" ..." if len(_notes) > 3 else ""))
        probe = {"n": c["rank"], "schema": "v10", **vobj, "case_ids": [x["id"] for x in _unit], "bridges": vobj.get("bridges", [])}
        _fill_titles(probe)          # title/backup_title exist in the final plan, so check them here (thumbnail rule)
        # Judge THIS case only: its overlays come from this reply (the overlay rules read case.overlays), and
        # other cases' overlays are left out - before, a finished case's overlay error was sent to every later
        # case, which could never fix it (03p3ATnv6dY 2026-10-25: two cases failed and burned the fallback).
        ovs = vobj.get("overlays") if isinstance(vobj.get("overlays"), list) else []
        cases_v = [dict(x, overlays=ovs) if x["id"] == c["id"] else {k: v for k, v in x.items() if k != "overlays"}
                   for x in plan["cases"]]
        if V11.on(cfg):                           # v11 on-screen text belongs to the video, not to a case
            cases_v = [{k: v for k, v in x.items() if k != "overlays"} for x in plan["cases"]]
        try:
            berrs, _w = VAL.validate({"schema": "v10", "mode": "all", "cases": cases_v, "videos": [probe],
                                      "judge_name": judge, "gaps": plan.get("gaps", [])},
                                     stream_len, segs, dict(cfg, **{"_single_video": c["id"]}))
            other = re.compile(r"^case (\d+)\b")
            _mine = {x["id"] for x in _unit}
            berrs = [e for e in berrs if not (other.match(e) and int(other.match(e).group(1)) not in _mine)]
        except Exception as ex:  # noqa: shape surprises become repairable, never crashes
            berrs = [f"validator could not read this video object ({ex}) - check field shapes against the schema"]
        if not berrs:
            break
        ui(f"  validator: {len(berrs)} problem(s) -> sending back (first: {berrs[0][:110]})")
        msgs_b = [msgs_b[0], {"role": "assistant", "content": txt},
                  {"role": "user", "content": "The validator rejected this video. Fix EVERY item and return the "
                    "COMPLETE corrected {\"video\": {...}} JSON:\n- " + "\n- ".join(berrs[:40])}]
    return vobj, berrs


def _package_case(c, plan, judge, lines, stream_len, segs, cfg, ui, work, pass_b_brain, par=1):
    """Pass B for one used case (+ the fallback brain; documentary styles never lose the case). -> (video, errs, brain)."""
    cui = ui if par == 1 else (lambda *m: ui(f"  [#{c['rank']} {c['name'][:16]}]", *m))
    cui(f"  PASS B (packaging) #{c['rank']} {c['name']}...")
    pb = _provider_cfg(cfg, pass_b_brain)
    a, b = parse_tc(c["in"]), parse_tc(c["out"])
    unit = c.get("_unit_cases") or [c]
    prompt_b = case_prompt(c, pb, judge, unit) + "\n\n" + "═" * 64 + \
        "\n TRANSCRIPT SLICE (this case only)\n" + "═" * 64 + "\n" + "\n".join(case_slice_lines(lines, a, b))
    for x in unit[1:]:
        xa, xb = parse_tc(x["in"]), parse_tc(x["out"])
        prompt_b += ("\n\n" + "═" * 64 + f"\n TRANSCRIPT SLICE (case {x['id']} {x.get('name', '')})\n" + "═" * 64 + "\n"
                     + "\n".join(case_slice_lines(lines, xa, xb)))
    brain_used = pass_b_brain
    vobj, berrs = _pass_b_loop(c, pb, prompt_b, plan, judge, stream_len, segs, cfg, cui, work)
    fb = _fallback_for(cfg, pass_b_brain)
    if (vobj is None or berrs) and fb:
        cui(f"  {c['name']}: {pass_b_brain} could not pass the validator -> retrying this case on {fb}")
        vobj, berrs = _pass_b_loop(c, _provider_cfg(cfg, fb), prompt_b, plan, judge, stream_len, segs, cfg,
                                   cui, work, tag="fb_")
        brain_used = fb
    if pb.get("_renderer") == "doc" and (vobj is None or berrs):
        # documentary styles never lose a validated case to its packaging: the renderer builds every part from the
        # case itself (the case range / call-out / ruling already passed Pass A). Titles etc. are marked for a check.
        from . import doc_pack as DP
        why = (berrs or ["no reply"])[0]
        vobj = vobj if vobj is not None else DP.minimal(c)
        DP.sanitize(vobj, c, plan["cases"], segs, cfg)
        vobj.setdefault("_pack_notes", []).insert(0, f"packaging incomplete ({str(why)[:120]}) - made from the case")
        cui(f"  {c['name']}: packaging incomplete ({str(why)[:90]}) - the video is made from the case document; "
            "check its title / description before upload")
        berrs = []
    if vobj is not None and berrs and (VAL.soft_only(berrs) or not VAL.bundle_soft(berrs)[0]):
        # only title / overlay rules are still broken: keep the video (overlays that break a rule are left out, the
        # titles are marked for a check) instead of losing the whole case
        bad_tc = {m.group(1) for e in berrs for m in [re.search(r"overlay (\S+) \(", e)] if m}
        vobj["overlays"] = [o for o in (vobj.get("overlays") or []) if str(o.get("tc")) not in bad_tc]
        plan.setdefault("soft_ok_cases", []).append(c["id"])
        cui(f"  {c['name']}: packaging accepted with {len(berrs)} title / overlay rule warning(s) - check the titles before "
            f"upload ({berrs[0][:90]})")
        berrs = []
    if vobj is not None and not berrs:
        cui(f"  #{c['rank']} {c['name']}: packaging done")
    return vobj, berrs, brain_used


def build_plan(segs, lines, scan_text, stream_len, cfg, ui=print, work=None, scan_rep=None, video_path=None):
    """Two-pass brain for mode "all". Returns (plan, errs). Uses brain._stream_any + the validator
    repair loop per pass. Saves every reply into work/ when given."""
    from . import brain as B
    from . import evidence as EV
    judge = cfg.get("judge_name", "Judge Boyd")
    # ---------- evidence (transcript signals now; the Pass A prompt cites them) ----------
    ev = None
    if (cfg.get("boundary") or {}).get("enabled", True) and video_path and Path(video_path).exists() and not cfg.get("_asis"):
        try:
            ev = EV.build(video_path, segs, scan_rep or {"clusters": []}, cfg, work)
            cfg["_boundary_evidence"] = (
                "call-outs: " + "; ".join(f"{c['tc']}" for c in ev["call_outs"][:40]) + "\n" +
                "wrap-ups: " + "; ".join(f"{w['tc']} '{w['phrase']}'" for w in ev["wrap_up"][:40]) + "\n" +
                "rulings: " + "; ".join(f"{r['tc']} '{r['phrase']}'" for r in ev["ruling"][:40]))
        except Exception as e:  # noqa - best effort for the prompt: Pass A plans from the transcript alone
            ui(f"  evidence skipped: {type(e).__name__}: {e} - the brain plans from the transcript alone")
    # ---------- Pass A: inventory ----------
    # mock_passA_replies set -> Pass A replays a saved brain reply (resume) while Pass B stays live.
    # Hybrid: brain_pass_a (cheap) runs the inventory; brain_fallback takes over when it fails.
    pass_a_brain = ("mock" if cfg.get("mock_passA_replies")
                    else cfg.get("brain_pass_a") or cfg.get("brain", "anthropic"))
    cfg_a = dict(_provider_cfg(cfg, pass_a_brain), _cases_only=True,
                 _mock_queue=list(cfg.get("mock_passA_replies") or []))
    prompt_a = B.build_prompt(
        {"source_file": cfg["_source_file"], "stream_length": fmt_tc(stream_len, False),
         "channel_name": cfg.get("channel_name", ""), "judge_name": judge}, scan_text, lines, [], cfg_a)
    if work:
        (Path(work) / "prompt_A.txt").write_text(prompt_a, encoding="utf-8")
    plan, errs = _pass_a_loop(cfg_a, prompt_a, stream_len, segs, ui, work)
    fb = _fallback_for(cfg, pass_a_brain)
    if (plan is None or errs) and fb:
        primary_errs = [f"{pass_a_brain}: " + str((errs or ["no plan"])[0])[:300]]
        ui(f"  Pass A on {pass_a_brain} failed ({(errs or ['no plan'])[0][:100]}) -> falling back to {fb}")
        cfg_a2 = dict(_provider_cfg(cfg, fb), _cases_only=True, _mock_queue=[])
        plan, errs = _pass_a_loop(cfg_a2, prompt_a, stream_len, segs, ui, work, tag="fb_")
        if plan is None or errs:
            errs = primary_errs + [f"fallback {fb}: " + str(e)[:300] for e in (errs or ["failed"])]
            errs.append("-> Fix: run again (the cheap model often succeeds on a second try), or add the fallback key "
                        f"(~/.config/umf/{fb}.env), or set \"brain_fallback\": \"\" in config.json.")
        pass_a_brain = fb
    if plan is None or errs:
        return plan, errs or ["Pass A failed"]
    plan["pass_a_brain"] = pass_a_brain

    judge = plan.get("judge_name") or judge          # the brain confirms/corrects the judge from the transcript
    for c in plan.get("cases", []):                  # overlays are a PASS B deliverable in mode all
        c.pop("overlays", None)

    # ---------- boundary refinement (video signals may move OUT inside the window) ----------
    if ev:
        import copy
        snapshot = copy.deepcopy(plan)
        try:
            from . import boundary as BD
            BD.refine_plan(plan, ev, video_path, cfg, work, ui)
            if VAL.validate(plan, stream_len, segs, cfg_a)[0]:
                plan = snapshot
                ui("boundary refinement reverted (introduced validation errors)")
        except Exception as e:  # noqa - the brain's OUT times stand (the validator passed them)
            plan = snapshot
            ui(f"  boundary refinement skipped: {type(e).__name__}: {e} - the brain's case OUT times are used as they are")

    # ---------- script step ----------
    if V11.on(cfg):
        # Trial Tales v11: skip list, cleaning (dead air, outcome + 2.5 s), 0-21 score, same-category joins, ranking
        env = None
        if video_path and Path(video_path).exists():
            try:
                env = V11.audio_env(video_path, work)
            except Exception as e:  # noqa - no loudness: silence cuts / raised-voice scoring use the transcript only
                ui(f"  v11 loudness skipped ({type(e).__name__}: {e})")
        V11.ENV["env"] = env
        units = V11.finalize(plan, cfg, segs, env, ui)
        for u in units:
            u[0]["_unit_cases"] = u
            if len(u) > 1:
                ui(f"  v11 joined {len(u)} {u[0].get('category')} cases: {V11.describe_unit(u)}")
        used = [u[0] for u in units]
    else:
        used = rank_used(finalize_cases(plan, cfg))
    plan["cases"] = sorted(plan.get("cases", []), key=lambda c: parse_tc(c["in"]))
    if not used:
        return plan, ["no case reached the minimum length for its own video"]

    # ---------- Pass B: one packaging call per used case ----------
    # Cases are independent (own prompt, own transcript slice, own validator check), so up to brain_parallel_b of them run at the
    # same time: same prompts and same model as one-by-one, only sooner. Results are applied in rank order afterwards.
    # one shared reply queue in rank order: case A pops reply 1, case B pops reply 2, ... (mock: always one at a time)
    cfg["_mock_queue"] = list(cfg.get("mock_passB_replies") or [])
    pass_b_brain = cfg.get("brain_pass_b") or cfg.get("brain", "anthropic")
    par = 1 if pass_b_brain in ("mock", "manual") else max(1, int(cfg.get("brain_parallel_b", 3)))

    def package(c):
        return _package_case(c, plan, judge, lines, stream_len, segs, cfg, ui, work, pass_b_brain, par)

    if par > 1 and len(used) > 1:
        from concurrent.futures import ThreadPoolExecutor
        ui(f"  PASS B: {len(used)} cases, {min(par, len(used))} at a time")
        with ThreadPoolExecutor(max_workers=min(par, len(used))) as pool:
            results = list(pool.map(package, used))
    else:
        results = [package(c) for c in used]

    plan["videos"] = []
    for c, (vobj, berrs, brain_used) in zip(used, results):
        apply_package(plan, c, vobj, berrs, brain_used, ui)
    plan["schema"] = "v10"
    plan["mode"] = "all"
    plan["judge_name"] = judge
    return plan, []


def apply_package(plan, c, vobj, berrs, brain_used, ui=print):
    """Put one Pass B result into the plan (a video), or set the case aside (needs_review)."""
    c["packaged_by"] = brain_used
    unit = c.pop("_unit_cases", None) or [c]          # v11: the cases joined into this video (lead first)
    if vobj is None or berrs:
        ui(f"  ! {c['name']} stays unrendered (needs_review) - see brain_reply_B_{c['id']}_*.txt")
        for x in unit:
            x["needs_review"] = True
            x["status"] = "skipped"
            x["reject_reason"] = "packaging failed validation - needs review"
        return None
    c.pop("needs_review", None)
    c.pop("reject_reason", None)
    c["status"] = "used"
    if not vobj.get("callouts") and "explainers" not in vobj:
        c["overlays"] = vobj.get("overlays") or []  # Pass B owns the final overlay list (v11: the video keeps them)
    vobj["n"] = c["rank"]
    vobj["rank"] = c["rank"]
    if len(unit) > 1 or "explainers" in vobj:         # v11 video (fix_video always writes "explainers")
        vobj["case_ids"] = [x["id"] for x in unit]
        for x in unit[1:]:
            x["status"] = "used"
            x.pop("reject_reason", None)
            x["packaged_by"] = brain_used
    else:
        vobj.setdefault("case_ids", [c["id"]])
        vobj["bridges"] = []
    _fill_titles(vobj)
    if vobj.get("_pack_notes"):
        ui(f"  {c['name']}: " + "; ".join(vobj["_pack_notes"][:6]))
    plan["videos"] = sorted([v for v in plan.get("videos", []) if c["id"] not in (v.get("case_ids") or [])] + [vobj],
                            key=lambda v: v.get("rank", v.get("n", 0)))
    return vobj


def repackage(plan, segs, lines, stream_len, cfg, ui=print, work=None):
    """Retry of a mode-all run: the cases the last run set aside (needs_review) get a fresh Pass B; the rest of the
    saved plan (Pass A + the finished packaging) is kept. -> number of cases that now have a video."""
    todo = [c for c in plan.get("cases", []) if c.get("needs_review") and c.get("rank")]
    if V11.on(cfg):                                   # v11: one retry per joined video (its lead), with all its cases
        by_id = {x["id"]: x for x in plan.get("cases", [])}
        todo = [c for c in todo if (c.get("v11") or {}).get("lead", True)]
        for c in todo:
            ids = (c.get("v11") or {}).get("unit") or [c["id"]]
            c["_unit_cases"] = [by_id[i] for i in ids if i in by_id]
            for x in c["_unit_cases"]:
                x["status"] = "used"
    if not todo:
        return 0
    judge = plan.get("judge_name") or cfg.get("judge_name", "the judge")
    pass_b_brain = cfg.get("brain_pass_b") or cfg.get("brain", "anthropic")
    n = 0
    for c in todo:
        c["status"] = "used"
        c["_dur"] = c.get("_dur") or (parse_tc(c["out"]) - parse_tc(c["in"]))
        vobj, berrs, brain_used = _package_case(c, plan, judge, lines, stream_len, segs, cfg, ui, work, pass_b_brain)
        n += apply_package(plan, c, vobj, berrs, brain_used, ui) is not None
    return n


def write_ranking(plan, outroot, cfg, sid):
    """ranking.md + ranking.csv for every mode (rank = video order in bundle modes)."""
    by_id = {c["id"]: c for c in plan.get("cases", [])}
    vids = plan.get("videos", [])
    md = [f"# Ranking — {sid} — style: {cfg.get('style')} — mode: {cfg.get('_mode_label') or cfg.get('mode')}"]
    rows = ["rank,folder,name,cause_no,in,out,length,score,why,confidence,title_karma,title_quote,"
            "title_number,title_twist,title_human,primary_style,thumbnail_text,publish_slot,status"]
    for v in vids:
        c = by_id[v["case_ids"][0]]
        titles = {t.get("style"): t.get("text") for t in v.get("titles", [])}
        prim = next((t for t in v.get("titles", []) if t.get("primary")), {})
        vir = (c.get("virality") or {})
        bd = (c.get("boundary") or {})
        folder = f"{v.get('rank', v.get('n', 0)):02d}_{c['name'].replace(' ', '_')}" \
            if cfg.get("mode") == "all" else f"Video_{v['n']:02d}_{c['name'].replace(' ', '_')}"
        md += ["", f"## #{v.get('rank', v.get('n'))}  {c['name']}  ({fmt_tc(c.get('_dur', 0), False)})  —  "
                   f"score {vir.get('total', 0)}/100",
               f"Why: {vir.get('why', '-')}", f"Folder: {folder}/",
               "Factors: " + " · ".join(f"{k} {vir.get('factors', {}).get(k, 0)}"
                                        for k in ("judge_confrontation", "emotion", "surprise_ruling", "numbers",
                                                  "topic_click", "completeness", "av_quality")),
               f"Boundary: IN {c['in']}  OUT {c['out']}  (confidence {bd.get('confidence', '-')})",
               f"Brain: cases by {plan.get('pass_a_brain', '-')} · packaging by {c.get('packaged_by', '-')}",
               "Titles:"]
        for i, t in enumerate(v.get("titles", [])):
            md.append(f"  {i + 1}. [{t.get('style')}]  {t.get('text')}"
                      + ("  ★ primary — " + t.get("primary_why", "") if t.get("primary") else ""))
        md.append(f"Thumbnail text: {(v.get('thumbnail') or {}).get('text', '-')}   |   "
                  f"Publish slot: {(v.get('publish') or {}).get('slot', '-')}")
        rows.append(",".join([
            str(v.get("rank", v.get("n", ""))), folder, c.get("name", ""), c.get("cause_no", ""),
            c.get("in", ""), c.get("out", ""), fmt_tc(c.get("_dur", 0), False), str(vir.get("total", 0)),
            (vir.get("why", "") or "").replace(",", ";"), str(bd.get("confidence", "")),
            titles.get("karma", ""), titles.get("quote", ""), titles.get("number", ""),
            titles.get("twist", ""), titles.get("human", ""), prim.get("style", ""),
            ((v.get("thumbnail") or {}).get("text", "") or "").replace(",", ";"),
            (v.get("publish") or {}).get("slot", ""), c.get("status", "used")]))
    skipped = [c for c in plan.get("cases", []) if c.get("status") == "skipped"]
    rejected = [c for c in plan.get("cases", []) if c.get("status") == "rejected"]
    if skipped:
        md += ["", "## Skipped (under the minimum)"] + [f"- {c['name']} {fmt_tc(c.get('_dur', 0), False)} "
                                                       f"({c['in']}-{c['out']})" for c in skipped]
    if rejected:
        md += ["", "## Rejected (pure procedure)"] + [f"- {c['name']} ({c['in']}-{c['out']})" for c in rejected]
    review = [c for c in plan.get("cases", []) if c.get("needs_review")]
    if review:
        md += ["", "## Needs review (packaging failed validation - NOT rendered)"] + \
              [f"- {c['name']} (see brain_reply_B_{c['id']}_*.txt)" for c in review]
    outroot.mkdir(parents=True, exist_ok=True)
    (outroot / "ranking.md").write_text("\n".join(md), encoding="utf-8")
    (outroot / "ranking.csv").write_text("\ufeff" + "\n".join(rows), encoding="utf-8")
