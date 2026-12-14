"""Case types learned from real court livestreams (2026-12-14): 59 Judge Stephanie Boyd livestreams (187th District
Court, ~170 h of auto-captions, ~390 cases of 2+ min) were cut at every "State (of Texas) versus <name>" call and read.

Two separate labels per case, because in this kind of court most hearings are NOT about a new crime:
  category  the underlying OFFENCE (the 5 library categories) - a probation revocation of a DWI is still "DWI & Traffic"
  hearing   what HAPPENS in the hearing (plea, probation violation, drug court, competency, bond, jury trial, setting)
What was seen in the 59 streams (keyword pass, before any brain):
  hearings  plea & sentencing ~32% | probation violation ~22% | status / setting ~15% | drug court ~14% |
            competency & mental health ~12% | bond & warrant ~5% | jury trial (whole streams) ~1%
  offences  violence & weapons ~30% | drugs ~17% | DWI & traffic ~16% | theft & fraud ~14% | not said ~22%
The rules are a FALLBACK for the brain (a wrong / missing label) and a check; the brain still reads the case.
"""
import re

# Words every plea / admonishment says whatever the case is: "you can't possess a firearm", "right to appeal",
# "deadly weapon finding", "waive your right to a jury" - left in, half the docket looked like a weapons case.
BOILER = [r"right to (?:an? )?appeal\w*", r"(?:waive|waiving|waived) (?:your|his|her|the) right to (?:a )?jury",
          r"deadly weapon finding", r"(?:can ?not|can't|cannot|not allowed to|never) (?:own|possess|have|carry) (?:a )?"
          r"(?:firearm|gun|weapon)s?", r"firearms? (?:and|or) ammunition", r"child support", r"plea (?:bargain|agreement|papers?)"]

# category -> (charge words: strong, body words: weak). The charge words are the court's own phrases in these streams.
OFFENCE = {
    "DWI & Traffic": (
        r"driving while intoxicated|\bdwi\b|\bdui\b|intoxication (?:assault|manslaughter)|evading arrest|reckless driving|"
        r"collision involving|failure to stop and render|driving while license",
        r"\bdrunk\b|blood alcohol|breathalyzer|interlock|\bscram\b|crash|wreck|\bdrove\b|vehicle"),
    "Drugs": (
        r"controlled substance|possession of (?:marijuana|meth|cocaine|heroin|fentanyl)|manufactur\w* (?:or )?deliver|"
        r"drug[- ]free zone|paraphernalia",
        r"\bmeth\b|methamphetamine|cocaine|fentanyl|heroin|marijuana|\bweed\b|overdose|drug court|positive (?:ua|test|for)|"
        r"relapse|\bua\b|rehab|sober"),
    "Violence & Weapons": (
        r"\bmurder|manslaughter|aggravated (?:assault|robbery|kidnapping)|\brobbery|\bassault|family violence|"
        r"deadly conduct|unlawful (?:possession|carrying) of a (?:firearm|weapon)|felon in possession|terroristic|sexual|"
        r"indecency|injury to a (?:child|disabled|elderly)|abandoning or endangering|stalking|kidnap|continuous violence|"
        r"strangul|impeding (?:the )?breath|retaliation|obstruction",
        r"\bshot\b|\bshoot\w*|stabb\w*|\bhit (?:her|him)\b|beat (?:her|him)|choke\w*|\bvictim\b|protective order|no[- ]contact"),
    "Theft & Fraud": (
        r"\btheft|burglar\w*|shoplift|forgery|\bfraud|identity theft|criminal mischief|criminal trespass|"
        r"unauthorized use of a (?:motor )?vehicle|organized retail|credit card abuse|money laundering",
        r"\bstole\w*|stolen|restitution|walmart|\bstore\b|pawn"),
}
FALLBACK_CATEGORY = "Probation & Bond"        # the library's category when the offence is never said

HEARINGS = {
    "Plea & sentencing": "plea papers, deferred adjudication, PSI report, the judge gives the sentence",
    "Probation violation": "motion to revoke / adjudicate, violated conditions, plea of true, revoked or continued",
    "Drug court": "drug court / specialty court / SAFP progress, sanctions, relapse, graduation",
    "Competency & mental health": "competency exam, restored to competency, mental health court",
    "Bond & warrant": "bond conditions, GPS / ankle monitor, bond surrender, warrant, failure to appear",
    "Jury trial": "jury selection, testimony, closing, verdict",
    "Status / setting": "discovery, continuance, plea deadline, case reset - little happens",
}
_HEAR_RX = {
    "Jury trial": r"ladies and gentlemen of the jury|members of the jury|voir dire|presiding juror|closing argument|"
                  r"opening statement",
    "Competency & mental health": r"competen(?:cy|t to stand)|mental health court|\bmhmr\b|psychiatric|incompetent",
    "Drug court": r"drug court|specialty court|\bsaf ?p\b|substance abuse felony punishment",
    "Probation violation": r"motion to (?:revoke|adjudicate)|violation of condition|violated (?:the )?(?:conditions|terms)|"
                           r"(?:plea|pleading) (?:of )?true|revoke\w* (?:your|his|her) (?:probation|community supervision)",
    "Plea & sentencing": r"how do you plead|plead(?:ing)? guilty|sentence you to|sentenced to|application for deferred|"
                         r"pre-?sentence investigation|\bpsi\b|true bill of indictment",
    "Bond & warrant": r"bond (?:conditions|violation|hearing|was revoked|revocation)|surrender(?:ed)? (?:on|the) bond|capias|"
                      r"warrant (?:for|was issued)|failure to appear|gps|ankle monitor",
}
_HEAR_MIN = {"Jury trial": 3}

_CHARGE = re.compile(r"(?:charged with|offense of|indicted (?:for|with)|indictment (?:for|alleging)|charge of|"
                     r"on probation for|placed on (?:deferred )?(?:adjudication|probation|community supervision) for|"
                     r"convicted of|pleading (?:guilty|true) to)\s+(?:the offense of\s+|an?\s+)?([a-z ,'-]{4,60})", re.I)


def _clean(text):
    t = " " + str(text or "").lower() + " "
    for b in BOILER:
        t = re.sub(b, " ", t)
    return t


def charges_in(text):
    """The offences the court reads out: 'possession of a controlled substance', 'evading arrest detention with ...'."""
    return [m.group(1).strip().lower() for m in _CHARGE.finditer(str(text or ""))]


def category(text, charge=""):
    """-> one of the library categories: the offence named in charge / the hearing text, else FALLBACK_CATEGORY."""
    t = _clean(text)
    ch = " ; ".join([str(charge or "").lower()] + charges_in(text))
    score = {k: 6 * len(re.findall(s, ch)) + 2 * len(re.findall(s, t)) + 0.5 * min(6, len(re.findall(w, t)))
             for k, (s, w) in OFFENCE.items()}
    best = max(score, key=score.get)
    return best if score[best] >= 2 else FALLBACK_CATEGORY


def hearing(text):
    """-> one of HEARINGS (first match in this order: jury, competency, drug court, violation, plea, bond, setting)."""
    t = _clean(text)
    for k, rx in _HEAR_RX.items():
        if len(re.findall(rx, t)) >= _HEAR_MIN.get(k, 1):
            return k
    return "Status / setting"


def pick_hearing(value, text=""):
    """The brain's hearing label when it is one of ours (case / spelling forgiven), else the rules on the text."""
    v = str(value or "").strip().lower()
    for k in HEARINGS:
        if len(v) >= 3 and (v == k.lower() or v.split()[0] in k.lower().split()[0]):
            return k
    return hearing(text)
