"""H Labs case library: index a court channel's livestreams once, then make ONE case at a time, never twice.

    python tools/library.py URL [URL ...]            index these streams (YouTube captions -> the brain lists the cases)
    python tools/library.py --channel URL [--limit N] index every past livestream of a channel (its /streams tab)
    python tools/library.py --list [--category "Drugs"] [--free]
    python tools/library.py --claim CASE_ID --style STYLE [--editor NAME]

The library is shared by every PC through the private GitHub repo in config "library_repo" (token: Studio > Settings >
API keys > GitHub library). Make a case from H Labs Studio > Case library (claims it and queues only its part).
"""
import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import ucf  # noqa: E402,F401
from ucf import config, library  # noqa: E402


def ui(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("urls", nargs="*")
    ap.add_argument("--channel")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--force", action="store_true", help="index again even when the stream is already in the library")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--category")
    ap.add_argument("--free", action="store_true", help="--list: only cases nobody made yet")
    ap.add_argument("--claim")
    ap.add_argument("--style")
    ap.add_argument("--editor", default="")
    ap.add_argument("--queued", action="store_true")
    a = ap.parse_args(argv)
    config.load_env()
    cfg = config.load()
    ui(f"library: {'GitHub ' + library.repo() if library.shared() else 'this PC only (no GitHub library token)'}")
    if a.claim:
        from ucf.access import pc_name
        ok = library.claim(a.claim, a.style or "?", a.editor, pc_name())
        ui("claimed" if ok else "ALREADY TAKEN by someone else")
        return 0 if ok else 3
    if a.list:
        streams, claims = library.load_all()
        for r in library.table(streams, claims):
            if (a.category and r["category"] != a.category) or (a.free and r["claim"]):
                continue
            mark = "x" if r["claim"] else " "
            print(f"[{mark}] {r['id']:<20} {r['category']:<19} {r['minutes']:>5}m  s{r['score']:<2} {r['name'][:28]:<28} {r['charge'][:40]}")
        return 0
    urls = list(a.urls)
    if a.channel:
        ui(f"listing the livestreams of {a.channel} ...")
        found = library.channel_streams(a.channel, cfg, a.limit)
        ui(f"  {len(found)} livestream(s)")
        urls += [f["url"] for f in found]
    if not urls:
        ap.error("give stream URLs, --channel, --list or --claim")
    done = failed = cases = 0
    for i, u in enumerate(urls, 1):
        ui(f"[{i}/{len(urls)}] {u}")
        try:
            rec = library.index_stream(u, cfg, ui=ui, force=a.force)
            done += 1
            cases += len(rec.get("cases", []))
        except Exception as e:  # noqa - one bad stream never stops a 1700-stream channel
            failed += 1
            ui(f"  ERROR: {str(e).splitlines()[0][:200] if str(e) else repr(e)}")
    ui(f"done: {done} stream(s) indexed, {cases} case(s), {failed} failed")
    return 0 if done or not failed else 1


if __name__ == "__main__":
    sys.exit(main())
