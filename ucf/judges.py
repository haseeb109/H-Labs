"""Judges and the way each one CALLS a case (LOCKED - change only on the owner's word).

A case's IN is the line where the judge calls it. Judge Boyd says "calling CR2469"; the other courts say it their own way
(owner, 2026-12-08). The judge is chosen in H Labs Studio next to the style (or found in the stream title: "auto"); the
choice drives the scan markers, the brain's CASE START rule and the validator's IN / C-04 checks.

Each judge:
  name     the full name for prompts and titles
  match    words that identify the judge in a YouTube stream title (lower case, all must be in the title)
  example  the owner's own example of a call-out (shown to the brain, word for word)
  start    regexes - one of them within 30 s of IN = the case starts at its call-out (validator rule C-04 IN)
  new_case regexes - a line in the MIDDLE of a case that matches = a different case is called there (C-04)
"""
import re

JUDGES = {
    "boyd": {
        "name": "Judge Stephanie Boyd",
        "match": ["boyd"],
        "state": "Texas",
        "place": "187th District Court · Bexar County",
        "tags": [],                          # her tags / 187th District Court credit are the style defaults
        "example": 'calling CR2469 / "the court is calling 2024 CR 1234, State of Texas versus ..."',
        "start": [r"\bcalling\b", r"\bCR\s?\d{3,}", r"\bcause (no|number)"],
        "new_case": None,                    # None = the original Texas rule (validate.is_callout), locked since day 1
    },
    "west": {
        "name": "Judge Raquel West",
        "match": ["west"],
        "tags": ["judge raquel west", "judge west", "judge west courtroom"],
        "example": '"cause numbers 25 DCCR 1448 and 1449"',
        # captions write "cause" as "clause" / "cost" now and then; DCCR as "DC CR", "D.C.C.R."
        "start": [r"\b(cause|clause|cost)\s+(no\b|nos\b|numbers?\b)", r"\bD\.?\s?C\.?\s?C\.?\s?R\b", r"\bDC\s?CR\b",
                  r"\bcalling\b"],
        "new_case": [r"\b(cause|clause|cost)\s+(nos?\b|numbers?\b)\s*\d{2}\s?-?\s?D\.?\s?C\.?\s?C\.?\s?R",
                     r"\b(cause|clause) numbers?\b.{0,30}\band\b\s*\d{3,}"],
    },
    "odonnell": {
        "name": "Judge John P. O'Donnell",
        "match": ["donnell"],
        "tags": ["judge john p. o'donnell", "judge o'donnell", "judge john o'donnell"],
        "example": '"All right, we\'re here on Stephanie Dole\'s 26 316 245 violation"',
        "start": [r"\b(we'?re|we are|were) here (on|for|in)\b", r"\b\d{2}[\s-]\d{3}[\s-]?\d{3}\b", r"\bcalling\b",
                  r"\bcase (no\b|number)"],
        "new_case": [r"\b(we'?re|we are|were) here (on|for|in) (the )?(case of )?[A-Z][a-z]+"],
    },
    "culotta": {
        "name": "Judge Vincent A. Culotta",
        "match": ["culotta"],
        "state": "Ohio",
        "tags": ["judge vincent a. culotta", "judge culotta", "judge vincent culotta"],
        "example": '"State of Ohio versus Michael P. McCarthy. This is case 25CR 1246."',
        "start": [r"\bstate of ohio,?\s*(versus|vs\.?|v\.?)\b", r"\bthis is case\b", r"\b\d{2}\s?CR\s?-?\s?\d{3,}",
                  r"\bcase (no\b|number)", r"\bcalling\b"],
        "new_case": [r"\bstate of ohio,?\s*(versus|vs\.?|v\.?)\s+\w+", r"\bthis is case\s+(number\s+)?\d"],
    },
}

AUTO = "auto"
# auto with no judge in the title: any known way of calling a case counts (the validator is lenient there - see calls_cases)
_GENERIC = [r"\bcalling\b", r"\bCR\s?\d{3,}", r"\bcause (no|number)", r"\bcase (no\b|number)", r"\bdocket (no\b|number)",
            r"\b(versus|vs)\b", r"\bin the matter of\b", r"\bon the record\b", r"\b(next|first|last) (case|matter|one)\b",
            r"\bcall (the )?(case|matter)\b", r"\bthis is case\b", r"\b(we'?re|we are) here (on|for|in)\b", r"\bDC\s?CR\b"]


