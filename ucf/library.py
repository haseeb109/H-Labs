"""Case library (2026-12-02): every case of a court channel's livestreams, found once, sorted into 5 categories, shared by all
PCs through a PRIVATE GitHub repo; an editor picks a case, the tool makes ONLY that case in a style, and the case is claimed
so no other channel / editor makes it again.

Repo layout (config "library_repo", default haseeb109/hlabs-library):
    streams/<video_id>.json   one per indexed stream: title, date, url, cases [...]
    claims/<case_id>.json     one per claimed case: style, editor, pc, date  (created with "must not exist" = atomic claim)
Token (Settings > API keys > GitHub library): fine-grained, ONLY that repo, Contents: Read and write.
Without a token the library lives in state/library/ on this PC only.

Index a stream: YouTube captions (yt-dlp, free) -> the brain lists the cases (name, charge, category, start/end, score,
two-line story) -> streams/<id>.json. Make a case: run_stream --section <in>-<out> --mode asis downloads ONLY that part.
"""
import base64
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from .timeutil import fmt_tc, parse_tc

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / "state" / "library"
KEY_FILE = Path.home() / ".config" / "umf" / "github_library.env"

CATEGORIES = {
    "Probation & Bond": "probation revocation / adjudication, bond violations, bond hearings, warrants, failure to appear, "
                        "motions to revoke, community supervision",
    "DWI & Traffic": "DWI / DUI, intoxication assault or manslaughter, evading arrest in a vehicle, driving while license "
                     "invalid, crashes, reckless driving",
    "Drugs": "possession, delivery / manufacture, paraphernalia, drug-free zone, overdose cases",
    "Violence & Weapons": "assault, family / domestic violence, aggravated assault, robbery, murder, unlawful carrying or "
                          "possession of a weapon, terroristic threat, sexual offences, child endangerment",
    "Theft & Fraud": "theft, burglary, shoplifting, forgery, fraud, identity theft, criminal mischief, trespass, "
                     "unauthorized use of a vehicle",
}


# ---------------------------------------------------------------- storage: GitHub repo (shared) or this PC
def repo():
    try:
        r = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig")).get("library_repo")
    except (OSError, ValueError):
        r = None
    return str(r or "haseeb109/hlabs-library")


def token():
    for f in (KEY_FILE, Path.home() / ".config" / "umf" / "github.env"):
        try:
            for ln in f.read_text(encoding="utf-8").splitlines():
                k, _, v = ln.partition("=")
                if k.strip() in ("GITHUB_LIBRARY_TOKEN",) and v.strip():
                    return v.strip().strip("'\"")
        except OSError:
            continue
    return ""


class LibraryError(RuntimeError):
    pass


