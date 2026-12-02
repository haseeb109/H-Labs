════════════════════════════════════════════════════════════════
 STYLE: LEGAL BREAKDOWN OF ONE CASE  (add "doc": {...} INSIDE the "video" object)
════════════════════════════════════════════════════════════════
One case, explained like a calm legal analyst: the narrator (female, measured, objective) tells the background, then the
hearing plays in long stretches, and every 3-5 minutes the footage freezes while she explains the law, the strategy or
what just happened. Never invent: every fact must be in the transcript. Timecodes are H:MM:SS of the stream, inside this case.

FIRST the normal video fields - REQUIRED: hook (in/out inside the back 60% of the case), vo1.text (25-35 words),
vo_final.text (45-70 words: the outcome, what it means legally, ends with a question to the viewer), titles, thumbnail,
description, chapters, tags, quiz.

THEN "doc":
"doc": {
  "background": [                               // 5-8 beats, told in order, 1-2 sentences each (8-25 words), plain English
    {"text": "On May 11th, Daryl Cole was charged with felony theft.", "visual": "date", "value": "May 11th, 2026"},
    {"text": "Officer John Methini was the first to arrive.", "visual": "person", "value": "John Methini",
     "role": "ARRESTING OFFICER", "tc": "H:MM:SS"},           // tc = a moment where THIS person is on screen
    {"text": "The indictment lists one count of theft.", "visual": "doc"},          // shows the case document
    {"text": "Police say the stop began outside a hardware store.", "visual": "stock", "value": "police car, store front"}
  ],                                            // visual: date | person | doc | stock (value = 1-3 plain words for stock footage)
  "pauses": [                                   // one every 3-5 minutes of hearing, never in the first 30 s or last 20 s
    {"tc": "H:MM:SS", "text": "2-4 sentences, 35-70 words: what just happened and the law behind it (name the rule or the
     landmark case only if it is common knowledge, e.g. Miranda v. Arizona), said calmly.", "key": "3-8 word takeaway"}
  ],
  "case_doc": { ... value + evidence quotes as in the normal case document: defendant, charges, bond, plea, result, sentence },
  "chapters": [ {"at": "H:MM:SS", "title": "THE MOTION"} ]     // 3-6 chapter starts inside the case, 1-3 word titles
}
Legal-safe wording: "police say", "prosecutors claim", "the court heard". The judge is "the judge" in narration.
