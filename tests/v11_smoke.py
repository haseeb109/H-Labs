"""Offline smoke test of the Trial Tales v11 style (no brain, no network, dummy voice):
    python3 tests/v11_smoke.py [--keep] [--4k]
Builds a fake 2-tile Zoom stream (court | judge, Zoom's green active-speaker border, speech tones + a 6 s silence),
its transcript and a v11 plan with two cases (the second joined into the same video), then runs the v11 case cleaning,
the script repairs, the validator and the renderer. Output: output/_v11_smoke/ (video.mp4, thumbnail, overlays.json ...)."""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ucf import config, v11 as V11, validate as VAL                 # noqa: E402
from ucf.timeutil import fmt_tc                                     # noqa: E402

KEEP = "--keep" in sys.argv
FOURK = "--4k" in sys.argv
WORK = ROOT / "work" / "_v11_smoke"
OUT = ROOT / "output" / "_v11_smoke"
STREAM = 300.0

# (start, end, who, text) - a probation-revocation hearing called at 0:20, outcome at ~3:20, next case called at 3:40
LINES = [
    (20.0, 24.0, "J", "Calling CR2469, State of Texas versus Marcus Hale."),
    (25.0, 28.5, "D", "Yes ma'am, I'm here."),
    (30.0, 34.0, "J", "Mr. Hale, you are on probation for your third DWI, do you understand that?"),
    (35.0, 38.0, "D", "Yes ma'am, I understand."),
    (40.0, 44.0, "J", "Your last test came back positive for alcohol two weeks ago."),
    (45.0, 48.5, "D", "I only had one drink, I swear."),
    (50.0, 54.0, "J", "That's not what the report says. It says you failed to report four times."),
    (55.0, 58.0, "D", "I didn't know I had to call."),
    (66.0, 70.0, "J", "You were told in writing. Do you see this signature?"),      # 6 s silence before (58-66) -> cut
    (71.0, 74.0, "D", "Yes ma'am, that's mine."),
    (80.0, 84.0, "L", "Your Honor, my client asks for treatment instead of jail."),
    (86.0, 90.0, "J", "The State asks for six years. He is facing up to ten years."),
    (95.0, 99.0, "D", "Please, I have a job now, I'm sorry."),
    (105.0, 109.0, "J", "Is something funny to you? Stop talking while I'm talking."),
    (115.0, 119.0, "J", "I am not accepting this plea. This is your fourth violation."),
    (125.0, 129.0, "D", "Your Honor I didn't mean to."),
    (135.0, 139.0, "J", "You had three chances on probation and you wasted every one."),
    (150.0, 154.0, "J", "The court finds the violations true."),
    (160.0, 164.0, "D", "Please give me one more chance."),
    (170.0, 174.0, "J", "The motion to revoke is granted."),
    (195.0, 200.0, "J", "I sentence you to eight years in the Texas Department of Criminal Justice."),
    (201.0, 203.0, "D", "No, no."),
    (220.0, 224.0, "J", "Calling CR2470, State of Texas versus Dana Ruiz."),
    (225.0, 228.0, "D", "Good morning, Your Honor."),
    (230.0, 234.0, "J", "Miss Ruiz, you are here on your second DWI probation violation."),
    (236.0, 240.0, "D", "Yes ma'am, I failed to report twice."),
    (244.0, 248.0, "J", "Your interlock shows three failed tests in one month."),
    (252.0, 256.0, "D", "My car was used by my brother."),
    (260.0, 264.0, "J", "That's not what the report says, it's your breath sample."),
    (268.0, 272.0, "J", "Probation is continued with ninety days in jail."),
    (273.0, 275.0, "D", "Thank you."),
]


def make_stream(path):
    """2-tile Zoom gallery 1280x720 (court tile left, judge tile right) with the green active-speaker border + tones."""
    boxes = []
    for s, e, who, _t in LINES:
        x = 640 if who == "J" else 0
        boxes.append(f"drawbox=x={x}:y=180:w=640:h=360:color=0x20E020:t=6:enable='between(t,{s},{e})'")
    vf = ("[0:v]scale=640:360[a];[1:v]scale=640:360,hue=s=0.3[b];[a][b]hstack=2,pad=1280:720:0:180:black," + ",".join(boxes)
          + ",format=yuv420p[v]")
    tone = "+".join(f"between(t,{s},{e})*0.25*sin(2*PI*(180+40*sin(t*3))*t)" for s, e, _w, _t in LINES)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s=640x360:r=30:d={STREAM}",
                    "-f", "lavfi", "-i", f"smptebars=s=640x360:r=30:d={STREAM}",
                    "-f", "lavfi", "-i", f"aevalsrc='{tone}+0.0005*random(0)':s=48000:d={STREAM}",
                    "-filter_complex", vf, "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                    "-c:a", "aac", "-shortest", str(path)], check=True)