def _api(method, path, body=None, tok=None):
    req = urllib.request.Request(f"https://api.github.com/repos/{repo()}/{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {tok or token()}", "Accept": "application/vnd.github+json",
                                          "User-Agent": "hlabs-library", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except OSError as e:
        raise LibraryError(f"GitHub could not be reached: {e}")


def _put(path, data, message, must_be_new=False):
    """Create / replace one JSON file. must_be_new -> False when it already exists (the atomic claim)."""
    raw = base64.b64encode(json.dumps(data, indent=1, ensure_ascii=False).encode()).decode()
    body = {"message": message, "content": raw}
    if not must_be_new:
        st, cur = _api("GET", f"contents/{path}")
        if st == 200 and cur.get("sha"):
            body["sha"] = cur["sha"]
    st, res = _api("PUT", f"contents/{path}", body)
    if st in (200, 201):
        return True
    if must_be_new and st in (409, 422):
        return False
    raise LibraryError(f"GitHub refused {path} (HTTP {st}: {str(res.get('message', ''))[:120]}) - check the library token")


def _list_dir(path):
    """Files directly in <path>/ of the repo: [{"name", "path", "sha"}]. Audit 2026-12-05: the contents API lists at most
    1,000 files of a folder - with 1,700+ streams the rest were silently missing. The git tree API lists them all."""
    st, res = _api("GET", "git/trees/HEAD?recursive=1")
    if st in (404, 409):                                   # empty repo (no commit yet) / no such repo
        if st == 404:
            raise LibraryError(f"library repo {repo()} not found - create it (private) and check the library token")
        return []
    if st != 200 or not isinstance(res, dict):
        raise LibraryError(f"GitHub listing {path} failed (HTTP {st}) - check the library token / repo {repo()}")
    if res.get("truncated"):
        raise LibraryError(f"the library repo {repo()} is too big for one listing - tell the developer")
    pre = path.strip("/") + "/"
    return [{"name": t["path"][len(pre):], "path": t["path"], "sha": t.get("sha")} for t in res.get("tree") or []
            if t.get("type") == "blob" and t.get("path", "").startswith(pre) and "/" not in t["path"][len(pre):]]


def _get_json(item):
    """One JSON file of the repo (contents API, base64; files here are a few KB)."""
    st, res = _api("GET", f"contents/{item['path']}")
    if st != 200:
        raise LibraryError(f"GitHub read {item['path']} failed (HTTP {st})")
    return json.loads(base64.b64decode(res.get("content", "")).decode("utf-8"))


def shared():
    return bool(token())


def save_stream(rec):
    if shared():
        _put(f"streams/{rec['id']}.json", rec, f"index {rec['id']}: {len(rec['cases'])} case(s)")
    LOCAL.joinpath("streams").mkdir(parents=True, exist_ok=True)
    (LOCAL / "streams" / f"{rec['id']}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")


def load_all():
    """-> (streams [rec], claims {case_id: claim}). Shared repo when a token is set (cached locally), else this PC."""
    streams, claims = [], {}
    if shared():
        for it in _list_dir("streams"):
            if it.get("name", "").endswith(".json"):
                p = LOCAL / "streams" / it["name"]
                try:
                    cached = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
                except (OSError, ValueError):            # a half-written cache file: read it again from GitHub
                    cached = {}
                if cached and cached.get("_sha") == it.get("sha"):
                    streams.append(cached)
                    continue
                rec = _get_json(it)
                rec["_sha"] = it.get("sha")
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
                streams.append(rec)
        for it in _list_dir("claims"):
            if it.get("name", "").endswith(".json"):
                claims[it["name"][:-5]] = {"sha": it.get("sha")}
        cdir = LOCAL / "claims"
        cdir.mkdir(parents=True, exist_ok=True)
        for cid in claims:                               # details of a claim: cached once (claims never change)
            p = cdir / f"{cid}.json"
            if not p.exists():
                st, res = _api("GET", f"contents/claims/{cid}.json")
                if st == 200:
                    p.write_text(base64.b64decode(res.get("content", "")).decode("utf-8"), encoding="utf-8")
            try:
                claims[cid] = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                claims[cid] = {"style": "?"}
    else:
        for p in sorted((LOCAL / "streams").glob("*.json")):
            try:
                streams.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        for p in sorted((LOCAL / "claims").glob("*.json")):
            claims[p.stem] = json.loads(p.read_text(encoding="utf-8"))
    return streams, claims


def claim(case_id, style, editor="", pc=""):
    """-> True when THIS call claimed the case, False when someone already had it."""
    data = {"case": case_id, "style": style, "editor": editor, "pc": pc, "date": time.strftime("%Y-%m-%d %H:%M")}
    if shared():
        ok = _put(f"claims/{case_id}.json", data, f"claim {case_id} for {style}", must_be_new=True)
    else:
        p = LOCAL / "claims" / f"{case_id}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        ok = not p.exists()
    if ok:
        (LOCAL / "claims").mkdir(parents=True, exist_ok=True)
        (LOCAL / "claims" / f"{case_id}.json").write_text(json.dumps(data), encoding="utf-8")
    return ok


# ---------------------------------------------------------------- finding streams + cases
def channel_streams(channel_url, cfg, limit=None):
    """Every past livestream of a channel (its /streams tab): [{"id", "title", "url"}], newest first."""
    from . import download
    u = channel_url.rstrip("/")
    if not re.search(r"/(streams|videos|live)$", u):
        u += "/streams"
    r = subprocess.run(download._cmd(cfg) + ["--flat-playlist", "-J", u], capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise LibraryError(f"could not list {u}: {(r.stderr or '').strip().splitlines()[-1:]}")
    ents = [e for e in (json.loads(r.stdout).get("entries") or [])
            if e.get("id") and e.get("live_status") not in ("is_live", "is_upcoming", "post_live")][: limit or None]
    return [{"id": e["id"], "title": e.get("title", ""), "url": f"https://www.youtube.com/watch?v={e['id']}"} for e in ents]


def video_id(url):
    m = re.search(r"(?:v=|youtu\.be/|/live/|/shorts/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else re.sub(r"\W+", "_", url)[-40:]


PROMPT = """You index court livestreams. Below is the auto-caption transcript of ONE livestream (timestamps H:MM:SS).
List EVERY case heard in it where the defendant's matter is actually discussed for at least 2 minutes.
For each case return:
  name     defendant's name as the court says it ("Unknown" if never said)
  charge   the offence in plain words
  category exactly one of: {cats}  - the UNDERLYING OFFENCE, also when the hearing is a probation
           violation, a plea or a bond matter (a revocation of DWI probation is "DWI & Traffic"); use
           "Probation & Bond" ONLY when the offence is never said
  hearing  exactly one of: {hears}
  sub      a 1-3 word sub-category (e.g. "DWI 3rd", "family violence", "organized retail theft")
  in, out  H:MM:SS where the case is called and where it ends (the next case starts / recess)
  score    1-10: how watchable for YouTube (conflict, emotion, surprise ruling, clear outcome)
  story    2 sentences, plain English, include the outcome if it is decided
Category guide:
{guide}
Hearing guide:
{hguide}
Cases are called like "Court is calling 2026 CR012083, State (of Texas) versus <name>" - that line is "in".
The offence is read out as "charged with / the offense of / pleading true to ...".
Real examples (Judge Boyd, 187th District Court):
  "you're charged with possession of a controlled substance penalty group one less than one gram ... application for
   deferred adjudication" -> Drugs / Plea & sentencing
  "placed on deferred adjudication for the offense of evading arrest detention with a vehicle ... violated condition
   number four ... true or not true?" -> DWI & Traffic / Probation violation
  "motion to set bond ... the court will set your bond at $20,000" (offence never said) -> Probation & Bond / Bond & warrant
  "agreed motion for continuance ... once you sign the reset form you're excused" -> its offence / Status / setting
  "you are still under oath ... direct examination" in a murder case -> Violence & Weapons / Jury trial
Score guide: 7-10 when the defendant or family speaks, tears, the judge lectures, a contested revocation ("not true"),
prison versus treatment is decided or a long sentence falls; 4-6 a plain plea or revocation with an outcome;
1-3 resets, continuances, warrants and paperwork with no outcome.
Return ONLY JSON: {{"cases": [{{"name": "...", "charge": "...", "category": "...", "hearing": "...", "sub": "...", "in": "0:12:30",
"out": "0:31:05", "score": 7, "story": "..."}}]}}

TRANSCRIPT:
{tx}
"""


def find_cases(lines, cfg, save=None, segs=None):
    """The brain lists the cases of one transcript. -> [case dicts] checked against the stream (times, category).
    2026-12-14: + hearing; a category / hearing the brain got wrong is taken from the case's own words (case_types)."""
    from . import brain as B
    from . import case_types as CT
    from .transcript import text_in
    prompt = PROMPT.format(cats=" | ".join(CATEGORIES), guide="\n".join(f"  {k}: {v}" for k, v in CATEGORIES.items()),
                           hears=" | ".join(CT.HEARINGS), hguide="\n".join(f"  {k}: {v}" for k, v in CT.HEARINGS.items()),
                           tx="\n".join(lines))
    bcfg = B.cfg_for(cfg, cfg.get("brain_pass_a") or cfg.get("brain", "hive")) if cfg.get("brain") in B.PROVIDERS else cfg
    bcfg["_usage_label"] = "library index"
    txt = B.stream_and_save([{"role": "user", "content": prompt}], bcfg, save)
    try:
        j = B.extract_json(txt)
    except ValueError as e:
        raise LibraryError(f"the brain's case list was not valid JSON ({e}) - index this stream again")
    raw = (j.get("cases") if isinstance(j, dict) else j if isinstance(j, list) else None) or []
    out = []
    for c in raw:
        if not isinstance(c, dict):
            continue
        try:
            a, b = parse_tc(c["in"]), parse_tc(c["out"])
        except (KeyError, TypeError, ValueError):
            continue
        if b - a < 120:
            continue
        said = text_in(segs, a, b) if segs else ""
        cat = c.get("category") if c.get("category") in CATEGORIES else next(
            (k for k in CATEGORIES if str(c.get("category") or "").lower()[:5] in k.lower()), None)
        if not cat or (cat == CT.FALLBACK_CATEGORY and said):      # "not said" / unknown: the case's own words decide
            cat = CT.category(said, c.get("charge")) if (said or c.get("charge")) else CT.FALLBACK_CATEGORY
        out.append({"name": str(c.get("name") or "Unknown")[:60], "charge": str(c.get("charge") or "")[:90], "category": cat,
                    "hearing": CT.pick_hearing(c.get("hearing"), said), "sub": str(c.get("sub") or "")[:30], "in": fmt_tc(a, False), "out": fmt_tc(b, False),
                    "minutes": round((b - a) / 60, 1), "score": _score(c.get("score")), "story": str(c.get("story") or "")[:300]})
    return out


def _score(x):
    """'7', 7.5, '8/10' -> 1..10 (a brain that wrote '8/10' used to stop the whole index with a ValueError)."""
    m = re.search(r"\d+(\.\d+)?", str(x if x is not None else ""))
    return max(1, min(10, round(float(m.group(0))))) if m else 5


MEDIA_EXT = (".mp4", ".mkv", ".webm", ".m4a", ".mp3", ".wav", ".mov", ".ts")


def local_media(vid, cfg, title=""):
    """A stream this PC already downloaded (config "streams_folder", searched with its sub folders): its file name holds
    the video id ("... [abc123XYZ_-].mp4", yt-dlp's default) or the stream's exact title. -> Path or None."""
    folder = str(cfg.get("streams_folder") or "").strip().strip('"')
    if not folder or not Path(folder).is_dir():
        return None
    want = re.sub(r"[^a-z0-9]+", "", (title or "").lower())
    for p in Path(folder).rglob("*"):
        if p.suffix.lower() in MEDIA_EXT and p.is_file() and ".part" not in p.name:
            try:
                if not p.stat().st_size:             # 2026-12-18: a 0-byte leftover ("file is empty") is no download
                    continue
            except OSError:
                continue
            if vid in p.name or (want and re.sub(r"[^a-z0-9]+", "", p.stem.lower()) == want):
                return p
    return None


def transcribe(url, vid, work, cfg, ui=print, title=""):
    """No captions and no shipped transcript: whisper the stream (the PC's own download when it has one, else the audio
    only - far smaller than the video). The transcript is kept for later runs. -> segs"""
    from . import download, transcript
    media = local_media(vid, cfg, title)
    if media:
        ui(f"  {vid}: whisper on the stream already on this PC ({media.name})")
    else:
        ui(f"  {vid}: downloading the audio for whisper ...")
        r = subprocess.run(download._cmd(cfg) + ["-f", "bestaudio/best", "--no-playlist", "-o", str(work / "audio.%(ext)s"), url],
                           capture_output=True, text=True, timeout=4 * 3600)
        got = sorted(p for p in work.glob("audio.*") if p.suffix.lower() in MEDIA_EXT)
        if r.returncode or not got:
            raise LibraryError(f"{vid}: audio download failed: {(r.stderr or '').strip().splitlines()[-1:]}")
        media = got[0]
    segs = transcript.whisper_safe(media, cfg.get("whisper_model", "base.en"), ui=ui)
    if not segs:
        raise LibraryError(f"{vid}: whisper heard no speech")
    transcript.save_cached(vid, segs)
    if not local_media(vid, cfg, title):
        for p in work.glob("audio.*"):
            p.unlink(missing_ok=True)
    return segs


def index_stream(url, cfg, ui=print, force=False, whisper=False):
    """Captions -> cases -> saved (shared repo + this PC). Skips a stream already in the library unless force.
    whisper=True (the autopilot): a stream with no captions and no shipped transcript is transcribed on this PC."""
    from . import download, transcript
    vid = video_id(url)
    if not force and (LOCAL / "streams" / f"{vid}.json").exists():
        ui(f"  {vid}: already in the library")
        return json.loads((LOCAL / "streams" / f"{vid}.json").read_text(encoding="utf-8"))
    work = ROOT / cfg.get("work_dir", "work") / "_library" / vid
    work.mkdir(parents=True, exist_ok=True)
    meta = {}
    try:
        meta = download.info(url, cfg)
    except Exception as e:  # noqa - the title / date are nice to have; the captions decide
        ui(f"  {vid}: no info ({str(e).splitlines()[-1][:100] if str(e) else e})")
    f = download.fetch_captions(url, work, cfg)
    segs = transcript.load_any(f) if f else transcript.bundled(vid)    # Judge Boyd's streams have NO YouTube captions
    if not segs and whisper:
        segs = transcribe(url, vid, work, cfg, ui, title=meta.get("title", ""))
    if not segs:
        raise LibraryError(f"{vid}: no captions on YouTube - index it later or run it as a normal job (whisper)")
    if not f:
        ui(f"  {vid}: no YouTube captions - using the transcript that ships with H Labs (data/transcripts)")
        meta = meta or {}
        b = transcript.bundled_info(vid)
        meta.setdefault("title", b.get("title", "")); meta.setdefault("upload_date", b.get("date", ""))
    cases = find_cases(transcript.compact_lines(segs), cfg, save=work / "brain_reply.txt", segs=segs)
    for c in cases:
        c["id"] = f"{vid}_{int(parse_tc(c['in']))}"
        c["link"] = f"https://www.youtube.com/watch?v={vid}&t={int(parse_tc(c['in']))}s"
    rec = {"id": vid, "url": url, "title": meta.get("title", ""), "date": meta.get("upload_date", ""),
           "duration": meta.get("duration", 0), "indexed": time.strftime("%Y-%m-%d %H:%M"), "cases": cases}
    save_stream(rec)
    ui(f"  {vid}: {len(cases)} case(s) - " + ", ".join(f"{c['category']}" for c in cases[:6]))
    return rec


def table(streams, claims):
    """Flat rows for the Studio page: one per case, newest stream first, with its claim (if any)."""
    rows = []
    for s in sorted(streams, key=lambda x: x.get("date", ""), reverse=True):
        for c in s.get("cases", []):
            rows.append(dict(c, stream=s["id"], title=s.get("title", ""), date=s.get("date", ""), url=s.get("url", ""),
                             claim=claims.get(c["id"])))
    return rows
