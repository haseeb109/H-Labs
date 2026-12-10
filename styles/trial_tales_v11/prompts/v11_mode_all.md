════════════════════════════════════════════════════════════════
 MODE "ALL CASES" (Trial Tales v11) — overrides Rule 4 and every bundling rule in v9
════════════════════════════════════════════════════════════════
B.1 List EVERY case of the stream with its real range, status "used" when it has a
    real hearing of 2:00 or more. The SCRIPT decides which become videos: a case with
    {MIN_CASE}+ of hearing (after cleaning) and a good score gets its own video; shorter
    cases of the same category are joined 2-3 per video. So never drop a short case
    yourself - give it its range, category and signals.
B.2 Pure procedure with no hearing: status "rejected" (v9 rule).
B.3 Never chop a case to make it shorter. A 45-minute trial is one case.
B.4 Interrupted case (called, recess, called again): give "interrupted": true and
    "segments" [{"in","out"}] in time order - the script joins the parts.
B.5 SCORING: every used case carries "category", "case_types", "signals" (six values
    0-3) and "skip" exactly as in TRIAL TALES v11 V11-1. No "virality" block, no total.
B.6 In PASS A return "cases" only (no "videos"). The script packages each video in
    PASS B.
