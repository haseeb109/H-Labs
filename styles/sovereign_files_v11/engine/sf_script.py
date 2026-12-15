"""Sovereign Files v11 - script parser and pre-render checks.

A script is plain text. Narration blocks start a line with V1, V2 ... (the text may run on over the next lines until the
next tag or block). Everything else is one of these tags, exact spelling, timestamps hh:mm:ss:

  [COLD OPEN a to b]  [CLIP a to b]  [LABEL: Month Year, Place]  [CHARGE: charge, statute]  [SPEAKER: NAME]
  [KEY]  [SENTENCE: text]  [BROLL: source]  [BLUR a to b: what]  [END]

parse(text) -> (items, errors). check(job, items, ...) -> list of problems (empty = ready to render).
"""
import difflib
import json
import re
from pathlib import Path

TS = r"(\d{1,2}:\d{2}:\d{2}(?:\.\d+)?)"
RANGE = TS + r"\s+to\s+" + TS
TAGS = [
    ("cold_open", re.compile(r"^\[COLD OPEN\s+" + RANGE + r"\]$")),
    ("clip", re.compile(r"^\[CLIP\s+" + RANGE + r"\]$")),
    ("label", re.compile(r"^\[LABEL:\s*(.+?)\]$")),
    ("charge", re.compile(r"^\[CHARGE:\s*(.+?)\]$")),
    ("speaker", re.compile(r"^\[SPEAKER:\s*(.+?)\]$")),
    ("key", re.compile(r"^\[KEY\]$")),
    ("sentence", re.compile(r"^\[SENTENCE:\s*(.+?)\]$")),
    ("broll", re.compile(r"^\[BROLL:\s*(.+?)\]$")),
    ("blur", re.compile(r"^\[BLUR\s+" + RANGE + r":\s*(.+?)\]$")),
    ("end", re.compile(r"^\[END\]$")),
]
V_LINE = re.compile(r"^V(\d+)\s+(.*)$")
# content items take screen time; the rest decorate the next content item
CONTENT = {"cold_open", "clip", "v"}


def sec(ts):
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def fmt(t):
    t = max(0.0, float(t))
    return f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def parse(text):
    """-> (items, errors). Each item: {"kind", "line", ...}. A V block: {"kind": "v", "n", "text"}."""
    items, errors = [], []
    cur = None
    for ln, raw in enumerate((text or "").splitlines(), 1):
        s = raw.strip()
        if not s:
            cur = None
            continue
        m = V_LINE.match(s)
        if m:
            cur = {"kind": "v", "line": ln, "n": int(m.group(1)), "text": m.group(2).strip()}
            items.append(cur)
            continue
        if s.startswith("["):
            cur = None
            for kind, rx in TAGS:
                t = rx.match(s)
                if not t:
                    continue
                it = {"kind": kind, "line": ln}
                g = t.groups()
                if kind in ("cold_open", "clip"):
                    it["a"], it["b"] = sec(g[0]), sec(g[1])
                elif kind == "blur":
                    it["a"], it["b"], it["what"] = sec(g[0]), sec(g[1]), g[2].strip()
                elif g:
                    it["text"] = g[0].strip()
                items.append(it)
                break
            else:
                errors.append(f"line {ln}: unknown or misspelled tag: {s[:80]}")
            continue
        if cur is not None:                       # a V block running on over the next line
            cur["text"] = (cur["text"] + " " + s).strip()
        else:
            errors.append(f"line {ln}: text outside a V block or tag: {s[:80]}")
    return items, errors


def words(t):
    return re.findall(r"[A-Za-z0-9$%'.,-]+", t or "")


def _norm(t):
    return re.sub(r"[^a-z0-9 ]+", " ", (t or "").lower()).split()


def text_in(segs, a, b):
    return " ".join(s["text"] for s in segs or [] if s["end"] > a and s["start"] < b)


def sentence_found(sentence, segs, a, b):
    """Does the [SENTENCE] text match what is said in [a, b]? Number words and digits both count."""
    want, have = _norm(sentence), _norm(text_in(segs, a - 1, b + 1))
    if not want:
        return False
    nums = {"1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six", "7": "seven", "8": "eight",
            "9": "nine", "10": "ten", "15": "fifteen", "20": "twenty", "25": "twenty five", "30": "thirty"}
    hs = " ".join(have)
    for d, w in nums.items():
        hs = re.sub(rf"\b{w}\b", d, hs)
    ws = " ".join(want)
    for d, w in nums.items():
        ws = re.sub(rf"\b{w}\b", d, ws)
    if ws in hs:
        return True
    hw, ww = hs.split(), ws.split()
    best = 0.0
    for i in range(max(1, len(hw) - len(ww) + 1)):
        best = max(best, difflib.SequenceMatcher(None, ww, hw[i:i + len(ww)]).ratio())
    return best >= 0.75


