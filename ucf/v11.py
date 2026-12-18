"""Trial Tales v11 style rules (styles/trial_tales_v11, owner spec "Trial Tales Style Pack Spec - H Labs", Dec 9 2026).

Everything v11 decides lives here, so the shared pipeline only asks `on(cfg)` at a few places:
  * case taxonomy + skip list + 0-21 virality score + ranking with categories alternated   (finalize / units)
  * case cleaning: dead air / muted mic cut, condition readings trimmed, case ends 2.5 s after the outcome line
  * validator rules for the v11 plan fields (titles in approved patterns, setup / bridge / outro voice, callouts ...)
  * script repairs: hook selector, key-phrase callouts from the transcript, timing of every on-screen text
  * QC gates + ranking.md + qc_report.md
The renderer (styles/trial_tales_v11/engine/render_v11.py) reads the cleaned cases and the fixed video objects.
The old Trial Tales style (styles/trial_tales) never reaches this module."""
import json
import re
from pathlib import Path

from . import validate_v10 as V10
from . import vo as V
from .timeutil import fmt_dur, fmt_tc, parse_tc

PACK = "trial_tales_v11"
ENV = {}            # {"env": loudness array} of the stream being planned (kept out of cfg: cfg is saved as JSON)


def on(cfg):
    return (cfg or {}).get("pack") == PACK


def conf(cfg):
    return (cfg or {}).get("v11") or {}


# ------------------------------------------------------------------------------------------------ taxonomy
CATEGORIES = {"harsh_sentence": 1, "attitude_outburst": 1, "probation_dwi": 2, "jail_treatment": 2,
              "caught_lying": 3, "family_emotional": 3}
CATEGORY_NAME = {"harsh_sentence": "Harsh sentence", "attitude_outburst": "Attitude / outburst",
                 "probation_dwi": "Probation / DWI", "jail_treatment": "Jail and treatment wait",
                 "caught_lying": "Caught lying / evidence", "family_emotional": "Mother / family"}
DEFAULT_TARGET_MIN = {"harsh_sentence": 38, "attitude_outburst": 22, "probation_dwi": 33, "jail_treatment": 30,
                      "caught_lying": 44, "family_emotional": 30}
CASE_TYPES = {"sentencing": "SENTENCING", "plea_hearing": "PLEA HEARING", "mtr": "PROBATION REVOCATION",
              "mtad": "DEFERRED → ADJUDICATION", "bond": "BOND HEARING", "dwi": "DWI CASE",
              "family_violence": "FAMILY VIOLENCE", "theft_fraud": "THEFT / FRAUD", "drugs": "DRUG CASE",
              "evading": "EVADING ARREST", "violent_felony": "VIOLENT FELONY"}
SIGNALS = ("judge_intensity", "defendant_behaviour", "big_number", "twist", "clear_outcome", "hook_strength")
PRIORITY_POINTS = {1: 3, 2: 2, 3: 1}

# skip list. The strong phrases alone skip a case; the single words ("child" is also "my child" in a family plea) only when
# they keep coming back or the brain flagged the case.
CHILD_STRONG = re.compile(r"\b(sexual assault of a child|indecency with a child|indecency|under (the age of )?14|"
                          r"continuous sexual abuse|child (porn|pornography|sexual)|online solicitation of a minor)\b", re.I)
CHILD_WEAK = re.compile(r"\b(child|children|minor|toddler|niece|nephew|diaper)\b", re.I)
OUTCOME = re.compile(r"sentence you to|\byears? in (the )?(texas department|tdc|prison|state jail)|"
                     r"months in (the )?state jail|\brevok\w*|probation is (continued|reinstated)|bond is (set|revoked)|"
                     r"not accepting the plea|case is reset|reset (this|the) case|\bi find you guilty|"
                     r"(adjudicat|sentenc)\w* you to", re.I)
REFUSAL = re.compile(r"\b(refus\w*|den(y|ied|ying)|not accept\w*|revok\w*|reject\w*|no,? (sir|ma'?am)|not going to|won'?t)\b",
                     re.I)
SENTENCE_W = re.compile(r"\b(sentenc\w*|prison|state jail|penitentiary|years?|months?|days?|probation|jail)\b", re.I)
NUMBER_W = re.compile(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|"
                      r"fifty|hundred)\b\s*(years?|months?|days?|violations?|times|dwis?|probations?|priors?|convictions?)\b", re.I)
PROFANITY = re.compile(r"\b(fuck\w*|shit\w*|bitch\w*|ass(hole)?|damn\w*|bullshit|crap|dick|bastard|hell)\b", re.I)
INSULT = re.compile(r"\b(stupid|idiot|liar|lying|ridiculous|disrespect\w*|joke|funny)\b", re.I)
JUDGE_Q = re.compile(r"^\s*(did you|do you|are you|were you|why (did|do|are|would)|what (did|do|were|are)|how (did|do|come)|"
                     r"is that|isn'?t that|who told you|can you explain)\b", re.I)
FILLER = {"and", "so", "um", "uh", "well", "okay", "ok", "now", "but", "like", "yeah", "alright", "right", "oh"}
LEAD_PRONOUN = re.compile(r"^(i am|i'm|i will|i'll|i have|i've|i)\s+", re.I)
TITLE_PATTERNS = ("even_stunned", "wanted_answers", "bigger_problem", "refuses", "rips_into", "probation_count",
                  "thought_twist", "mercy", "one_moment", "sentenced")
SLOT1_BEST = {"harsh_sentence": {"refuses", "mercy"}, "attitude_outburst": {"wanted_answers", "rips_into"},
              "probation_dwi": {"probation_count"}}
BANNED_TITLE = ["SHUTS DOWN", "Exposed the Real Story", "Last Chance", "Final Warning", "Disrespected", "Mocked",
                "Instantly Regretted", "Must Watch"]
NUM_WORD_START = re.compile(r"^\s*(\$?\d|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
                            r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty)\b", re.I)


def short_judge(name):
    """'Judge Vincent A. Culotta' -> 'Judge Culotta' (titles are 55-80 characters; the full name does not fit)."""
    parts = [p for p in re.split(r"\s+", (name or "").strip()) if p]
    if not parts:
        return "the Judge"
    last = parts[-1].strip(".,")
    return f"Judge {last}" if parts[0].lower() == "judge" or len(parts) > 1 else f"Judge {last}"


def target_minutes(cfg, category):
    return float((conf(cfg).get("target_minutes_by_category") or DEFAULT_TARGET_MIN).get(category, 30))


# ------------------------------------------------------------------------------------------------ score
def _sig(c, k):
    try:
        return max(0, min(3, int(round(float(((c.get("signals") or {}).get(k)) or 0)))))
    except (TypeError, ValueError):
        return 0


def score(c):
    """0-21: six brain signals (0-3 each) + the category priority (3 / 2 / 1). Never the brain's own total."""
    br = {k: _sig(c, k) for k in SIGNALS}
    br["category_priority"] = PRIORITY_POINTS.get(CATEGORIES.get(c.get("category"), 3), 1)
    return sum(br.values()), br


def case_text(c, segs, a=None, b=None):
    try:
        a = parse_tc(c["in"]) if a is None else a
        b = parse_tc(c["out"]) if b is None else b
    except (KeyError, TypeError, ValueError):
        return ""
    return " ".join(s["text"] for s in segs or [] if a - 1 <= s["start"] <= b + 1)


def skip_reason(c, segs, cfg=None):
    """Hard filter before scoring -> reason or ''."""
    sk = c.get("skip") or {}
    if str(c.get("id")) in {str(x) for x in conf(cfg).get("blocked_case_ids") or []} or \
            (c.get("cause_no") and c.get("cause_no") in (conf(cfg).get("blocked_case_ids") or [])):
        return "blocked case (blocked_case_ids)"
    txt = case_text(c, segs)
    if sk.get("child_victim") or sk.get("child_sexual") or CHILD_STRONG.search(txt):
        return "skip list: child victim / child sexual content (limited ads)"
    if len(CHILD_WEAK.findall(txt)) >= 4 and (c.get("monetisation") or "").upper() == "LIMITED":
        return "skip list: child victim / child sexual content (limited ads)"
    if sk.get("graphic_injury_main"):
        return "skip list: graphic injury is the main story"
    return ""


# ------------------------------------------------------------------------------------------------ audio envelope
HOP = 0.1


def audio_env(media, work=None):
    """Loudness of the stream every 100 ms (dBFS, numpy array). Cached in work/v11_env.npy (one audio-only decode)."""
    import subprocess
    import numpy as np
    cache = Path(work) / "v11_env.npy" if work else None
    if cache and cache.exists():
        try:
            return np.load(cache)
        except (OSError, ValueError):
            pass
    sr = 8000
    n = int(sr * HOP)
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(media), "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                         stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
    out = []
    buf = b""
    while True:
        chunk = p.stdout.read(n * 2 * 600)
        if not chunk:
            break
        buf += chunk
        k = len(buf) // (n * 2)
        if k:
            a = np.frombuffer(buf[:k * n * 2], np.int16).astype(np.float32).reshape(k, n)
            out.append(10 * np.log10((a ** 2).mean(axis=1) / (32768.0 ** 2) + 1e-10))
            buf = buf[k * n * 2:]
    p.wait()
    env = np.concatenate(out) if out else np.zeros(0, np.float32)
    if cache:
        try:
            np.save(cache, env)
        except OSError:
            pass
    return env


def env_db(env, a, b):
    """Mean loudness of [a, b) seconds (dBFS) or None."""
    if env is None or not len(env):
        return None
    i, j = int(a / HOP), max(int(a / HOP) + 1, int(b / HOP))
    seg = env[i:j]
    if not len(seg):
        return None
    import numpy as np
    return float(10 * np.log10(np.mean(10 ** (seg / 10.0)) + 1e-12))


def _speech_floor(env, a, b):
    import numpy as np
    seg = env[int(a / HOP):int(b / HOP)] if env is not None else []
    if not len(seg):
        return -45.0
    return float(min(-36.0, np.percentile(seg, 10) + 10.0))