def plan():
    c1 = {"id": 1, "name": "Marcus Hale", "cause_no": "CR2469", "in": "0:00:20", "out": "0:03:39", "status": "used",
          "ruling_tc": "0:03:15", "charge": "Third DWI - probation violation", "facing": "Up to 10 years",
          "question": "Will the judge give him treatment?", "result": {"sentence": "eight years TDCJ", "conditions": "none"},
          "category": "probation_dwi", "case_types": ["mtr", "dwi"],
          "signals": {"judge_intensity": 3, "defendant_behaviour": 2, "big_number": 2, "twist": 2, "clear_outcome": 3, "hook_strength": 2},
          "skip": {"child_victim": False, "child_sexual": False, "graphic_injury_main": False},
          "phases": [{"phase": "call", "tc": "0:00:20", "evidence": "Calling CR2469"},
                     {"phase": "ruling", "tc": "0:03:15", "evidence": "I sentence you to eight years"}],
          "trims": []}
    c2 = {"id": 2, "name": "Dana Ruiz", "cause_no": "CR2470", "in": "0:03:40", "out": "0:04:40", "status": "used",
          "ruling_tc": "0:04:28", "charge": "Second DWI - probation violation", "facing": "Probation revocation",
          "question": "Will she go to jail?", "result": {"sentence": "probation continued, 90 days", "conditions": "interlock"},
          "category": "probation_dwi", "case_types": ["mtr"],
          "signals": {"judge_intensity": 2, "defendant_behaviour": 1, "big_number": 1, "twist": 1, "clear_outcome": 3, "hook_strength": 1},
          "phases": [{"phase": "call", "tc": "0:03:40"}, {"phase": "ruling", "tc": "0:04:28"}]}
    v = {"n": 1, "case_ids": [1, 2],
         "hook": {"in": "0:01:54", "out": "0:02:07", "headline": "NOT ACCEPTING THIS PLEA", "spoken": ""},
         "vo1": {"text": "A man on probation for his third DWI stands before Judge Boyd asking for treatment instead of jail. His last "
                         "test came back positive two weeks ago. He is facing up to ten years. Watch what happens when the judge reads his file."},
         "bridges": [{"after_case_id": 1, "text": "A woman on her second DWI probation stands before Judge Boyd next. Her interlock "
                                                  "shows three failed tests in one month. Probation is on the line today. Watch what happens "
                                                  "when she blames her brother."}],
         "explainers": [{"tc": "0:01:22", "text": "Here's what you need to know: a motion to revoke means the State wants his "
                                                  "probation ended. If the judge agrees, the original sentence range comes back."}],
         "vo_final": {"text": "Four violations closed the door on treatment. If you want to see what happens when a defendant "
                              "argues back, watch this next."},
         "quiz": None,
         "callouts": [{"tc": "0:01:55", "text": "NOT ACCEPTING THIS PLEA", "accent": "NOT"},
                      {"tc": "0:01:45", "text": "IS SOMETHING FUNNY TO YOU", "accent": "FUNNY"}],
         "overlays": [{"tc": "0:01:31", "kind": "fact", "text": "FACING UP TO 10 YEARS", "dur": 4.5, "evidence": "He is facing up to ten years"},
                      {"tc": "0:04:08", "kind": "fact", "text": "THREE FAILED INTERLOCK TESTS", "dur": 4.5,
                       "evidence": "Your interlock shows three failed tests"}],
         "moments": [{"tc": "0:03:21", "kind": "outcome"}],
         "thumbnail": {"window_in": "0:02:05", "window_out": "0:02:08", "text": "4 VIOLATIONS LATER", "gold_word": "4",
                       "placement": "top", "pointer": "arrow", "judge_face": False},
         "titles": [{"slot": 1, "pattern": "probation_count", "text": "On Probation for a Third DWI — Then the Fourth Violation Hit"},
                    {"slot": 2, "pattern": "bigger_problem", "text": "He Failed to Report Four Times — Judge Boyd Saw a Bigger Problem"},
                    {"slot": 3, "pattern": "thought_twist", "text": "He Thought Treatment Was a Sure Thing — Judge Boyd Read His File"},
                    {"slot": 4, "pattern": "refuses", "text": "Four Violations Later He Asked for Treatment — Judge Boyd REFUSES"},
                    {"slot": 5, "pattern": "one_moment", "text": "One Positive Test Ended His Hope of Treatment Instead of Prison"}],
         "description": {"first_line": "Would you give him treatment?", "what_happens": "A third-DWI probationer asks for treatment.",
                         "pending_note": None, "search_question": "What happens when you violate DWI probation in Texas?",
                         "answer": "x " * 90, "related_question": "Can a judge revoke probation for one positive test?"},
         "chapters": [{"tc": "0:00:20", "label": "The call"}, {"tc": "0:01:00", "label": "The file"},
                      {"tc": "0:01:40", "label": "Not accepting"}, {"tc": "0:02:40", "label": "The ruling"},
                      {"tc": "0:03:40", "label": "The next DWI"}],
         "tags": ["t%d" % i for i in range(12)], "pinned_comment": "x", "community_post": "word " * 40,
         "publish": {"slot": "9am ET"}, "verdict_pending": False, "followup_owed": None}
    return {"schema": "v10", "mode": "60", "judge_name": "Judge Stephanie Boyd", "source_file": "smoke.mp4",
            "cases": [c1, c2], "videos": [v], "gaps": [{"in": "0:00:00", "out": "0:00:20", "kind": "NON-CASE", "label": "docket call"}]}