def next_of(items, i, kinds):
    for j in range(i + 1, len(items)):
        if items[j]["kind"] in kinds:
            return j
    return None


def check(items, *, variant, pack, source_len=None, segs=None, voice=None, facts="", other_packs=None, test=False):
    """Pre-render checks (doc section 5 step 4 + section 6 run prompt). -> problems (strings); empty = OK.
    voice: {n: seconds} of the voice files found. other_packs: {"colors", "fonts", "files", "voices"} of the other packs."""
    P = []
    vcfg = pack["variants"].get(variant)
    if not vcfg:
        return [f"unknown variant '{variant}' (full_story or hearing_cut)"]
    vc = pack["voice"]
    if not items or items[0]["kind"] != "cold_open":
        P.append("the script must start with [COLD OPEN a to b]")
    if sum(1 for x in items if x["kind"] == "cold_open") > 1:
        P.append("only one [COLD OPEN] per script")
    if not items or items[-1]["kind"] != "end":
        P.append("the script must end with [END]")
    vs = [x for x in items if x["kind"] == "v"]
    if not vs:
        P.append("no V blocks")
    ns = [x["n"] for x in vs]
    if ns != list(range(1, len(ns) + 1)):
        P.append(f"V blocks must be numbered V1, V2 ... in order (found {ns[:12]})")
    for x in vs:
        n = len(words(x["text"]))
        if n > vc["max_words"]:
            P.append(f"line {x['line']}: V{x['n']} has {n} words (max {vc['max_words']}) - split it in two")
        if voice is not None:
            d = voice.get(x["n"])
            if d is None:
                P.append(f"V{x['n']}: voice file missing (voice/V{x['n']:02d}.mp3)")
            elif d > vc["max_seconds"] + 0.05:
                P.append(f"V{x['n']}: voice clip is {d:.1f} s (max {vc['max_seconds']:.0f} s) - split the block")
    for x in items:
        if x["kind"] in ("cold_open", "clip", "blur"):
            if x["b"] <= x["a"]:
                P.append(f"line {x['line']}: {x['kind'].upper().replace('_', ' ')} ends before it starts")
            if source_len is not None and x["b"] > source_len + 0.5:
                P.append(f"line {x['line']}: {fmt(x['b'])} is past the end of the source ({fmt(source_len)})")
    co = next((x for x in items if x["kind"] == "cold_open"), None)
    if co:
        lo, hi = vcfg["cold_open_s"]
        d = co["b"] - co["a"]
        if not (lo - 0.5 <= d <= hi + 0.5):
            P.append(f"cold open is {d:.1f} s - {variant} needs {lo}-{hi} s")
        if segs is not None:
            first = next((s for s in segs if s["end"] > co["a"]), None)
            if first is None or first["start"] > co["a"] + 1.0:
                P.append(f"cold open starts on silence ({fmt(co['a'])}) - start it on the first spoken word")
    if co and vs and items.index(vs[0]) < items.index(co):
        P.append("V1 must come after the cold open")
    for i, x in enumerate(items):
        if x["kind"] == "speaker":
            if x["text"].upper() not in pack["speakers"]:
                P.append(f"line {x['line']}: speaker '{x['text']}' - use one of {', '.join(pack['speakers'])}")
            if next_of(items, i, {"clip", "cold_open"}) is None:
                P.append(f"line {x['line']}: [SPEAKER] with no clip after it")
        if x["kind"] == "key" and next_of(items, i, {"clip"}) is None:
            P.append(f"line {x['line']}: [KEY] with no clip after it")
        if x["kind"] == "sentence":
            j = next_of(items, i, {"clip"})
            if j is None:
                P.append(f"line {x['line']}: [SENTENCE] with no clip after it")
            elif segs is not None and not sentence_found(x["text"], segs, items[j]["a"], items[j]["b"]):
                P.append(f"line {x['line']}: [SENTENCE: {x['text']}] is not what is said in the clip after it "
                         f"({fmt(items[j]['a'])}-{fmt(items[j]['b'])})")
        if x["kind"] == "broll" and next_of(items, i, {"v"}) is None:
            P.append(f"line {x['line']}: [BROLL] with no V block after it")
    fl = (facts or "").lower()
    if facts:
        for x in items:
            if x["kind"] == "label":
                parts = [p.strip() for p in x["text"].split(",") if p.strip()]
                miss = [p for p in parts if p.lower() not in fl]
                if miss:
                    P.append(f"line {x['line']}: [LABEL: {x['text']}] - not in facts.txt: {', '.join(miss)}")
            if x["kind"] == "charge":
                parts = [p.strip() for p in x["text"].split(",") if p.strip()]
                statute = parts[-1] if len(parts) > 1 else ""
                if not parts or parts[0].lower() not in fl:
                    P.append(f"line {x['line']}: [CHARGE] charge '{parts[0] if parts else ''}' not in facts.txt")
                if statute and statute.lower() not in fl:
                    P.append(f"line {x['line']}: [CHARGE] statute '{statute}' not in facts.txt")
    elif not test:
        P.append("facts.txt missing - LABEL dates and CHARGE statutes cannot be checked")
    if not vcfg.get("chapter_cards"):
        if sum(1 for x in items if x["kind"] == "label") > 1:
            P.append("hearing_cut uses one [LABEL] (the setup) only")
    if other_packs:
        mine = {c.upper() for k, c in pack["palette"].items() if k != "white"}
        shared = sorted(mine & {c.upper() for c in other_packs.get("colors", ())})
        if shared:
            P.append(f"palette shared with another pack: {', '.join(shared)}")
        for kind in ("fonts", "files"):
            for name, owner in sorted((other_packs.get("shared_" + kind) or {}).items()):
                P.append(f"{kind[:-1]} '{name}' is the same file as {owner} - Sovereign Files needs its own")
        v = (vc.get("voice_id") or "").strip()
        if v and v in (other_packs.get("voices") or {}):
            P.append(f"voice {v} is also used by {other_packs['voices'][v]}")
    v = (vc.get("voice_id") or "").strip()
    if not test and not v:
        P.append("pack.json voice.voice_id is empty - set the Sovereign Files JSF Labs voice id (jsf_...)")
    elif v and not v.startswith("jsf_"):
        P.append(f"pack.json voice.voice_id {v!r} is not a JSF Labs voice id (jsf_default_... or jsf_...)")
    return P