# ------------------------------------------------------------------------------------------------ case cleaning
def silence_cuts(c, segs, env, cfg=None, parts=None):
    """Spans to drop inside a case: silence over max_dead_air_seconds (court audio under the speech floor and no line
    starting in it) and muted-mic / sidebar stretches (no transcript words for 4+ s). Each cut keeps 0.35 s on both sides.
    -> [(a, b)] sorted, merged."""
    rules = conf(cfg).get("case_rules") or {}
    max_dead = float(rules.get("max_dead_air_seconds", 2.0))
    a0, b0 = parse_tc(c["in"]), parse_tc(c["out"])
    cuts = []
    keep = 0.35
    rng = parts or [(a0, b0)]
    starts = sorted(s["start"] for s in segs or [] if a0 - 1 <= s["start"] <= b0 + 1)
    if env is not None and len(env):
        thr = _speech_floor(env, a0, b0)
        for pa, pb in rng:
            i0, i1 = int(pa / HOP), int(pb / HOP)
            run_s = None
            for i in range(i0, min(i1, len(env)) + 1):
                quiet = i < min(i1, len(env)) and env[i] < thr
                if quiet and run_s is None:
                    run_s = i
                elif not quiet and run_s is not None:
                    s, e = run_s * HOP, i * HOP
                    # caption times run up to ~0.5 s off the sound: a line "starting" at the edge of a silence is its neighbour
                    if e - s > max_dead and not any(s + 0.8 < t < e - 0.8 for t in starts):
                        cuts.append((s + keep, e - keep))
                    run_s = None
    # no words for 4+ s while the video runs (muted mic, sidebar at the bench)
    cover = sorted((s["start"], s.get("end", s["start"])) for s in segs or [] if a0 - 1 <= s["start"] <= b0 + 1)
    merged = []
    for s, e in cover:
        if merged and s <= merged[-1][1] + 0.05:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    # only where the transcript is dense enough to trust (a sparse / cut-off transcript would cut real hearing), only gaps up
    # to 60 s (a sidebar / muted mic, not a missing caption block), and never more than 35 % of the case
    total = sum(pb - pa for pa, pb in rng)
    dense = len(starts) >= max(3, total / 30.0)
    words_cuts = []
    for pa, pb in rng if dense else []:
        prev = pa
        for s, e in merged:
            if e < pa or s > pb:
                continue
            if 4.0 <= s - prev <= 60.0:
                words_cuts.append((prev + 0.4, s - 0.4))
            prev = max(prev, e)
        if 4.0 <= pb - prev <= 60.0:
            words_cuts.append((prev + 0.4, pb - 0.6))
    if sum(y - x for x, y in words_cuts) <= 0.35 * max(total, 1):
        cuts += words_cuts
    out = merge_spans([(x, y) for x, y in cuts if y - x >= 0.5])
    if sum(y - x for x, y in out) > 0.5 * max(total, 1):      # half the case "silent": the audio / transcript is off, cut nothing
        return []
    return out


def merge_spans(sp):
    out = []
    for a, b in sorted(sp):
        if out and a <= out[-1][1] + 0.05:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def outcome_end(c, segs):
    """End of the LAST outcome line of the case (the full decision line, consecutive lines < 1.2 s apart, max 25 s) or None."""
    try:
        a, b = parse_tc(c["in"]), parse_tc(c["out"])
    except (KeyError, TypeError, ValueError):
        return None
    rt = None
    try:
        rt = parse_tc(c.get("ruling_tc")) if c.get("ruling_tc") else None
    except (TypeError, ValueError):
        rt = None
    lines = [s for s in segs or [] if a <= s["start"] <= b]
    hits = [i for i, s in enumerate(lines) if OUTCOME.search(s["text"]) and (rt is None or s["start"] >= rt - 5)]
    if not hits:
        if rt is None:
            return None
        hits = [i for i, s in enumerate(lines) if s["start"] >= rt - 1][:1]
        if not hits:
            return None
    i = hits[-1]
    t0, end = lines[i]["start"], lines[i].get("end", lines[i]["start"] + 3)
    j = i + 1
    while j < len(lines) and lines[j]["start"] - end < 1.2 and lines[j].get("end", lines[j]["start"]) - t0 <= 25:
        end = max(end, lines[j].get("end", lines[j]["start"] + 2))
        j += 1
    return end


def clean_case(c, segs, env, cfg, next_call=None):
    """v11 case cleaning, in place: OUT = 2.5 s after the outcome line (or the next case call, whichever first),
    _parts (an interrupted case's segments joined in time order), _cuts (dead air, muted mic, trims). -> notes."""
    notes = []
    hold = float((conf(cfg).get("case_rules") or {}).get("reaction_hold_seconds", 2.5))
    a, b = parse_tc(c["in"]), parse_tc(c["out"])
    if c.get("interrupted") and c.get("segments"):
        try:
            sp = merge_spans(sorted((parse_tc(s["in"]), parse_tc(s["out"])) for s in c["segments"]))
            if len(sp) > 1:
                c["_parts"] = [list(x) for x in sp]
                a, b = sp[0][0], sp[-1][1]
                c["in"], c["out"] = tc_down(a), tc_up(b)
                notes.append(f"{c.get('name')}: {len(sp)} parts joined in time order")
        except (KeyError, TypeError, ValueError):
            pass
    oe = outcome_end(c, segs)
    new_b = b
    if oe is not None and oe + hold < b:
        new_b = oe + hold
    if next_call is not None and a < next_call < new_b:
        new_b = next_call - 0.3
    if new_b < b - 0.5 and new_b - a >= 60:
        c["_out_before_v11"] = c["out"]
        c["out"] = tc_up(new_b)
        notes.append(f"{c.get('name')}: ends {fmt_dur(b - new_b)} earlier, {hold:g} s after the outcome line")
        c["phases"] = [p for p in c.get("phases") or [] if _sec(p.get("tc"), a) <= new_b - 0.2]
        if c.get("_parts"):
            c["_parts"] = [[x, min(y, new_b)] for x, y in c["_parts"] if x < new_b]
    parts = [tuple(x) for x in c.get("_parts") or [(a, parse_tc(c["out"]))]]
    cuts = silence_cuts(c, segs, env, cfg, parts)
    rt = _sec(c.get("ruling_tc"))
    trims = []
    for t in c.get("trims") or []:
        ta, tb = _sec(t.get("in")), _sec(t.get("out"))
        if ta is None or tb is None or tb - ta < 8 or tb - ta > 300:
            continue
        if not (a < ta < tb < parse_tc(c["out"])):
            continue
        if rt is not None and ta - 10 < rt < tb + 10:
            continue
        cuts.append((ta, tb))
        trims.append({"at": ta, "summary": str(t.get("summary") or "").strip()})
    # never cut the first second of the case (the call-out) or the outcome line + its reaction hold
    end = parse_tc(c["out"])
    guard = (oe if oe is not None and oe < end else end - hold) - 0.2
    cuts = [(max(x, a + 1.0), min(y, guard)) for x, y in cuts]
    cuts = [(x, y) for x, y in cuts if y - x >= 0.5]
    c["_cuts"] = [list(x) for x in merge_spans(cuts)]
    c["_trim_notes"] = trims
    cut_s = sum(y - x for x, y in c["_cuts"])
    if cut_s > 1:
        notes.append(f"{c.get('name')}: {len(c['_cuts'])} dead-air / trim cut(s), {fmt_dur(cut_s)} removed")
    return notes


def clean_len(c):
    from . import timeline as TL
    return TL.case_len(c)


def tc_up(sec):
    import math
    return fmt_tc(math.ceil(sec - 1e-6))


def tc_down(sec):
    import math
    return fmt_tc(math.floor(sec + 1e-6))


def _sec(v, default=None):
    try:
        return parse_tc(v)
    except (TypeError, ValueError, AttributeError):
        return default


# ------------------------------------------------------------------------------------------------ selection + ranking
def finalize(plan, cfg, segs, env=None, ui=print):
    """Script step after Pass A (mode all): skip list, cleaning, length, score thresholds, same-category merges, ranking
    with the categories alternated. Statuses set on plan["cases"]. -> units [[case, ...], ...] in publish order."""
    v = conf(cfg)
    mc = float(cfg.get("min_case_minutes", v.get("min_case_minutes", 8))) * 60
    cases = sorted([c for c in plan.get("cases", []) if isinstance(c, dict)], key=lambda c: _sec(c.get("in"), 0))
    calls = [_sec(c.get("in"), 0) for c in cases]
    cand = []
    for i, c in enumerate(cases):
        if c.get("status") in ("rejected", "carried"):
            continue
        nxt = calls[i + 1] if i + 1 < len(calls) else None
        try:
            for n in clean_case(c, segs, env, cfg, next_call=nxt):
                ui("  " + n)
        except Exception as e:  # noqa - cleaning is a bonus: the case keeps its Pass A range
            ui(f"  {c.get('name')}: cleaning skipped ({type(e).__name__}: {e})")
        tot, br = score(c)
        info = c.setdefault("v11", {})
        info.update(score=tot, breakdown=br, clean_len=round(clean_len(c), 1))
        c["_dur"] = clean_len(c)
        why = skip_reason(c, segs, cfg)
        if not why and _sig(c, "clear_outcome") == 0 and tot < 14:
            why = "no outcome in the footage (reset) and score under 14"
        if not why and tot < 7:
            why = f"score {tot}/21 is under 7"
        if not why and c["_dur"] < 120:
            why = "under 2:00 of hearing"
        if why:
            c["status"], c["reject_reason"] = "skipped", why
            info["skip_reason"] = why
            continue
        info.pop("skip_reason", None)
        cand.append(c)
    solos, pool = [], []
    for c in cand:
        tot = c["v11"]["score"]
        if c["_dur"] >= mc and tot >= 10:
            solos.append([c])
        else:
            pool.append(c)
    units = list(solos)
    merge = bool(v.get("merge_short_cases_same_category", True))
    left = []
    for cat in CATEGORIES:
        group = sorted([c for c in pool if c.get("category") == cat], key=lambda c: -c["v11"]["score"])
        while merge and len(group) >= 2:
            u = [group.pop(0)]
            while group and len(u) < 3 and (sum(x["_dur"] for x in u) < mc or len(u) < 2):
                u.append(group.pop(0))
            if len(u) >= 2 and sum(x["_dur"] for x in u) >= mc:
                units.append(u)
            else:
                left += u
                break
        left += group
    left += [c for c in pool if c.get("category") not in CATEGORIES]
    for c in left:
        pool_left(c, mc, v, units)
    used_ids = {x["id"] for u in units for x in u}
    for c in cand:
        if c["id"] in used_ids:
            c["status"] = "used"
            c.pop("reject_reason", None)
    order = _alternate(units)
    for k, u in enumerate(order, 1):
        for j, c in enumerate(u):
            c["rank"] = k
            c["v11"]["unit"] = [x["id"] for x in u]
            c["v11"]["lead"] = j == 0
    return order


def pool_left(c, mc, v, units):
    """A case that found no same-category partner: an 8+ min case of score 7-9 is skipped (spec) unless the style says
    "unpaired_7_9": "solo"; a short one is skipped."""
    if any(c in u for u in units):
        return
    if c["_dur"] >= mc and str(v.get("unpaired_7_9", "skip")) == "solo":
        units.append([c])
        return
    why = (f"score {c['v11']['score']}/21 (7-9 = merge) and no same-category case to join" if c["_dur"] >= mc
           else f"under {fmt_dur(mc)} and no same-category case to join")
    c["status"], c["reject_reason"] = "skipped", why
    c["v11"]["skip_reason"] = why


def unit_score(u):
    return max(c["v11"]["score"] for c in u)


def _alternate(units):
    """Highest score first, but never the same category twice in a row while another category is left."""
    left = sorted(units, key=lambda u: (-unit_score(u), -sum(c["_dur"] for c in u)))
    out, prev = [], None
    while left:
        pick = next((u for u in left if u[0].get("category") != prev), left[0])
        left.remove(pick)
        out.append(pick)
        prev = pick[0].get("category")
    return out


def tier(score_):
    return "lead video of the day" if score_ >= 14 else "publish" if score_ >= 10 else "merge" if score_ >= 7 else "skip"


# ------------------------------------------------------------------------------------------------ transcript helpers
def _lines(segs, a, b):
    return [s for s in segs or [] if a <= s["start"] < b]


def _speaker(text):
    from . import speakers as SP
    return SP.guess(text)


def _raised(env, s, base):
    lv = env_db(env, s["start"], max(s["start"] + 0.5, s.get("end", s["start"] + 1)))
    return lv is not None and base is not None and lv - base >= 6.0


