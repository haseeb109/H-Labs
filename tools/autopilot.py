"""H Labs case autopilot from a terminal (the Studio runs it on its own when it is switched on: Case library > Autopilot).

    python tools/autopilot.py --plan      which free case each channel would get next (nothing is claimed)
    python tools/autopilot.py --record    write the Excel record again (state/library/H Labs case record.xlsx + output/)
    python tools/autopilot.py --index     index new livestreams of the court channel + a few old streams (no claims)

Claiming and queueing the cases happens in the Studio (it owns the queue), so a case is never claimed without a video.
"""
import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import ucf  # noqa: E402,F401
from ucf import autopilot, channels, config, library  # noqa: E402


def ui(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--index", action="store_true")
    a = ap.parse_args(argv)
    config.load_env()
    cfg = config.load()
    if a.index:
        res = autopilot.run(cfg, add_job=None, ui=ui)
        ui(f"{res['new_streams']} new stream(s), {res['backfilled']} old stream(s) indexed; errors: {res['errors'] or 'none'}")
    if a.plan or not (a.index or a.record):
        lanes = channels.profiles()
        for sid, ln in lanes.items():
            print(f"{ln['name']:<22} {', '.join(ln['categories'])}  |  {', '.join(ln['hearings'])}")
        streams, claims = library.load_all()
        for r, sid in channels.route(library.table(streams, claims), lanes, done=channels.counts(claims)):
            print(f"  -> {lanes[sid]['name']:<20} s{r['score']:<2} {r['category']:<19} {r.get('hearing', ''):<20} {r['name'][:28]:<28} {r['link']}")
    if a.record:
        streams, claims = library.load_all()
        ui(f"record: {channels.record(streams, claims)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
