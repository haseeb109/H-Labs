"""Case types learned from real court livestreams (2026-12-14): 104 Judge Stephanie Boyd livestreams (187th District
Court, Bexar County; ~300 h of auto-captions) were cut at every "State (of Texas) versus <name>" call -> 608 cases of
2+ min. 250 of them were read by hand and labelled; these rules were tuned against those labels.

Two separate labels per case, because in this kind of court most hearings are NOT about a new crime:
  category  the underlying OFFENCE (the 5 library categories) - a probation revocation of a DWI is still "DWI & Traffic"
  hearing   what HAPPENS in the hearing (plea, probation violation, drug court, competency, bond, jury trial, setting)
Seen in the 608 cases:
  hearings  plea & sentencing ~50% | probation violation ~22% | status / setting ~18% | bond & warrant ~7% | jury ~2%
  offences  violence & weapons ~25% | drugs ~20% | DWI & traffic ~12% | theft & fraud ~11% | not said ~32%
Against the 250 hand labels: hearing 88% right, offence 87% right (first keyword pass was 53% / 62%: plea boilerplate
"competent and legally sane", "possess a firearm", "referral to drug court" made every plea look like something else).
The rules are a FALLBACK for the brain (a wrong / missing label) and a check; the brain still reads the case.
"""
import re

# Words every plea / admonishment says whatever the case is: "you can't possess a firearm", "right to appeal",
# "deadly weapon finding", "waive your right to a jury" - left in, half the docket looked like a weapons case.
BOILER = [r"right to (?:an? )?appeal\w*", r"(?:waive|waiving|waived) (?:your|his|her|the) right to (?:a )?jury",
          r"deadly weapon finding", r"(?:can ?not|can't|cannot|not allowed to|never|no) (?:own|possess\w*|have|carry) (?:of )?(?:a )?"
          r"(?:firearm|gun|weapon)s?", r"firearms? (?:and|or) ammunition", r"child support", r"plea (?:bargain|agreement|papers?)",
          r"(?:currently )?competent and (?:was )?legally sane", r"referral to (?:felony )?drug court",
          r"right to (?:a )?jury trial", r"jury trial, a right"]