# ------------------------------------------------------------------------------------------------ hook selector
def hook_select(c, segs, env=None, cfg=None):
    """Spec section 6: the 1-2 consecutive lines with the best hook score, as a 10-15 s window that ends before the outcome.
    -> (in, out, text, score) or None."""
    hmin, hmax = float((cfg or {}).get("hook_min", 10)), float((cfg or {}).get("hook_max", 15))
    a, b = parse_tc(c["in"]), parse_tc(c["out"])
    rt = _sec(c.get("ruling_tc")) or b
    res_words = {w for w in re.findall(r"[a-z0-9]+", str((c.get("result") or {}).get("sentence", "")).lower()) if len(w) > 3}
    lines = _lines(segs, a + 3, rt - 1)
    base = env_db(env, a, b) if env is not None else None
    best = None
    for i in range(len(lines)):
        for k in (1, 2):
            grp = lines[i:i + k]
            if len(grp) < k:
                continue
            txt = " ".join(s["text"] for s in grp)
            sc = 0
            who = _speaker(txt)
            if (NUMBER_W.search(txt) and SENTENCE_W.search(txt)) or REFUSAL.search(txt):
                sc += 3 if who != "LAWYER" else 1
            if any(_raised(env, s, base) for s in grp) and who != "JUDGE":
                sc += 3
            if re.search(r"\b(you|he|she|i|they)\b", txt, re.I) and (SENTENCE_W.search(txt) or REFUSAL.search(txt)):
                sc += 2
            if len(txt.split()) < 12:
                sc += 1
            if OUTCOME.search(txt) or (res_words and len(res_words & set(re.findall(r"[a-z0-9]+", txt.lower()))) >= 2):
                sc -= 5
            s0 = grp[0]["start"]
            e0 = grp[-1].get("end", grp[-1]["start"] + 3)
            ha = max(a, s0 - 0.6)
            hb = min(rt - 1.1, max(ha + hmin, min(e0 + 0.6, ha + hmax)))
            if hb - ha < hmin - 0.01:
                ha = max(a, hb - hmin)
            if hb - ha < hmin - 0.01 or hb > rt - 1.05:
                continue
            if best is None or sc > best[3]:
                best = (ha, hb, txt, sc)
    return best


# ------------------------------------------------------------------------------------------------ key-phrase callouts
def callout_score(s, env=None, base=None):
    t = s["text"]
    sc = 0
    if REFUSAL.search(t) or (SENTENCE_W.search(t) and re.search(r"\bsentenc|prison|state jail|revok", t, re.I)):
        sc += 3
    if NUMBER_W.search(t):
        sc += 2
    if _speaker(t) == "JUDGE" and (JUDGE_Q.search(t) or t.strip().endswith("?")):
        sc += 1
    if env is not None and _raised(env, s, base):
        sc += 2
    if PROFANITY.search(t) or INSULT.search(t):
        sc += 1
    return sc


NUM_TOKENS = {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "fifteen",
              "twenty", "thirty", "forty", "fifty", "hundred", "first", "second", "third", "fourth", "fifth", "sixth",
              "seventh", "eighth", "ninth", "tenth"}
UNIT = re.compile(r"^(years?|months?|days?|violations?|times|dwis?|probations?|priors?|chances?|tests?|convictions?)$", re.I)
TRIGGER = re.compile(r"^(not|never|no|refus\w*|den(y|ied)|revok\w*|reject\w*|sentenc\w*|prison|jail|funny|stop|liar|lying|"
                     r"ridiculous|guilty|granted|accept\w*)$", re.I)
LEAD_CUT = re.compile(r"^(i am|i'm|i will|i'll|i have|i've|i|this is|that is|it is|it's|that's|well|so|and|but|now|okay|ok|"
                      r"all right|alright|um|uh|yes|no,)\s+", re.I)


def trim_phrase(text, lo=3, hi=7):
    """The words said, trimmed to 3-7 around the trigger (a number + unit, else a refusal / sentence word), inside ONE clause,
    verb + number kept ("Judge: I am not accepting this plea" -> "NOT ACCEPTING THIS PLEA"). -> (TEXT, ACCENT) or (None, None)."""
    t = re.sub(r"^\s*[A-Za-z .']{2,20}:\s+", "", text or "")              # "Judge: ..." speaker prefix
    clauses = [c.strip() for c in re.split(r"[.?!;:]+|,\s+(?=(and|but|so)\b)", t) if c and c.strip() and c.strip() not in ("and", "but", "so")]
    best = None
    for cl in clauses:
        words = [w for w in re.findall(r"[A-Za-z0-9$'%-]+", cl) if re.search(r"[A-Za-z0-9]", w)]
        low = [w.lower() for w in words]
        anchor, score_ = None, 0
        for i, w in enumerate(low):
            if (re.match(r"^\$?\d", w) or w in NUM_TOKENS) and i + 1 < len(low) and UNIT.match(low[i + 1]):
                anchor, score_ = i, 3
                break
        if anchor is None:
            for i, w in enumerate(low):
                if TRIGGER.match(w):
                    anchor, score_ = i, 2
                    break
        if anchor is None:
            anchor, score_ = len(words) // 2, 0
        if len(words) >= lo and (best is None or score_ > best[0]):
            best = (score_, words, anchor)
    if not best:
        return None, None
    _sc, words, anchor = best
    low = [w.lower() for w in words]
    is_unit = anchor + 1 < len(low) and UNIT.match(low[anchor + 1])
    unit_end = anchor + 2 if is_unit else anchor + 1
    s0 = max(0, anchor - (4 if is_unit else 2))
    e0 = min(len(words), max(unit_end, s0 + lo) if is_unit else s0 + hi + 2)
    seg = words[s0:e0]
    while len(seg) < lo and e0 < len(words):
        seg.append(words[e0])
        e0 += 1
    phrase = " ".join(seg)
    for _ in range(3):
        m = LEAD_CUT.match(phrase)
        if m and len(phrase[m.end():].split()) >= lo:
            phrase = phrase[m.end():]
    seg = phrase.split()
    if len(seg) > hi:
        seg = seg[len(seg) - hi:] if unit_end >= len(words) - 1 else seg[:hi]
    if len(seg) < lo:
        return None, None
    acc = next((w for w in seg if re.match(r"^\$?\d", w) or w.lower() in NUM_TOKENS), None) or \
        next((w for w in seg if TRIGGER.match(w)), seg[0])
    return " ".join(seg).upper(), acc.upper()


def auto_callouts(c, segs, env=None, parts=None):
    """Callout candidates from the transcript (spec section 7 trigger >= 3). -> [{"tc","text","accent","score","auto"}]"""
    a, b = parse_tc(c["in"]), parse_tc(c["out"])
    base = env_db(env, a, b) if env is not None else None
    out = []
    for s in _lines(segs, a + 2, b - 1):
        sc = callout_score(s, env, base)
        if sc < 3:
            continue
        tx, acc = trim_phrase(s["text"])
        if tx:
            out.append({"tc": tc_down(s["start"]), "text": tx, "accent": acc, "score": sc, "auto": True})
    return out


def snap_out_of_cut(t, c):
    """A time inside a dead-air / trim cut moves to the end of that cut (the next second that is shown)."""
    for x, y in c.get("_cuts") or []:
        if x - 0.01 <= t <= y + 0.01:
            return y + 0.05
    return t


def _in_cut(t, c):
    return any(x - 0.01 <= t <= y + 0.01 for x, y in (c.get("_cuts") or [])) or \
        (c.get("_parts") and not any(x <= t <= y for x, y in c["_parts"]))


def words_said(text, segs, tc, win=6.0):
    """Share of the callout's words that are in the transcript within +-win s of tc."""
    tw = [w for w in re.findall(r"[a-z0-9']+", (text or "").lower()) if len(w) > 1]
    if not tw:
        return 0.0
    near = " ".join(s["text"] for s in segs or [] if tc - win <= s["start"] <= tc + win).lower()
    have = set(re.findall(r"[a-z0-9']+", near))
    return sum(1 for w in tw if w in have) / len(tw)