def choices():
    """[(id, label)] for the Studio drop-down and the launcher."""
    return [(AUTO, "Auto (from the stream title)")] + [(k, v["name"]) for k, v in JUDGES.items()]


def from_title(title):
    """Judge id found in a stream title, or None."""
    t = (title or "").lower()
    for k, v in JUDGES.items():
        if all(w in t for w in v["match"]):
            return k
    return None


def resolve(choice, title=""):
    """-> (judge id or None, how). An explicit choice wins; auto / empty -> the stream title."""
    c = (choice or "").strip().lower()
    if c in JUDGES:
        return c, "chosen"
    k = from_title(title)
    return (k, "stream title") if k else (None, "unknown")


def profile(cfg):
    return JUDGES.get((cfg or {}).get("_judge") or "")


def _rx(pats):
    return re.compile("|".join(f"(?:{p})" for p in pats), re.I)


def start_re(cfg):
    """Regex for 'the case is called here' (IN check, scan markers)."""
    p = profile(cfg)
    return _rx(p["start"] if p else _GENERIC)


def new_case_re(cfg):
    """Regex for 'a different case is called here' in the middle of a case, or None = the original Texas rule."""
    p = profile(cfg)
    return _rx(p["new_case"]) if p and p.get("new_case") else None


def scan_markers(cfg):
    """Extra Pass-1 scan markers for the chosen judge ([] for Boyd: the built-in markers are hers)."""
    p = profile(cfg)
    if not p or p is JUDGES["boyd"]:
        return []
    return list(p["new_case"] or []) + list(p["start"][:2])


def prompt_rule(cfg):
    """The LOCKED call-out rule for the brain, for this stream's judge."""
    p = profile(cfg)
    if p:
        return (f"\n· THIS COURT'S CALL-OUT (LOCKED, beats the CASE START examples above): this stream is {p['name']}'s "
                f"court. {p['name'].split()[-1]} calls a case like this: {p['example']}. That line - the judge naming the "
                "defendant / case number to start the hearing - is the case's IN. Put its second in cause_no.\n")
    known = "; ".join(f"{v['name']}: {v['example']}" for v in JUDGES.values())
    return ("\n· THIS COURT'S CALL-OUT: the judge of this stream is not one of the known courts. A case's IN is the line where "
            f"the judge calls / announces it, in whatever words this court uses. Known courts for reference - {known}.\n")


# tags / credit lines that only belong to Judge Boyd's court (style defaults were written for her streams)
_BOYD_ONLY = re.compile(r"boyd|187th|bexar", re.I)
GENERIC_CREDIT = ("Source footage: public court proceedings livestreamed on YouTube ({source_url}). Re-edited with original "
                  "narration and on-screen context for commentary and education.")


def retarget_meta(cfg, judge_name=""):
    """Any judge but Boyd: drop her tags + the '187th District Court, Bexar County' credit from the style defaults (every video
    of Judges West / O'Donnell / Culotta was tagged and credited as Boyd's court), add this judge's tags. -> removed count."""
    if (cfg or {}).get("_judge") == "boyd":
        return 0
    p = profile(cfg)
    tags = list(cfg.get("base_tags") or [])
    keep = [t for t in tags if not _BOYD_ONLY.search(t)]
    name = (p or {}).get("name") or judge_name or ""
    own = list((p or {}).get("tags") or []) or ([name.lower()] if name and not _BOYD_ONLY.search(name) else [])
    cfg["base_tags"] = own + [t for t in keep if t.lower() not in own]
    if _BOYD_ONLY.search(cfg.get("source_credit") or ""):
        cfg["source_credit"] = GENERIC_CREDIT
    return len(tags) - len(keep)


def state(cfg):
    """The US state of this court when it is certain (Boyd: Texas, Culotta: 'State of Ohio'), else '' - Texas-only cards
    (Penal Code ranges, 'in Texas' questions) are left out when it is not Texas."""
    p = profile(cfg)
    if p:
        return p.get("state") or ""
    return "" if (cfg or {}).get("_judge_known") is False else "Texas"


def place_line(cfg):
    """On-screen court line ('name · <this>' ticker, the case sub line): Boyd's fixed court, else the judge's name (+ state)."""
    p = profile(cfg)
    if p and p.get("place"):
        return p["place"]
    name = (p or {}).get("name") or (cfg or {}).get("judge_name") or "Court"
    st = state(cfg)
    return f"{name} · {st}" if st else name
