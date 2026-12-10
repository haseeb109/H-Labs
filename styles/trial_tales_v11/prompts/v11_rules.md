════════════════════════════════════════════════════════════════
 TRIAL TALES v11 — STYLE RULES (Dec 9, 2026 channel audit)
 Where anything above disagrees with this block, THIS BLOCK WINS.
════════════════════════════════════════════════════════════════
A case starts at the judge's case call ({JUDGE_NAME}'s court: the call-out line,
e.g. "calling CR2469") and ends after the outcome and the defendant's reaction.
Everything else on the docket is ignored.

V11-1 EVERY CASE (Pass A / every "cases" entry) also carries:
  "category": ONE of
     harsh_sentence     sentence you to · years in the Texas Department · not
                        accepting the plea · maximum · state asks N, judge gives more
     attitude_outburst  don't roll your eyes · stop talking · is something funny ·
                        lower your voice · interruptions · deputies called
     probation_dwi      motion to revoke · violation · failed to report · positive
                        for · interlock · DWI · third / fourth
     jail_treatment     waiting for a bed · treatment · SAFP · competency · days in
                        custody
     caught_lying       that's not what · dash cam · the report says · under oath ·
                        your test shows
     family_emotional   a family member speaks · my son / my daughter · crying ·
                        please give him
  "case_types": one or more of sentencing · plea_hearing · mtr · mtad · bond · dwi ·
     family_violence · theft_fraud · drugs · evading · violent_felony
  "signals": each 0-3, scored honestly from the transcript:
     judge_intensity     0 calm · 1 firm warning · 2 raised voice / sharp line ·
                         3 repeated sharp lines, a memorable quote
     defendant_behaviour 0 neutral · 1 nervous / brief excuse · 2 attitude, arguing,
                         smirking or crying · 3 outburst, walk-out, breakdown
     big_number          0 none · 1 one number (fine, days) · 2 years in prison or
                         N violations · 3 10+ years, or 3+ repeats (DWIs, probations)
     twist               0 none · 1 small surprise · 2 judge does the opposite of the
                         request · 3 sentence doubled, plea thrown out, sudden release
     clear_outcome       0 reset (no outcome) · 1 outcome mentioned · 2 outcome shown ·
                         3 outcome shown + reaction on camera
     hook_strength       0 no standalone line · 1 a line that needs context ·
                         2 strong line, short context · 3 a line that works alone in 10 s
     (Category priority is added by the script. Never write a total.)
  "skip": {"child_victim": false, "child_sexual": false, "graphic_injury_main": false}
     true when the case is about a child victim / child sexual content (child,
     minor, toddler, niece, nephew, diaper, "under 14", indecency, sexual assault
     of a child) or a graphic injury is the main story. The script never makes a
     video of these (limited ads).
  "facing": the MAX SENTENCE line for the case card, e.g. "Up to 10 years" or
     "Probation revocation" - only what the court said.
  "charge": plain English, one line (case card line 1).

V11-2 VOICE (one AI voice for the whole channel). The voice EXPLAINS, it never retells
what the viewer can hear. Facts only from the transcript and the record read aloud;
never invent names, charges, numbers or outcomes. Present tense, short sentences, no
jokes, no slang, no swearing, no opinion about guilt beyond what the court said. NEVER
reveal the outcome before the outcome plays.
  "vo1"  = the SETUP of the first case, 35-45 words, read over the case card:
           "[Defendant type] stands before {JUDGE_NAME} on [charge]. [Key fact: prior
           record / violations / what happened]. [What is at stake: up to N years /
           probation on the line]. Watch what happens when [tension point]."
           (The setup may name the judge as "{JUDGE_NAME}". Nothing else names the judge.)
  "bridges" (only when a video has 2+ cases): {"after_case_id": X, "text": ...} = the
           SETUP of the NEXT case, same 35-45 word template.
  "explainers": [{"tc": "H:MM:SS", "text": "20-35 words"}] - optional, ONLY at a context
           gap or a time jump inside a case (a recess cut, the judge leaving the record,
           a long reading the viewer cannot follow). "Here's what you need to know: [one
           missing fact]. [Why it matters to this hearing]." At least 5 minutes apart,
           each <= 18 s. Never over someone speaking - pick a pause.
  "vo_final" = the OUTRO, 20-30 words, <= 15 s: "[One-line takeaway]. If you want to see
           what happens when [related situation], watch this next." No subscribe ask in
           the voice (the end screen asks). No quiz needed.

V11-3 ON-SCREEN TEXT (all from the transcript, never invented):
  "callouts": [{"tc": "H:MM:SS", "text": "3-7 words", "accent": "ONE word of text"}]
     The ACTUAL words said at that moment, trimmed to 3-7 words, keeping the verb and
     the number ("Judge: I am not accepting this plea" -> "NOT ACCEPTING THIS PLEA").
     Pick lines with refusal / sentence words, a number of years / violations / days,
     a judge's direct question to the defendant, a raised voice, an insult. accent = the
     number or the refusal word. At least one per 5 minutes of case time, at least 8 s
     apart, at most 3 per minute in heated parts. The tc is where the line starts.
  "overlays" (context overlays): [{"tc","kind":"fact","text":"4-8 words","dur":4.5,
     "evidence":"<=12-word verbatim quote"}] - a FACT, not a quote: "4TH TIME ON
     PROBATION" · "FACING UP TO 10 YEARS" · "3RD DWI IN 5 YEARS". About one per 5
     minutes of case time, only facts said in court AT OR BEFORE tc. No fact -> skip
     that slot.
  "trims": optional [{"in","out","summary":"4-8 word fact"}] - a long condition reading
     or record recital after its FIRST sentence; the script cuts it and shows the
     summary. Never inside the outcome line.
  "moments": optional, up to 8 [{"tc","kind": "outburst|crying|shouting|smirk|
     praying_hands|walk_out|outcome"}] - where the picture should push in and where
     the thumbnail frame can come from.
  hook.headline = the callout on the hook's main line (3-7 words, words said).

V11-4 HOOK: 10-15 s, the 1-2 lines that work alone (a judge line with years or a refusal
  word, a defendant outburst, a line with a subject and a consequence, short), and it
  ENDS BEFORE THE OUTCOME (before ruling_tc; never the words of the final sentence).
  The script scores the transcript the same way and may pick a better window.

V11-5 THUMBNAIL: "thumbnail": {"window_in","window_out" (3 s, inside the hook or the
  outcome window, on the DEFENDANT's strongest expression), "text": 3-4 words, ONE
  line, "gold_word": the one yellow word, "placement": "top", "pointer": "arrow" |
  "circle", "judge_face": true only for harsh_sentence}. Text formula by category:
     harsh_sentence     [N] YEARS + one word ("[N] YEARS INSTEAD")
     attitude_outburst  the behaviour as a question or 2-word label ("STILL SMIRKING?",
                        "HE ARGUED")
     probation_dwi      the count ("[N] PROBATIONS", "[N] DWIs")
     jail_treatment     days or months + state ("[N] MONTHS WAITING")
     caught_lying       the proof ("THE FILE SAYS")
     family_emotional   who + emotion ("MOTHER BREAKS DOWN!")
  Never: profanity (even starred), children, injuries, blood, weapons, a 2-line quote,
  more than 4 words.

V11-6 NO stock footage, news clips, AI video, emoji. The quiz is not used in this style
  (send "quiz": null).