def plan_callouts(v, vc, segs, env, cfg):
    """The final callout list of one video: the brain's (when the words were really said there) + transcript callouts
    until there is one per 5 min of case time; at least 8 s apart, max 3 per 60 s, never in a cut. -> list (stream tc)."""
    t = (conf(cfg).get("text") or {}).get("callout") or {}
    gap, per_min = float(t.get("min_gap_seconds", 8)), int(t.get("max_per_minute_heated", 3))
    lo, hi = int(t.get("words_min", 3)), int(t.get("words_max", 7))
    out = []
    for c in vc:
        a, b = parse_tc(c["in"]), parse_tc(c["out"])
        cand = []
        for x in v.get("callouts") or []:
            if not isinstance(x, dict):
                continue
            tc = _sec(x.get("tc"))
            txt = re.sub(r"\s+", " ", str(x.get("text") or "")).strip()
            n = len(txt.split())
            tc = snap_out_of_cut(tc, c) if tc is not None else None
            if tc is None or not (a + 1 <= tc <= b - 3) or not (lo <= n <= hi) or _in_cut(tc, c):
                continue
            if words_said(txt, segs, tc) < 0.6:
                continue
            acc = str(x.get("accent") or "").strip()
            if acc.upper() not in txt.upper().split():
                acc = trim_phrase(txt)[1] or txt.split()[0]
            cand.append({"tc": tc, "text": txt.upper(), "accent": acc.upper(), "score": 9, "case_id": c["id"]})
        auto = [dict(x, tc=snap_out_of_cut(parse_tc(x["tc"]), c), case_id=c["id"]) for x in auto_callouts(c, segs, env)]
        auto = [x for x in auto if not _in_cut(x["tc"], c) and a + 1 <= x["tc"] <= b - 3]
        chosen = []

        def fits(tc):
            if any(abs(tc - y["tc"]) < gap for y in chosen):
                return False
            return sum(1 for y in chosen if abs(tc - y["tc"]) < 60) < per_min

        for x in sorted(cand, key=lambda x: x["tc"]):
            if fits(x["tc"]):
                chosen.append(x)
        need = max(1, int(clean_len(c) // 300))
        for x in sorted(auto, key=lambda x: -x["score"]):
            if len(chosen) >= max(need, len(cand)) + 2:
                break
            # fill the 5-minute windows that have no callout first
            win = int((x["tc"] - a) // 300)
            if any(int((y["tc"] - a) // 300) == win for y in chosen) and len(chosen) >= need:
                continue
            if fits(x["tc"]):
                chosen.append(x)
        out += sorted(chosen, key=lambda x: x["tc"])
    return out


def plan_context(v, vc, segs, cfg):
    """Context overlays: fact, 4-8 words, >= 20 s after IN / 15 s before OUT, ~every 5 min, never in a cut, plus the
    summaries of trimmed readings. -> [{"tc","text","case_id","kind"}]"""
    t = (conf(cfg).get("text") or {}).get("context_overlay") or {}
    lo, hi = int(t.get("words_min", 4)), int(t.get("words_max", 8))
    every = float(t.get("every_minutes", 5)) * 60
    out = []
    for c in vc:
        a, b = parse_tc(c["in"]), parse_tc(c["out"])
        got = []
        for o in v.get("overlays") or []:
            if not isinstance(o, dict) or o.get("kind", "fact") != "fact":
                continue
            tc = _sec(o.get("tc"))
            txt = re.sub(r"\s+", " ", str(o.get("text") or "")).strip().rstrip(".")
            tc = snap_out_of_cut(tc, c) if tc is not None else None
            if tc is None or not (a + 20 <= tc <= b - 15) or _in_cut(tc, c) or not (lo <= len(txt.split()) <= hi) or "?" in txt:
                continue
            if not V10.numbers_in_title_ok(txt, case_text(c, segs, a, tc + 2))[0]:
                continue
            if any(abs(tc - g["tc"]) < every * 0.6 for g in got):
                continue
            got.append({"tc": tc, "text": txt.upper(), "case_id": c["id"], "kind": "fact"})
        for tr in c.get("_trim_notes") or []:
            s = re.sub(r"\s+", " ", tr.get("summary") or "").strip().rstrip(".")
            if lo <= len(s.split()) <= hi:
                got.append({"tc": tr["at"], "text": s.upper(), "case_id": c["id"], "kind": "trim"})
        out += sorted(got, key=lambda g: g["tc"])
    return out


# ------------------------------------------------------------------------------------------------ validator
def check_case(c, cfg, E, W, segs=None):
    if c.get("status") != "used":
        return
    w = f"case {c.get('id')} ({c.get('name')})"
    why = skip_reason(c, segs, cfg) if segs is not None else ""
    if why:
        E.append(f"{w}: V11-S {why} - this case is never published: set its status to \"rejected\"")
    if c.get("category") not in CATEGORIES:
        E.append(f"{w}: V11-1 category must be one of {', '.join(CATEGORIES)} (got {c.get('category')!r})")
    ct = c.get("case_types")
    if not isinstance(ct, list) or not ct or any(x not in CASE_TYPES for x in ct):
        E.append(f"{w}: V11-1 case_types must be a list from {', '.join(CASE_TYPES)} (got {ct!r})")
    sg = c.get("signals")
    if not isinstance(sg, dict):
        E.append(f"{w}: V11-1 signals missing ({', '.join(SIGNALS)}: 0-3 each)")
    else:
        for k in SIGNALS:
            x = sg.get(k)
            if not isinstance(x, (int, float)) or isinstance(x, bool) or not (0 <= x <= 3):
                E.append(f"{w}: V11-1 signals.{k} missing or outside 0-3")


VO_SOFT_SHORT = 8          # last resort: a voice-over up to 8 words under its band still reads fine (a warning, not a stop)


def _vo_words(name, text, lo, hi, max_s, wps, E, w, W=None):
    n = V.n_words(text or "")
    if not (text or "").strip():
        E.append(f"{w}: {name} is empty")
        return
    if not (lo <= n <= hi):
        msg = f"{w}: {name} is {n} words, must be {lo}-{hi} (real count)"
        (W if W is not None and lo - VO_SOFT_SHORT <= n < lo else E).append(msg + ("  (short - reads fine)" if W is not None and lo - VO_SOFT_SHORT <= n < lo else ""))
    if V.est_seconds(text, wps) > max_s - 0.3:
        E.append(f"{w}: {name} reads ~{V.est_seconds(text, wps):.1f}s - must stay <= {max_s:g} s")
    low = text.lower()
    for ph in V.BANNED_VO:
        if ph in low:
            E.append(f"{w}: {name} uses banned phrase '{ph}'")


def check_titles(v, vc, segs, judge, cfg, E, W):
    if cfg.get("_titles_soft"):
        # last resort (see last_resort): faults of the alternative titles warn, slot 1 / the 5-title shape still block
        E2 = []
        _check_titles(v, vc, segs, judge, cfg, E2, W)
        for e in E2:
            (W if re.search(r"\[slot [2-5]\]", e) else E).append(e + ("  (edit it in titles.txt)" if "[slot" in e else ""))
        return
    _check_titles(v, vc, segs, judge, cfg, E, W)


def _check_titles(v, vc, segs, judge, cfg, E, W):
    w = f"video {v.get('n', '?')}"
    ts = [t for t in v.get("titles") or [] if isinstance(t, dict)]
    tcfg = conf(cfg).get("titles") or {}
    lo, hi = (tcfg.get("length_chars") or [55, 80])
    banned = tcfg.get("banned_phrases") or BANNED_TITLE
    if len(ts) != 5 or sorted(int(t.get("slot") or 0) for t in ts) != [1, 2, 3, 4, 5]:
        E.append(f"{w}: T-21 need exactly 5 titles with slot 1-5 (got {[t.get('slot') for t in ts]})")
        return
    pats = [t.get("pattern") for t in ts]
    if any(p not in TITLE_PATTERNS for p in pats) or len(set(pats)) != 5:
        E.append(f"{w}: T-22 every title needs a different approved pattern ({', '.join(TITLE_PATTERNS)}), got {pats}")
    by = {int(t["slot"]): t for t in ts}
    cat = vc[0].get("category")
    if by[1].get("pattern") not in SLOT1_BEST.get(cat, set(TITLE_PATTERNS)):
        W.append(f"{w} [slot 1]: T-23 best pattern for {cat} is {sorted(SLOT1_BEST.get(cat, []))}")
    if by[2].get("pattern") not in ("even_stunned", "bigger_problem"):
        E.append(f"{w} [slot 2]: T-23 slot 2 must be even_stunned or bigger_problem")
    if by[3].get("pattern") != "thought_twist":
        E.append(f"{w} [slot 3]: T-23 slot 3 must be thought_twist")
    if by[5].get("pattern") != "one_moment":
        E.append(f"{w} [slot 5]: T-23 slot 5 must be one_moment")
    if not NUM_WORD_START.match(by[4].get("text") or ""):
        E.append(f"{w} [slot 4]: T-23 slot 4 must START with a number from the case: {by[4].get('text')!r}")
    ctext = " ".join(case_text(c, segs) for c in vc) if segs is not None else ""
    jl = short_judge(judge).lower()
    jfull = (judge or "").lower()
    seen = []
    for t in ts:
        tx = (t.get("text") or "").strip()
        tw = f"{w} [slot {t.get('slot')}]"
        if not (lo <= len(tx) <= hi):
            E.append(f"{tw}: T-24 is {len(tx)} characters (must be {lo}-{hi}): {tx!r}")
        caps = V10._caps_words(tx)
        if len(caps) > int(tcfg.get("max_caps_words", 1)):
            E.append(f"{tw}: T-25 at most one word in ALL CAPS, found {caps}: {tx!r}")
        for bp in banned:
            if bp.lower() in tx.lower():
                E.append(f"{tw}: T-26 banned phrase {bp!r}: {tx!r}")
        if PROFANITY.search(re.sub(r"\w\*\w*", "", tx)):
            E.append(f"{tw}: T-27 no profanity in titles: {tx!r}")
        if ":" in tx or V10.EMOJI.search(tx):
            E.append(f"{tw}: T-27 no colon / emoji: {tx!r}")
        nj = tx.lower().count(jl) + (tx.lower().count(jfull) if jfull and jfull != jl and jfull not in jl else 0)
        if nj > 1:
            E.append(f"{tw}: T-28 the judge is named {nj} times (at most once): {tx!r}")
        if segs is not None:
            ok, missing = V10.numbers_in_title_ok(tx, ctext)
            if not ok:
                E.append(f"{tw}: T-29 numbers {missing} not found in this case's transcript")
            for q in re.findall(r'"([^"]{4,})"', tx):
                if not V10.quote_in_transcript(q, ctext):
                    E.append(f"{tw}: T-29 quote {q!r} does not match the transcript")
        for c in vc:
            sur = [x for x in re.split(r"\s+", (c.get("name") or "").strip().lower()) if len(x) >= 4]
            if sur and re.search(r"\b" + re.escape(sur[-1]) + r"\b", tx.lower()):
                E.append(f"{tw}: T-30 title contains the defendant's surname ('{sur[-1]}') - use roles/pronouns")
        if t.get("pattern") != "sentenced" and re.search(r"\bgets? (probation|prison|\d+\s*years?)\b|\bfound guilty\b", tx.lower()):
            E.append(f"{tw}: T-31 title states the outcome - only the 'sentenced' pattern may: {tx!r}")
        first3 = " ".join(re.findall(r"[a-z0-9']+", tx.lower())[:3])
        if first3 in seen:
            E.append(f"{tw}: T-32 two titles start with the same three words ('{first3}')")
        seen.append(first3)


def check_video(v, vc, segs, cfg, judge, E, W):
    """v11 rules for one video object (replaces the v10 VO / hook / quiz / thumbnail / title rules)."""
    w = f"video {v.get('n', '?')}"
    wps = cfg.get("wps", 2.6)
    vv = conf(cfg)
    s_lo, s_hi = (vv.get("setup_voice") or {}).get("words") or [35, 45]
    b_lo, b_hi = (vv.get("bridge_voice") or {}).get("words") or [20, 35]
    o_lo, o_hi = (vv.get("outro") or {}).get("words") or [20, 30]
    ids = [c["id"] for c in vc]
    if not (1 <= len(ids) <= 6):
        E.append(f"{w}: V11-V needs 1-6 cases, has {len(ids)}")
    SW = W if cfg.get("_titles_soft") else None        # last resort: a slightly short voice-over warns
    _vo_words("vo1 (setup)", (v.get("vo1") or {}).get("text", ""), s_lo, s_hi, 18.0, wps, E, w, SW)
    brs = {b.get("after_case_id"): b for b in v.get("bridges") or [] if isinstance(b, dict)}
    for i in range(len(ids) - 1):
        b = brs.get(ids[i])
        if not b:
            E.append(f"{w}: missing setup voice (bridge) for case {ids[i + 1]} (after_case_id {ids[i]})")
        else:
            _vo_words(f"bridge{i + 1} (setup)", b.get("text", ""), s_lo, s_hi, 18.0, wps, E, w, SW)
    if set(brs) - set(ids[:-1]):
        E.append(f"{w}: bridges reference seams that do not exist: {sorted(set(brs) - set(ids[:-1]), key=str)}")
    _vo_words("vo_final (outro)", (v.get("vo_final") or {}).get("text", ""), o_lo, o_hi,
              float((vv.get("outro") or {}).get("max_seconds", 15)) + 0.3, wps, E, w, SW)
    last = None
    for x in sorted((x for x in v.get("explainers") or [] if isinstance(x, dict)), key=lambda x: _sec(x.get("tc"), 0)):
        tc = _sec(x.get("tc"))
        if tc is None or not any(parse_tc(c["in"]) + 20 <= tc <= parse_tc(c["out"]) - 10 for c in vc):
            E.append(f"{w}: explainer {x.get('tc')} must sit inside a case (not in its first 20 s / last 10 s)")
            continue
        _vo_words(f"explainer {x.get('tc')}", x.get("text", ""), b_lo, b_hi, 18.0, wps, E, w, SW)
        if last is not None and tc - last < 60 * float((vv.get("bridge_voice") or {}).get("min_gap_minutes", 5)):
            E.append(f"{w}: explainers {fmt_tc(last)} and {x.get('tc')} are less than 5 min apart")
        last = tc
    # hook: 10-15 s inside the lead case, ends before the outcome
    lead = vc[0]
    hk = v.get("hook") or {}
    ha, hb = _sec(hk.get("in")), _sec(hk.get("out"))
    if ha is None or hb is None:
        E.append(f"{w}: hook in/out missing")
    else:
        hmin, hmax = cfg.get("hook_min", 10), cfg.get("hook_max", 15)
        if not (hmin - 0.4 <= hb - ha <= hmax + 0.5):
            E.append(f"{w}: hook is {hb - ha:.1f}s - must be {hmin:.0f}-{hmax:.0f} s")
        la, lb = parse_tc(lead["in"]), parse_tc(lead["out"])
        if not (la - 1 <= ha and hb <= lb + 1):
            E.append(f"{w}: hook {hk.get('in')}-{hk.get('out')} must be inside the lead case ({lead['in']}-{lead['out']})")
        rt = _sec(lead.get("ruling_tc"))
        if rt is not None and hb > rt - 0.3:
            E.append(f"{w}: V11-H hook must END BEFORE the outcome (ruling at {lead.get('ruling_tc')})")
    hl = str(hk.get("headline") or "").strip()
    if not (3 <= len(hl.split()) <= 7):
        E.append(f"{w}: hook.headline (the hook callout) must be 3-7 words, got {len(hl.split())}: {hl!r}")
    # thumbnail
    th = v.get("thumbnail") or {}
    tx = (th.get("text") or "").strip()
    tw = [x for x in re.findall(r"[A-Za-z0-9$'!?.-]+", tx) if re.search(r"[A-Za-z0-9]", x)]
    lo_, hi_ = (vv.get("thumbnail") or {}).get("words") or [3, 4]
    if not (lo_ <= len(tw) <= hi_) or "\n" in tx:
        # last resort (cfg _titles_soft): a short thumbnail line ('7 YEARS') still renders - a warning to edit, not a stop
        (W if cfg.get("_titles_soft") and tw and "\n" not in tx else E).append(
            f"{w}: thumbnail text must be ONE line of {lo_}-{hi_} words, got {len(tw)}: {tx!r}")
    gold = (th.get("gold_word") or "").strip().strip(".,!?\"'").lower()
    if not gold or gold not in [x.lower().strip(".,!?\"'") for x in tw]:
        E.append(f"{w}: gold_word must be exactly one word from the thumbnail text")
    if PROFANITY.search(re.sub(r"\w\*\w*", "", tx)) or "*" in tx:
        E.append(f"{w}: thumbnail text has profanity (even starred is banned)")
    wa, wb = _sec(th.get("window_in")), _sec(th.get("window_out"))
    if wa is None or wb is None or not any(parse_tc(c["in"]) <= wa and wb <= parse_tc(c["out"]) + 1 for c in vc):
        E.append(f"{w}: thumbnail window must sit inside one of this video's case ranges")
    check_titles(v, vc, segs, judge, cfg, E, W)
    # on-screen text (wording only - the script fixes timing)
    for x in v.get("callouts") or []:
        if not isinstance(x, dict):
            continue
        n = len(str(x.get("text") or "").split())
        if not (3 <= n <= 7):
            E.append(f"{w}: callout {x.get('tc')}: O-08 text must be 3-7 words said, got {n}")
    for o in v.get("overlays") or []:
        if not isinstance(o, dict):
            continue
        n = len(str(o.get("text") or "").split())
        if o.get("kind", "fact") != "fact":
            E.append(f"{w}: overlay {o.get('tc')}: O-09 kind must be 'fact' in this style")
        elif not (4 <= n <= 8):
            E.append(f"{w}: overlay {o.get('tc')}: O-09 context overlay must be 4-8 words, got {n}")
        elif segs is not None and o.get("evidence"):
            ctext = " ".join(case_text(c, segs) for c in vc)
            if not V10.quote_in_transcript(o["evidence"], ctext):
                E.append(f"{w}: overlay {o.get('tc')}: O-09 evidence quote not found in the transcript")


def fix_video(v, vc, segs, cfg, env=None):
    """Script repairs before the validator judges a v11 video (timing is arithmetic, not writing). -> notes."""
    notes = []
    if not isinstance(v, dict) or not vc:
        return notes
    v.setdefault("quiz", None)
    if isinstance(v.get("vo1"), str):
        v["vo1"] = {"text": v["vo1"]}
    if isinstance(v.get("vo_final"), str):
        v["vo_final"] = {"text": v["vo_final"]}
    v["case_ids"] = [c["id"] for c in vc]
    lead = vc[0]
    # hook selector: the brain's hook when it is valid and scores as well; else the best transcript window
    hk = v.get("hook") if isinstance(v.get("hook"), dict) else {}
    pick = hook_select(lead, segs, env, cfg) if segs else None
    ha, hb = _sec(hk.get("in")), _sec(hk.get("out"))
    rt = _sec(lead.get("ruling_tc")) or parse_tc(lead["out"])
    ok_brain = (ha is not None and hb is not None and float(cfg.get("hook_min", 10)) - 0.4 <= hb - ha <= float(cfg.get("hook_max", 15)) + 0.5
                and parse_tc(lead["in"]) - 1 <= ha and hb <= rt - 0.3)
    if pick and (not ok_brain or pick[3] >= 6):
        bs = None
        if ok_brain:
            txt = " ".join(s["text"] for s in segs if ha <= s["start"] < hb)
            bs = (3 if (NUMBER_W.search(txt) or REFUSAL.search(txt)) else 0) + (1 if len(txt.split()) < 30 else 0) + 2
        if not ok_brain or pick[3] > (bs or 0):
            hk.update({"in": tc_down(pick[0]), "out": tc_down(pick[1]) if pick[1] - int(pick[0]) >= float(cfg.get("hook_min", 10)) else tc_up(pick[1]), "spoken": pick[2]})
            tx, _acc = trim_phrase(pick[2])
            if tx and not (3 <= len(str(hk.get("headline") or "").split()) <= 7 and
                           words_said(hk.get("headline"), segs, pick[0], 15) >= 0.6):
                hk["headline"] = tx
            notes.append(f"hook picked by the hook selector: {hk['in']}-{hk['out']} (score {pick[3]})")
    hl = str(hk.get("headline") or "").strip().rstrip(".")
    if len(hl.split()) > 7:
        hl = " ".join(hl.split()[:7])
    hk["headline"] = hl
    v["hook"] = hk
    # titles: slot 1 = default upload title (primary); ctr_rank = slot; style = pattern (sheets / ranking read "style")
    ts = [t for t in v.get("titles") or [] if isinstance(t, dict)]
    for t in ts:
        try:
            t["slot"] = int(t.get("slot") or 0)
        except (TypeError, ValueError):
            t["slot"] = 0
        t["primary"] = t["slot"] == 1
        t["ctr_rank"] = t["slot"]
        t["style"] = t.get("pattern") or t.get("style")
        if t["primary"]:
            t.setdefault("primary_why", "slot 1: best approved pattern for the category")
    v["titles"] = sorted(ts, key=lambda t: t["slot"])
    th = v.get("thumbnail") if isinstance(v.get("thumbnail"), dict) else {}
    th["placement"] = "top"
    wa, wb = _sec(th.get("window_in")), _sec(th.get("window_out"))
    if wa is None or wb is None or not any(parse_tc(c["in"]) <= wa and wb <= parse_tc(c["out"]) + 1 for c in vc):
        # 2026-12-14 (0oG8RyxtKTc): cleaning shortened the case and the brain's window fell outside -> the seconds
        # just before the lead case's ruling (the face at the moment of the outcome), inside the case
        la, lb = parse_tc(lead["in"]), parse_tc(lead["out"])
        r = _sec(lead.get("ruling_tc"))
        r = r if r is not None and la + 8 <= r <= lb else max(la + 8, lb - 5)
        th["window_in"], th["window_out"] = tc_down(max(la, r - 6)), tc_down(min(lb, r + 2))
        notes.append(f"thumbnail window set by the script to {th['window_in']}-{th['window_out']}")
    if th.get("text"):
        th["text"] = re.sub(r"\s+", " ", str(th["text"]).replace("\n", " ")).strip()
    v["thumbnail"] = th
    # explainers: snapped to the nearest pause (no line starting within +-1 s), never in a cut, >= 5 min apart
    ex = []
    for x in sorted((x for x in v.get("explainers") or [] if isinstance(x, dict) and _sec(x.get("tc")) is not None),
                    key=lambda x: _sec(x["tc"])):
        tc = _sec(x["tc"])
        c = next((c for c in vc if parse_tc(c["in"]) + 20 <= tc <= parse_tc(c["out"]) - 10), None)
        if not c:
            notes.append(f"explainer {x['tc']} dropped (not inside a case)")
            continue
        starts = [s["start"] for s in segs or [] if tc - 20 <= s["start"] <= tc + 20]
        best = tc
        if starts:
            gaps = sorted(((abs(s - tc), s) for s in starts), key=lambda g: g[0])
            best = gaps[0][1] - 0.2
        if _in_cut(best, c):
            best = next((y + 0.05 for x0, y in c.get("_cuts") or [] if x0 <= best <= y), best)
        if ex and best - _sec(ex[-1]["tc"]) < 300:
            notes.append(f"explainer {x['tc']} dropped (less than 5 min after the one before)")
            continue
        ex.append(dict(x, tc=fmt_tc(best)))
    v["explainers"] = ex
    # chapters out of cut / gap spans
    for ch in v.get("chapters") or []:
        t = _sec(ch.get("tc") if isinstance(ch, dict) else None)
        if t is None:
            continue
        c = next((c for c in vc if parse_tc(c["in"]) - 0.01 <= t <= parse_tc(c["out"]) + 0.01), None)
        if c and _in_cut(t, c):
            nt = next((y + 0.05 for x0, y in c.get("_cuts") or [] if x0 - 0.01 <= t <= y + 0.01), None)
            if nt is None and c.get("_parts"):
                nt = next((x0 for x0, _y in c["_parts"] if x0 > t), None)
            if nt is not None:
                ch["tc"] = tc_up(nt)
                notes.append(f"chapter moved out of a cut to {ch['tc']}")
    # chapters: never in the last ~30 s of the last case (outro + end screen follow: YouTube needs none in the last 60 s)
    from . import timeline as TL
    lastc = vc[-1]
    lp = TL.case_parts(lastc)
    keep_ch = []
    l_in, l_out, first_in = parse_tc(lastc["in"]), parse_tc(lastc["out"]), parse_tc(vc[0]["in"])
    for ch in v.get("chapters") or []:
        t = _sec(ch.get("tc") if isinstance(ch, dict) else None)
        # only a chapter INSIDE the last case: the last case is not always the latest in the stream (category order /
        # a passenger added at the end, 92jqX0VM0yM: 5 chapters of earlier-played, later-in-stream cases were dropped)
        if t is not None and l_in - 0.01 <= t <= l_out + 0.01 and abs(t - first_in) > 1.0:
            after = sum(max(0.0, b - max(a, t)) for a, b in lp)
            if after < 30:
                notes.append(f"chapter {ch.get('tc')} dropped (in the last 60 s of the video)")
                continue
        keep_ch.append(ch)
    if keep_ch != (v.get("chapters") or []):
        v["chapters"] = keep_ch
    try:                                         # too few left: the script adds chapters at real moments (V-04 minimum)
        from .validate import fill_chapters
        n_add = fill_chapters(v, {c["id"]: c for c in vc}, cfg)
        if n_add:
            notes.append(f"{n_add} chapter(s) added by the script")
    except Exception:  # noqa - the validator reports the count; the brain repairs it
        pass
    # chapters that no case holds (the case IN moved to its call-out - 0oG8RyxtKTc "chapter 0:25:00 is not inside any
    # case range"): onto the IN of the case starting within 5 min after them, else dropped; a case with no chapter at
    # all gets one at its IN (every case needs one)
    from .validate import _first, _short
    fixed = []
    for ch in v.get("chapters") or []:
        t = _sec(ch.get("tc")) if isinstance(ch, dict) else None
        if t is None:
            continue
        if not any(parse_tc(c["in"]) - 1.0 <= t <= parse_tc(c["out"]) + 1.0 for c in vc):
            nxt = min((c for c in vc if 0 < parse_tc(c["in"]) - t <= 300), key=lambda c: parse_tc(c["in"]), default=None)
            if nxt is None:
                notes.append(f"chapter {ch.get('tc')} dropped (outside every case)")
                continue
            ch = dict(ch, tc=nxt["in"])
            notes.append(f"chapter moved onto the case IN {nxt['in']}")
        fixed.append(ch)
    for c in vc:
        a, b = parse_tc(c["in"]), parse_tc(c["out"])
        if not any(a - 1.0 <= _sec(ch["tc"]) <= b + 1.0 for ch in fixed):
            fixed.append({"tc": c["in"], "label": f"{_first(c)} faces {_short(str(c.get('charge') or 'the judge'), 34)}"[:60]})
            notes.append(f"chapter added at {c['in']} (case {c['id']} had none)")
    v["chapters"] = fixed
    # play order = the order of the cases in the video (v11 alternates categories, so not stream time - 0oG8RyxtKTc
    # "chapters must be in play order"), then time inside a case; the first chapter sits on the lead case's IN
    order = {c["id"]: i for i, c in enumerate(vc)}

    def owner(t):
        c = next((c for c in vc if parse_tc(c["in"]) - 1.0 <= t <= parse_tc(c["out"]) + 1.0), None)
        return order[c["id"]] if c else len(vc)
    chs, last = [], None
    for ch in sorted((x for x in v.get("chapters") or [] if isinstance(x, dict) and _sec(x.get("tc")) is not None),
                     key=lambda x: (owner(_sec(x["tc"])), _sec(x["tc"]))):
        t = _sec(ch["tc"])
        if last is not None and owner(t) == last[0] and t - last[1] < 10:
            continue
        chs.append(ch)
        last = (owner(t), t)
    ins = {round(parse_tc(c["in"])) for c in vc}
    while len(chs) > 8:                          # V-04: at most 8 - drop the last one that is not a case start
        k = next((i for i in range(len(chs) - 1, -1, -1) if round(_sec(chs[i]["tc"])) not in ins), len(chs) - 1)
        chs.pop(k)
    if chs and owner(_sec(chs[0]["tc"])) == 0 and abs(_sec(chs[0]["tc"]) - first_in) > 1.0:
        chs[0]["tc"] = lead["in"]
        notes.append(f"first chapter moved to the lead case's IN {lead['in']}")
    v["chapters"] = chs
    return notes


def describe_unit(u):
    return " + ".join(f"{c['name']} ({fmt_dur(c.get('_dur', 0))})" for c in u)


# ------------------------------------------------------------------------------------------------ outputs
def ranking_md(plan, cfg, sid):
    """Spec section 5 ranking document, one per livestream."""
    by_id = {c["id"]: c for c in plan.get("cases", [])}
    rows = ["# Ranking — " + str(sid) + " — Trial Tales v11", "",
            "| Rank | Case ID | Category | Types | Clean length | Score (breakdown) | Hook line + timestamp | 5 titles | Thumbnail text | Skip reason |",
            "|---|---|---|---|---|---|---|---|---|---|"]

    def cell(x):
        return str(x or "").replace("|", "/").replace("\n", " ")
    done = set()
    for v in sorted(plan.get("videos", []), key=lambda v: v.get("rank", v.get("n", 0))):
        for j, cid in enumerate(v.get("case_ids") or []):
            c = by_id.get(cid)
            if not c:
                continue
            done.add(cid)
            info = c.get("v11") or {}
            br = info.get("breakdown") or {}
            hk = v.get("hook") or {}
            titles = "<br>".join(f"{t.get('slot')}. {cell(t.get('text'))}" + (" ★" if t.get("slot") == 1 else "")
                                 for t in v.get("titles") or []) if j == 0 else "(same video)"
            rows.append("| " + " | ".join([
                str(v.get("rank", v.get("n"))), f"{cid} {cell(c.get('name'))}", CATEGORY_NAME.get(c.get("category"), cell(c.get("category"))),
                ", ".join(CASE_TYPES.get(t, t) for t in c.get("case_types") or []), fmt_dur(c.get("_dur", 0)),
                f"{info.get('score', '-')}/21 ({tier(info.get('score', 0))}) " + " ".join(f"{k[:5]} {br.get(k, 0)}" for k in list(SIGNALS) + ["category_priority"]),
                (f"{hk.get('in')} \"{cell(hk.get('headline'))}\"" if j == 0 else ""), titles,
                cell((v.get("thumbnail") or {}).get("text")) if j == 0 else "", ""]) + " |")
    for c in sorted(plan.get("cases", []), key=lambda c: _sec(c.get("in"), 0)):
        if c["id"] in done:
            continue
        info = c.get("v11") or {}
        rows.append("| - | " + " | ".join([f"{c['id']} {cell(c.get('name'))}", CATEGORY_NAME.get(c.get("category"), cell(c.get("category"))),
                                             ", ".join(CASE_TYPES.get(t, t) for t in c.get("case_types") or []),
                                             fmt_dur(c.get("_dur") or 0), f"{info.get('score', '-')}/21", "", "", "",
                                             cell(c.get("reject_reason") or info.get("skip_reason") or c.get("status"))]) + " |")
    rows += ["", "Score: 14+ lead video of the day · 10-13 publish · 7-9 merge with a same-category case · under 7 skip.",
             "Title 1 (★) is the default upload title."]
    return "\n".join(rows)


def write_video_files(folder, v, vc, cues, cfg):
    """titles.txt, description.txt, overlays.json next to the video (spec section 10)."""
    folder = Path(folder)
    ts = sorted(v.get("titles") or [], key=lambda t: t.get("slot", 9))
    (folder / "titles.txt").write_text("\n".join(f"{t.get('text')}" for t in ts) + "\n", encoding="utf-8")
    d = v.get("description") or {}
    desc = [d.get("first_line", ""), "", d.get("what_happens", ""), "", d.get("search_question", ""), d.get("answer", ""),
            "", d.get("related_question", ""), "", "Educational content. Not legal advice."]
    (folder / "description.txt").write_text("\n".join(x for x in desc if x is not None).strip() + "\n", encoding="utf-8")
    (folder / "overlays.json").write_text(json.dumps(cues, indent=1, ensure_ascii=False), encoding="utf-8")


GATES = ("Skip list", "Logo", "Hook", "Case start", "Voice", "Overlays", "Dead air", "Outcome", "Audio", "Thumbnail",
         "Titles", "Length")


def qc_gates(v, vc, segs, res, qc, cfg, judge, thumb=None):
    """Spec section 10 automatic gates -> {gate: (ok, note)}. Length is a target, so its gate only warns."""
    g = {}
    st = res.get("v11") or {}
    txt = " ".join(case_text(c, segs) for c in vc)
    strong = CHILD_STRONG.findall(txt)
    weak = CHILD_WEAK.findall(txt)
    g["Skip list"] = (not strong, "clean" if not strong and not weak else
                      (f"child keywords: {sorted(set(m if isinstance(m, str) else m[0] for m in strong))}" if strong
                       else f"weak keywords only ({len(weak)}x: {sorted(set(w.lower() for w in weak))[:4]}) - check"))
    sting = st.get("sting_seconds", 0)
    g["Logo"] = (sting <= 3.05 and not st.get("title_card"), f"sting {sting:.2f} s, no title card")
    hl = st.get("hook_seconds", 0)
    leak = st.get("hook_outcome_words") or []
    g["Hook"] = (10 - 0.4 <= hl <= 15 + 0.5 and not leak, f"{hl:.1f} s" + (f", outcome words {leak}" if leak else ""))
    cs = st.get("case_start_offsets") or []
    g["Case start"] = (all(x is not None and x <= 2.0 for x in cs),
                       "call-out within " + ", ".join("?" if x is None else f"{x:.1f} s" for x in cs))
    clips = st.get("voice_clips") or []
    gaps = st.get("bridge_gaps") or []
    g["Voice"] = (all(x <= 18.05 for x in clips) and all(x >= 300 for x in gaps),
                  f"{len(clips)} clip(s), longest {max(clips) if clips else 0:.1f} s" + (f", bridges {min(gaps) / 60:.1f} min apart" if gaps else ""))
    ov = st.get("overlay_report") or {}
    g["Overlays"] = (not ov.get("face_hits") and not ov.get("overlaps") and ov.get("callout_ok", True),
                     f"{ov.get('callouts', 0)} callouts, {ov.get('context', 0)} context, face hits {ov.get('face_hits', 0)}, "
                     f"1 per 5 min: {'yes' if ov.get('callout_ok', True) else 'NO'}")
    da = st.get("max_silence", 0.0)
    ss = st.get("max_static", 0.0)
    sb = ((conf(cfg).get("visual") or {}).get("slow_zoom") or {}).get("static_breaker", True)
    g["Dead air"] = (da <= 2.05 and (ss <= 20.5 or not sb),
                     f"longest silence {da:.1f} s, longest static shot {ss:.1f} s" + ("" if sb else " (static breaker off)"))
    oh = st.get("outcome_hold") or []
    g["Outcome"] = (bool(oh) and all(x is not None and x >= 2.4 for x in oh),
                    "hold " + ", ".join("no outcome line" if x is None else f"{x:.1f} s" for x in oh))
    lufs = qc.get("loudness_lufs")
    g["Audio"] = (lufs is not None and abs(lufs + 14) <= 1.0 and not st.get("music_under_court"),
                  f"{lufs} LUFS" + (", music under court dialogue" if st.get("music_under_court") else ""))
    th = thumb or {}
    g["Thumbnail"] = (th.get("ok", False), th.get("note", "not made"))
    E, W = [], []
    check_titles(v, vc, segs, judge, cfg, E, W)
    g["Titles"] = (not E, "5 titles OK" if not E else E[0][:140])
    if len(vc) == 1 or cfg.get("mode") == "all":
        tgt = target_minutes(cfg, vc[0].get("category")) * 60
        tot = qc.get("duration") or 0
        ok = tgt * 0.8 <= tot <= tgt * 1.2
        g["Length"] = (True, f"{fmt_dur(tot)} vs target {fmt_dur(tgt)} ({'within' if ok else 'outside'} ±20%, a target - not blocking)")
    else:
        g["Length"] = (True, f"{fmt_dur(qc.get('duration') or 0)} ({cfg.get('mode')} min mode)")
    return g


def qc_report_md(sid, rows):
    """rows = [(n, folder, gates)] -> qc_report.md text."""
    out = [f"# QC report — {sid} — Trial Tales v11", "",
           "A video that fails a gate is marked FAIL: do not upload it before the reason is fixed.", ""]
    for n, folder, gates in rows:
        bad = [k for k, (ok, _n) in gates.items() if not ok]
        out += [f"## Video {n} — {folder} — {'PASS' if not bad else 'FAIL (' + ', '.join(bad) + ')'}", "",
                "| Gate | Result | Note |", "|---|---|---|"]
        out += [f"| {k} | {'PASS' if ok else 'FAIL'} | {str(note).replace('|', '/')} |" for k, (ok, note) in gates.items()]
        out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------- last resort (after every repair round failed)
def _trim_vo(text, lo, hi, max_s, wps):
    """Drop whole sentences from the end until the clip fits; None when that cannot reach (lo - VO_SOFT_SHORT)..hi words
    (a little short is a warning after the last resort; 2026-12-17 report 14: 47 words -> 32 was refused before)."""
    ss = V.sentences(text or "")
    while len(ss) > 1:
        ss = ss[:-1]
        t = " ".join(ss)
        n = V.n_words(t)
        if n < lo - VO_SOFT_SHORT:
            return None
        if n <= hi and V.est_seconds(t, wps) <= max_s - 0.3:
            return t
    return None


PROC_RX = re.compile(r"procedur|no hearing|scheduling|reset|bond paperwork|appearance", re.I)


def setup_line(c, lo=35, hi=45):
    """A plain setup voice for a case the script places (no brain wording left): who, what, why to watch. lo-hi words."""
    name = str(c.get("name") or "").strip()
    first = name.split()[0] if name else "this defendant"
    name = name or "the next defendant"
    charge = str(c.get("charge") or "").strip().rstrip(".")
    parts = [f"Next up is {name}" + (f", here on a {charge.lower()} case." if charge else "."),
             "The file is open, the lawyers are ready, and the courtroom goes quiet.",
             f"What happens in the next few minutes will decide where {first} goes from here.",
             "Listen closely to every answer, because the judge certainly is.",
             "This one turns quickly."]
    out = []
    for p in parts:
        if len(" ".join(out + [p]).split()) > hi:
            break
        out.append(p)
        if len(" ".join(out).split()) >= lo:
            break
    return " ".join(out)


def place_passengers(plan, cfg, notes, lo=35, hi=45):
    """Report 14 (second run, 2026-12-18): a used case in no video, and a case the brain rejected with 8:34 (the only reject
    reasons are procedure or under 2:00). Such a case rides as a passenger in the shortest video that has room (with a
    plain setup voice); with no room it is carried to a later stream; only a case under 2:00 is rejected."""
    from . import timeline as TL
    vids = [v for v in plan.get("videos") or [] if isinstance(v, dict) and isinstance(v.get("case_ids"), list)]
    placed = {i for v in vids for i in v["case_ids"]}
    by = {c.get("id"): c for c in plan.get("cases") or [] if isinstance(c, dict)}

    def length(c):
        try:
            return TL.case_len(c)
        except (KeyError, TypeError, ValueError):
            return 0.0
    rmax = float(cfg.get("runtime_max") or 0) or 1e9
    for c in by.values():
        st = c.get("status")
        stray = st == "used" and c.get("id") not in placed
        bad_rej = st == "rejected" and length(c) >= 120 and not PROC_RX.search(str(c.get("reject_reason") or ""))
        if not (stray or bad_rej):
            continue
        n = length(c)
        if n < 120:
            c["status"], c["reject_reason"] = "rejected", "under 2:00 of hearing (set by the script)"
            notes.append(f"case {c.get('id')} ({c.get('name')}): in no video and under 2:00 -> rejected")
            continue
        lens = {id(v): sum(length(by[i]) for i in v["case_ids"] if i in by) for v in vids}
        hosts = [v for v in vids if len(v["case_ids"]) < 6 and lens[id(v)] + n <= rmax]
        if hosts:
            h = min(hosts, key=lambda v: lens[id(v)])
            if h["case_ids"]:
                h.setdefault("bridges", []).append({"after_case_id": h["case_ids"][-1], "text": setup_line(c, lo, hi)})
            h["case_ids"] = list(h["case_ids"]) + [c["id"]]
            c["status"] = "used"
            c.pop("reject_reason", None)
            placed.add(c["id"])
            notes.append(f"case {c.get('id')} ({c.get('name')}, {fmt_dur(n)}): {'in no video' if stray else 'rejected by the brain'}"
                         f" -> passenger at the end of video {h.get('n')} (setup voice written by the script - check it)")
        else:
            c["status"], c["carry_reason"] = "carried", "no video had room (set by the script)"
            c.pop("reject_reason", None)
            notes.append(f"case {c.get('id')} ({c.get('name')}): no video had room -> carried to a later stream")
    return notes


def fill_followups(plan, notes):
    """A video holding a case whose ruling is pending (ruling_deferred) needs followup_owed (the sheet's FOLLOW-UP OWED)."""
    by = {c.get("id"): c for c in plan.get("cases") or [] if isinstance(c, dict)}
    for v in plan.get("videos") or []:
        if not isinstance(v, dict) or v.get("followup_owed"):
            continue
        pend = [by[i] for i in v.get("case_ids") or [] if i in by and by[i].get("ruling_deferred")]
        if pend or v.get("verdict_pending"):
            c = pend[0] if pend else {}
            v["followup_owed"] = {"case": str(c.get("name") or "the pending case"),
                                  "ruling_expected": str(c.get("ruling_expected") or c.get("next_date") or "a later hearing")}
            notes.append(f"video {v.get('n')}: followup_owed set for {v['followup_owed']['case']} (its ruling is pending)")
    return notes


def last_resort(plan, segs, cfg):
    """2026-12-10 (Findley jury stream): Hive left 9 small errors after 3 rounds and the whole render stopped.
    Mechanical repairs only, no new wording: long voice-overs lose their last sentence(s), call-outs outside 3-7 words
    are dropped, unclassified stream time becomes a NON-CASE gap, and slot 2-5 title faults become warnings (the owner
    picks the title from titles.txt). -> list of notes."""
    notes = []
    if not on(cfg) or not isinstance(plan, dict):
        return notes
    wps = cfg.get("wps", 2.6)
    vv = conf(cfg)
    s_lo, s_hi = (vv.get("setup_voice") or {}).get("words") or [35, 45]
    b_lo, b_hi = (vv.get("bridge_voice") or {}).get("words") or [20, 35]
    o_lo, o_hi = (vv.get("outro") or {}).get("words") or [20, 30]
    o_max = float((vv.get("outro") or {}).get("max_seconds", 15)) + 0.3
    for v in plan.get("videos") or []:
        if not isinstance(v, dict):
            continue
        w = f"video {v.get('n', '?')}"
        slots = [("vo1", v.get("vo1"), s_lo, s_hi, 18.0), ("vo_final", v.get("vo_final"), o_lo, o_hi, o_max)]
        slots += [(f"bridge after {b.get('after_case_id')}", b, s_lo, s_hi, 18.0) for b in v.get("bridges") or [] if isinstance(b, dict)]
        slots += [(f"explainer {x.get('tc')}", x, b_lo, b_hi, 18.0) for x in v.get("explainers") or [] if isinstance(x, dict)]
        for name, obj, lo, hi, mx in slots:
            if not isinstance(obj, dict):
                continue
            t = obj.get("text") or ""
            n = V.n_words(t)
            if n > hi or V.est_seconds(t, wps) > mx - 0.3:
                new = _trim_vo(t, lo, hi, mx, wps)
                if new:
                    obj["text"] = new
                    notes.append(f"{w}: {name} cut to its first sentences ({n} -> {V.n_words(new)} words)")
        ovs = v.get("overlays")
        if isinstance(ovs, list):
            keep = [o for o in ovs if not isinstance(o, dict) or o.get("kind", "fact") != "fact"
                    or 4 <= len(str(o.get("text") or "").split()) <= 8]
            if len(keep) != len(ovs):
                notes.append(f"{w}: {len(ovs) - len(keep)} context overlay(s) outside 4-8 words dropped")
                v["overlays"] = keep
        cos = v.get("callouts")
        if isinstance(cos, list):
            keep = [x for x in cos if not isinstance(x, dict) or 3 <= len(str(x.get("text") or "").split()) <= 7]
            if len(keep) != len(cos):
                notes.append(f"{w}: {len(cos) - len(keep)} call-out(s) outside 3-7 words dropped")
                v["callouts"] = keep
    notes += fill_case_labels(plan, segs)
    notes += fix_title_patterns(plan)
    place_passengers(plan, cfg, notes, s_lo, s_hi)
    fill_followups(plan, notes)
    snap_callouts(plan, segs, cfg, notes)
    plan["_titles_soft"] = True
    notes.append("title faults in slots 2-5 / a short thumbnail line are warnings now (edit them in titles.txt)")
    return notes


# ---------------------------------------------------------------- labels the brain left out (2026-12-17, report 14)
# deepseek flash gave every case without "category" / "case_types" / "signals" and the repair round came back empty:
# the run stopped on 33 V11-1 errors. These come from the case's own words now (the brain's values win when valid).
_CAT_RX = {
    "caught_lying": r"that'?s not what|dash ?cam|body ?cam|the report says|under oath|your test (shows|came)|you lied|"
                    r"not (being )?(honest|truthful)|that'?s a lie|lying to (me|the court)",
    "family_emotional": r"\bmy (son|daughter|baby|husband|wife|mother|mom|dad|father|brother|sister)\b|please give (him|her)|"
                        r"\bcrying\b|\(crying\)|\bsobbing\b|\bi love (him|her|you)\b",
    "attitude_outburst": r"roll(ing)? your eyes|stop talking|something funny|lower your voice|don'?t interrupt|"
                         r"\bdeputies\b|be quiet|watch your (mouth|tone)|disrespect",
    "harsh_sentence": r"sentence you to|years in the (texas )?department|not accepting the plea|\bmaximum\b|"
                      r"(\d+|ten|fifteen|twenty|twenty[- ]five|thirty|forty|fifty|ninety[- ]nine) years",
    "jail_treatment": r"waiting (for|on) a bed|\bsafp\b|treatment (bed|program|facility)|\bcompetency\b|days in custody|"
                      r"\bnexus\b|rehab",
    "probation_dwi": r"motion to (revoke|adjudicate)|violat\w*|failed to report|positive for|interlock|\bdwi\b|"
                     r"(third|fourth|fifth) (dwi|time)",
}


def guess_category(text):
    """-> the v11 category whose words the case uses most (ties: the order of _CAT_RX, the more specific first)."""
    t = (text or "").lower()
    hits = {k: len(re.findall(rx, t)) for k, rx in _CAT_RX.items()}
    best = max(hits, key=lambda k: (hits[k], -list(_CAT_RX).index(k)))
    return best if hits[best] else "harsh_sentence"


def guess_case_types(text, charge=""):
    from . import case_types as CT
    t = (text or "").lower()
    out = []
    h = CT.hearing(text)
    if h == "Probation violation":
        out.append("mtad" if re.search(r"adjudicat", t) else "mtr")
    elif h == "Bond & warrant":
        out.append("bond")
    elif h == "Plea & sentencing":
        out.append("plea_hearing")
    if re.search(r"sentence you to|(sentenc|adjudicat)\w* you to", t) and "sentencing" not in out:
        out.insert(0, "sentencing")
    off = CT.category(text, charge)
    t2 = f"{t} {(charge or '').lower()}"
    if off == "DWI & Traffic":
        out.append("dwi" if re.search(r"\bdwi\b|intoxicat|\bdui\b", t2) else "evading")
        if "evading" not in out and re.search(r"\bevading\b", t2):
            out.append("evading")
    elif off == "Drugs":
        out.append("drugs")
    elif off == "Theft & Fraud":
        out.append("theft_fraud")
    elif off == "Violence & Weapons":
        out.append("family_violence" if re.search(r"family violence|domestic|dating violence", t2) else "violent_felony")
    return [x for i, x in enumerate(out) if x in CASE_TYPES and x not in out[:i]] or ["plea_hearing"]


def guess_signals(text):
    """0-3 each, from the words of the case (a fallback - the brain hears the tone, the script only counts)."""
    t = text or ""
    nums = NUMBER_W.findall(t)
    big = [int(x[0]) for x in nums if x[0].isdigit()]
    sharp = len(INSULT.findall(t)) + len(PROFANITY.findall(t)) + len(re.findall(r"\blook at me\b|listen to me|"
                                                                          r"i'?m not going to|let me be clear", t, re.I))
    return {"judge_intensity": min(3, sharp // 2 + (1 if re.search(r"last chance|warn", t, re.I) else 0)),
            "defendant_behaviour": min(3, len(re.findall(r"\(crying\)|\bcrying\b|\bsorry\b|that'?s not fair|"
                                                         r"i didn'?t do", t, re.I)) // 2),
            "big_number": 3 if any(n >= 10 for n in big) or re.search(r"\b(third|fourth|fifth)\b", t, re.I)
            else 2 if re.search(r"\byears?\b", t, re.I) and nums else 1 if nums else 0,
            "twist": min(3, len(re.findall(r"not accepting the plea|reject\w* the plea|instead|more than the state", t, re.I))),
            "clear_outcome": 2 if OUTCOME.search(t) else 0,
            "hook_strength": 1}


def fill_case_labels(plan, segs):
    """Every used case with a missing / wrong category, case_types or signals gets them from its own words. -> notes"""
    notes = []
    for c in plan.get("cases") or []:
        if not isinstance(c, dict) or c.get("status") != "used":
            continue
        txt = case_text(c, segs) if segs is not None else ""
        did = []
        if c.get("category") not in CATEGORIES:
            c["category"] = guess_category(txt)
            did.append(f"category {c['category']}")
        ct = c.get("case_types")
        if not isinstance(ct, list) or not ct or any(x not in CASE_TYPES for x in ct):
            good = [x for x in ct if x in CASE_TYPES] if isinstance(ct, list) else []
            c["case_types"] = good or guess_case_types(txt, c.get("charge", ""))
            did.append("case types " + "/".join(c["case_types"]))
        sg = c.get("signals")
        if not isinstance(sg, dict) or any(not isinstance(sg.get(k), (int, float)) or isinstance(sg.get(k), bool)
                                           or not 0 <= sg.get(k) <= 3 for k in SIGNALS):
            g = guess_signals(txt)
            old = sg if isinstance(sg, dict) else {}
            c["signals"] = {k: (old[k] if isinstance(old.get(k), (int, float)) and not isinstance(old.get(k), bool)
                                and 0 <= old[k] <= 3 else g[k]) for k in SIGNALS}
            did.append("signals")
        if did:
            notes.append(f"case {c.get('id')}: {', '.join(did)} taken from the case's own words (the brain left them out)")
    return notes


def fix_title_patterns(plan):
    """Pattern labels are only tags (the title text is what the viewer sees): a missing / unknown / repeated label is set by
    the slot rules (2 even_stunned or bigger_problem, 3 thought_twist, 5 one_moment, 1 the category's best, 4 a free one).
    Report 14: the brain wrote 'caught_lying' (a category) and 'number_led'. -> notes"""
    notes = []
    by_id = {c.get("id"): c for c in plan.get("cases") or [] if isinstance(c, dict)}
    for v in plan.get("videos") or []:
        if not isinstance(v, dict):
            continue
        ts = [t for t in v.get("titles") or [] if isinstance(t, dict)]
        try:
            slots = {int(t.get("slot") or 0): t for t in ts}
        except (TypeError, ValueError):
            continue
        if sorted(slots) != [1, 2, 3, 4, 5]:
            continue
        pats = [slots[k].get("pattern") for k in range(1, 6)]
        if all(p in TITLE_PATTERNS for p in pats) and len(set(pats)) == 5:
            continue
        first = by_id.get((v.get("case_ids") or [None])[0]) or {}
        want = {2: slots[2].get("pattern") if slots[2].get("pattern") in ("even_stunned", "bigger_problem") else "even_stunned",
                3: "thought_twist", 5: "one_moment"}
        best1 = [p for p in sorted(SLOT1_BEST.get(first.get("category"), set())) if p not in want.values()]
        p1 = slots[1].get("pattern")
        want[1] = p1 if p1 in TITLE_PATTERNS and p1 not in want.values() else (best1[0] if best1 else None)
        free = [p for p in TITLE_PATTERNS if p not in want.values()]
        if want[1] is None:
            want[1] = free.pop(0)
        p4 = slots[4].get("pattern")
        want[4] = p4 if p4 in free else ("sentenced" if "sentenced" in free else free[0])
        changed = [k for k in range(1, 6) if slots[k].get("pattern") != want[k]]
        for k in range(1, 6):
            slots[k]["pattern"] = want[k]
        notes.append(f"video {v.get('n')}: title pattern tags set by slot ({', '.join(f'{k}:{want[k]}' for k in changed)})")
    return notes


def snap_callouts(plan, segs, cfg, notes):
    """A used case whose IN has no call-out within 30 s: moved to the nearest call-out line within 3 min, when that line
    is not inside another case (0oG8RyxtKTc: Israel Gonzalez planned at a round 0:25:00)."""
    from . import judges as J
    if not segs:
        return notes
    rx = J.start_re(cfg)
    cases = [c for c in plan.get("cases") or [] if isinstance(c, dict)]
    for c in cases:
        if c.get("status") != "used" or c.get("resume"):
            continue
        try:
            a, b = parse_tc(c["in"]), parse_tc(c["out"])
        except (KeyError, TypeError, ValueError):
            continue
        if any(a - 3 <= x["start"] <= a + 30 and rx.search(x["text"]) for x in segs):
            continue
        others = [(parse_tc(o["in"]), parse_tc(o["out"])) for o in cases if o is not c and o.get("status") == "used"]
        cand = [x["start"] for x in segs if a - 180 <= x["start"] <= min(a + 180, b - 120) and rx.search(x["text"])
                and not any(oa <= x["start"] < ob for oa, ob in others)]
        if cand:
            t = min(cand, key=lambda t: abs(t - a))
            c["in"] = tc_down(max(0.0, t - 0.5))
            notes.append(f"case {c.get('id')}: IN moved to the judge's call-out at {c['in']}")
    clamp_phases(plan, notes)
    return notes


def clamp_phases(plan, notes):
    """Phase times left outside their case after its IN / OUT moved (call-out snap, cleaning) -> onto the case edge."""
    for c in plan.get("cases") or []:
        if not isinstance(c, dict) or c.get("status") not in ("used", "carried"):
            continue
        try:
            a, b = parse_tc(c["in"]), parse_tc(c["out"])
        except (KeyError, TypeError, ValueError):
            continue
        n = 0
        for ph in c.get("phases") or []:
            t = _sec(ph.get("tc")) if isinstance(ph, dict) else None
            if t is not None and not (a <= t <= b):
                ph["tc"] = c["in"] if t < a else tc_down(b)
                n += 1
        if n:
            notes.append(f"case {c.get('id')}: {n} phase time(s) moved inside the case")
    return notes


def post_clean(plan, stream_len, segs, cfg):
    """After the v11 cleaning (cases end at the outcome + 2.5 s, dead air cut): stream time the cleaning freed becomes a
    NON-CASE gap, a ruling_tc left outside its shortened case moves onto the last outcome line, and a video far under the
    mode's runtime floor is set aside instead of making a 4-minute "60 min" video. -> notes"""
    notes = []
    for c in plan.get("cases") or []:
        if not isinstance(c, dict) or c.get("status") not in ("used", "carried") or c.get("ruling_deferred"):
            continue
        try:
            a, b = parse_tc(c["in"]), parse_tc(c["out"])
            r = parse_tc(c["ruling_tc"]) if c.get("ruling_tc") else None
        except (KeyError, TypeError, ValueError):
            continue
        if r is None or not (a <= r <= b + 1):
            hits = [x["start"] for x in segs or [] if a <= x["start"] <= b and OUTCOME.search(x["text"])]
            c["ruling_tc"] = tc_down(hits[-1] if hits else max(a, b - 5))
            notes.append(f"case {c.get('id')}: ruling_tc moved inside the cleaned case to {c['ruling_tc']}")
    clamp_phases(plan, notes)
    floor = float(cfg.get("runtime_min") or 0)
    vids = [v for v in plan.get("videos") or [] if isinstance(v, dict)]
    if floor >= 1200 and len(vids) > 1:
        # 0oG8RyxtKTc: the brain made a "60 min" video of one 3:57 case. Such a video joins the shortest other video
        # (its setup voice becomes the bridge into it), else its cases are carried to a later stream.
        from . import timeline as TL
        by = {c.get("id"): c for c in plan.get("cases") or [] if isinstance(c, dict)}
        rmax = float(cfg.get("runtime_max") or floor * 1.4)
        lens = {id(v): sum(TL.case_len(by[i]) for i in v.get("case_ids") or [] if i in by) for v in vids}
        for v in sorted(vids, key=lambda v: lens[id(v)]):
            tot = lens[id(v)]
            if tot >= 0.4 * floor or v not in plan["videos"]:
                continue
            ids = [i for i in v.get("case_ids") or [] if i in by]
            hosts = [h for h in plan["videos"] if h is not v and len(h.get("case_ids") or []) + len(ids) <= 6
                     and lens[id(h)] + tot <= rmax]
            if hosts:
                h = min(hosts, key=lambda h: lens[id(h)])
                setup = (v.get("vo1") or {}).get("text") if isinstance(v.get("vo1"), dict) else v.get("vo1")
                h.setdefault("bridges", []).append({"after_case_id": h["case_ids"][-1], "text": setup or ""})
                h["bridges"] += [b for b in v.get("bridges") or [] if isinstance(b, dict)]
                for k in ("chapters", "explainers", "callouts", "overlays", "moments"):
                    if isinstance(v.get(k), list):
                        h.setdefault(k, []).extend(v[k])
                h["case_ids"] = list(h["case_ids"]) + ids
                lens[id(h)] += tot
                notes.append(f"video {v.get('n')} ({fmt_dur(tot)}) joined video {h.get('n')} - too short for its own "
                             f"video in this mode")
            else:
                for i in ids:
                    by[i]["status"] = "carried"
                    by[i]["carry_reason"] = f"too short for its own video in this mode ({fmt_dur(tot)})"
                notes.append(f"video {v.get('n')} ({fmt_dur(tot)}) set aside - its case(s) carried to a later stream")
            plan["videos"].remove(v)
        for i, v in enumerate(plan["videos"], 1):
            v["n"] = i
    classify_holes(plan, stream_len, notes)
    return notes


def classify_holes(plan, stream_len, notes):
    """Stream time over 3:00 the brain left unclassified -> NON-CASE gap (nothing of it is used)."""
    from . import timeline as TL
    spans = []
    for x in list(plan.get("cases") or []) + list(plan.get("gaps") or []):
        try:
            if isinstance(x, dict) and x.get("_parts"):           # a joined case covers its parts, not the time between
                spans += [(pa, pb) for pa, pb in TL.case_parts(x)]
                continue
            spans.append((parse_tc(x.get("in")), parse_tc(x.get("out"))))
        except (AttributeError, TypeError, ValueError, KeyError):
            continue
    spans.sort()
    t, holes = 0.0, []
    for a, b in spans + [(stream_len, stream_len)]:
        if a - t > 180:
            holes.append((t, a))
        t = max(t, b)
    for a, b in holes:
        plan.setdefault("gaps", []).append({"in": fmt_tc(a), "out": fmt_tc(b), "kind": "NON-CASE",
                                            "label": "unclassified (filled by the script)"})
        notes.append(f"{fmt_tc(a)}-{fmt_tc(b)} ({fmt_dur(b - a)}) unclassified -> NON-CASE gap")
    return notes