def main():
    t0 = time.time()
    WORK.mkdir(parents=True, exist_ok=True)
    src = WORK / "smoke.mp4"
    if not src.exists():
        make_stream(src)
    segs = [{"start": s, "end": e, "text": t} for s, e, _w, t in LINES]
    (WORK / "transcript.json").write_text(json.dumps(segs), encoding="utf-8")
    cfg = config.load(style="trial_tales_v11")
    config.apply_mode(cfg, "60")
    cfg.update({"tts_order": ["dummy"], "x264_preset": "ultrafast", "_v11_work": str(WORK), "work_dir": "work/_v11_smoke",
                "judge_name": "Judge Stephanie Boyd", "_judge": "boyd"})
    if not FOURK:
        cfg.update({"export_width": 1920, "export_height": 1080})
    p = plan()
    env = V11.audio_env(src, WORK)
    V11.ENV["env"] = env
    by = {c["id"]: c for c in p["cases"]}
    for c, nxt in ((by[1], 220.0), (by[2], None)):
        for n in V11.clean_case(c, segs, env, cfg, next_call=nxt):
            print("clean:", n)
    for n in V11.fix_video(p["videos"][0], [by[1], by[2]], segs, cfg, env):
        print("fix:", n)
    errs, warns = VAL.validate(p, STREAM, segs, cfg)
    print("validator errors:", errs or "none")
    print("warnings:", warns[:6])
    import importlib.util
    spec = importlib.util.spec_from_file_location("r11", ROOT / "styles/trial_tales_v11/engine/render_v11.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    rn = m.V11Renderer(cfg, {"smoke.mp4": {"path": str(src), "url": ""}}, ROOT)
    res = rn.render_video(p, p["videos"][0], OUT, WORK / "tts", print)
    rn.thumbnail(p, p["videos"][0], OUT)
    qc = rn.qc(res["final"], res["measured_total"])
    V11.write_video_files(OUT, p["videos"][0], [by[1], by[2]], res["v11"]["cues"], cfg)
    gates = V11.qc_gates(p["videos"][0], [by[1], by[2]], segs, res, qc, cfg, "Judge Stephanie Boyd", rn.thumb_report)
    (OUT / "qc_report.md").write_text(V11.qc_report_md("smoke", [(1, OUT.name, gates)]), encoding="utf-8")
    print("timeline:")
    for r in res["rows"]:
        print(f"  {fmt_tc(r['start'], False)} {r['kind']:<10} {r['dur']:6.1f}s")
    print("QC:", qc)
    for k, (ok, note) in gates.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {k}: {note}")
    print(f"done in {time.time() - t0:.0f} s -> {res['final']}")
    if not KEEP:
        shutil.rmtree(ROOT / "work" / "_v11_smoke" / "_v11_gfx", ignore_errors=True)
    return errs, gates, res


if __name__ == "__main__":
    main()