def runtime_estimate(items, voice):
    """Seconds of the finished video (clips + voice + cards), voice = {n: seconds}."""
    t = 0.0
    for x in items:
        if x["kind"] in ("clip", "cold_open"):
            t += x["b"] - x["a"]
        elif x["kind"] == "v":
            t += (voice or {}).get(x["n"], len(words(x["text"])) / 2.6)
    return t


def other_packs(root, me):
    """Colours, font/asset file hashes and voices (ai33 / JSF Labs ids) of every other pack, to stop a shared asset."""
    import hashlib
    root = Path(root)
    hexrx = re.compile(r"#[0-9A-Fa-f]{6}\b|0x[0-9A-Fa-f]{6}\b")
    colors, hashes, voices = set(), {}, {}
    for d in sorted(p for p in (root / "styles").iterdir() if p.is_dir() and p.name != me):
        for f in list(d.glob("*.json")) + list(d.glob("engine/*.py")):
            try:
                txt = f.read_text(encoding="utf-8")
            except OSError:
                continue
            colors |= {("#" + c[-6:]).upper() for c in hexrx.findall(txt)}
            for v in re.findall(r"\bjsf_[A-Za-z0-9_]{3,}", txt):
                voices.setdefault(v, d.name)
            if f.name == "style.json":
                try:
                    v = (json.loads(txt).get("config") or {}).get("ai33_voice")
                    if v:
                        voices[str(v)] = d.name
                except ValueError:
                    pass
        for f in d.rglob("*"):
            if f.is_file() and f.suffix.lower() in (".ttf", ".otf", ".woff2", ".png", ".mp4", ".mp3", ".wav", ".m4a"):
                try:
                    hashes[hashlib.sha1(f.read_bytes()).hexdigest()] = f"{d.name}/{f.relative_to(d).as_posix()}"
                except OSError:
                    pass
    for f in (root / "ucf").glob("*.py"):                # shared engine palettes (doc / paper looks)
        try:
            colors |= {("#" + c[-6:]).upper() for c in hexrx.findall(f.read_text(encoding="utf-8"))}
        except OSError:
            pass
    return {"colors": colors, "hashes": hashes, "voices": voices}


def shared_files(pack_dir, others):
    """{relative file name: other pack file} for every Sovereign Files font / asset / music file that another pack also has."""
    import hashlib
    out = {"shared_fonts": {}, "shared_files": {}}
    for f in Path(pack_dir).rglob("*"):
        if f.is_file() and f.suffix.lower() in (".ttf", ".otf", ".woff2", ".png", ".mp4", ".mp3", ".wav", ".m4a"):
            h = hashlib.sha1(f.read_bytes()).hexdigest()
            if h in others["hashes"]:
                key = "shared_fonts" if f.suffix.lower() in (".ttf", ".otf", ".woff2") else "shared_files"
                out[key][f.relative_to(pack_dir).as_posix()] = others["hashes"][h]
    return out