# category -> (charge words: strong, body words: weak). The charge words are the court's own phrases in these streams.
OFFENCE = {
    "DWI & Traffic": (
        r"driving while intoxicated|\bdwi\b|\bdui\b|intoxication (?:assault|manslaughter)|evading|reckless driving|"
        r"collision involving|failure to stop and render|driving while license|intoxicat\w* with a child",
        r"\bdrunk\b|blood alcohol|breathalyzer|interlock|\bscram\b|crash|wreck|\bdrove\b|vehicle"),
    "Drugs": (
        r"control(?:led)? substance|possession (?:of )?(?:marijuana|meth|cocaine|heroin|fentanyl|the drugs)|penalty group|"
        r"possession (?:of )?(?:\d|less than|over|as a)|manufactur\w* (?:and |or )?deliver|"
        r"drug[- ]free zone|paraphernalia",
        r"\bmeth\b|methamphetamine|cocaine|fentanyl|heroin|marijuana|\bweed\b|overdose|drug court|positive (?:ua|test|for)|"
        r"relapse|\bua\b|rehab|sober"),
    "Violence & Weapons": (
        r"\bmurder|manslaughter|aggravated (?:assault|robbery|kidnapping)|\brobbery|\bassault|family violence|"
        r"deadly conduct|unlawful (?:possession|carrying) of a (?:firearm|weapon)|felon\w* (?:in|and) possession|"
        r"possession of a (?:firearm|weapon)|terroristic|sexual|"
        r"indecency|injury to a (?:child|disabled|elderly)|abandon\w* (?:or endanger\w* )?a child|endangering a child|stalking|"
        r"kidnap|continuous violence|protective order|harassment of a public servant|carjack|failure to comply with registration|"
        r"strangul|impeding (?:the )?breath|retaliation|obstruction",
        r"\bshot\b|\bshoot\w*|stabb\w*|\bhit (?:her|him)\b|beat (?:her|him)|choke\w*|\bvictim\b|protective order|no[- ]contact"),
    "Theft & Fraud": (
        r"\btheft|burglar\w*|berley|shoplift|forgery|fraud\w*|identifying information|misapplication of fiduciary|"
        r"catalytic|criminal mischief|criminal trespass|"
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
# What the judge says in the FIRST minutes of a hearing decides its type (later talk drifts: a plea mentions drug court,
# a revocation ends with a new sentence). Checked on the opening, in this order; the first that hits wins.
OPENING = 1800          # characters of the case's opening that decide the hearing type
_HEAR_RX = [
    ("Jury trial", r"ladies and gentlemen of the jury|members of the jury|voir dire|presiding juror|closing argument|"
                   r"opening statement|swear in the jury|direct examination|cross[- ]examination of|"
                   r"you are still under oath|bring the jury in|jury selection", 1),
    ("Competency & mental health", r"competency (?:evaluation|exam|hearing|restoration)|restored to competency|"
                                   r"incompetent to stand|mental health court|\bmhmr\b|psychiatric evaluation", 1),
    ("Probation violation", r"motion to (?:revoke|enter adjudication|adjudicate)|violat\w* (?:of )?condition|"
                            r"plead(?:ing)? true|true or not true|revoke (?:your|his|her) (?:probation|community supervision)|"
                            r"pled true|plea of true|\bmtr\b", 1),
    ("Plea & sentencing", r"application for (?:deferred|community supervision)|proceeding on the (?:indictment|lesser)|"
                          r"waive the reading of the indictment|wave the reading|weigh the reading|you(?:'re| are) charged with|"
                          r"how do you plead|plea bargain|punishment (?:is|was) to be assessed|pre-?sentence|\bpsi\b|"
                          r"sentence you to|waiver of indictment", 1),
    ("Bond & warrant", r"bond (?:conditions|hearing|forfeiture|be set|at \$)|set (?:a |your |his |her )?bond|motion to set bond|"
                       r"amend conditions of bond|surrender|judge'?s warrant|remand\w* (?:your client |him |her )?without bond|"
                       r"\bgps\b|ankle monitor|capias|failure to appear", 1),
    ("Drug court", r"drug court (?:participant|progress|status|team|graduat)|specialty court|in drug court", 1),
    ("Status / setting", r"reset|continuance|plea deadline|jury trial date|discovery", 1),
]
_HEAR_MIN = {}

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
    """-> one of the library categories: the offence named in charge / the hearing text, else FALLBACK_CATEGORY.
    Only the court's charge words decide (the opening of the case counts most); words like "UA" or "treatment" alone
    were wrong in most of the checked cases (probation hearings of every offence talk about them)."""
    t = _clean(str(text or "")[:6000])
    head = t[:OPENING * 2]
    ch = " ; ".join([str(charge or "").lower()] + charges_in(str(text or "")[:6000]))
    score = {k: 6 * len(re.findall(s, ch)) + 3 * len(re.findall(s, head)) + len(re.findall(s, t))
             + 0.25 * min(4, len(re.findall(w, t))) for k, (s, w) in OFFENCE.items()}
    best = max(score, key=score.get)
    return best if score[best] >= 3 else FALLBACK_CATEGORY


def hearing(text):
    """-> one of HEARINGS (first match in this order: jury, competency, drug court, violation, plea, bond, setting)."""
    t = _clean(str(text or "")[:OPENING])
    for k, rx, n in _HEAR_RX:
        if len(re.findall(rx, t)) >= n:
            return k
    return "Status / setting"


def pick_hearing(value, text=""):
    """The brain's hearing label when it is one of ours (case / spelling forgiven), else the rules on the text."""
    v = str(value or "").strip().lower()
    for k in HEARINGS:
        if len(v) >= 3 and (v == k.lower() or v.split()[0] in k.lower().split()[0]):
            return k
    return hearing(text)
