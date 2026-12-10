════════════════════════════════════════════════════════════════
 PASS B — EXACT SHAPE OF THE "video" OBJECT (Trial Tales v11; machine-checked)
════════════════════════════════════════════════════════════════
Times are STREAM clock "H:MM:SS". Use these field names exactly.

{"video": {
  "case_ids": [<the case ids of this video, in play order>],
  "hook": {"in": "H:MM:SS", "out": "H:MM:SS",          // 10-15 s, ENDS BEFORE the outcome
           "spoken": "full spoken text of the clip",
           "headline": "3-7 words said in the clip"},   // shown as the callout on the hook
  "vo1": {"text": "35-45 words - the setup of the first case (V11-2)"},
  "bridges": [ {"after_case_id": <id>, "text": "35-45 words - setup of the NEXT case"} ],   // [] for one case
  "explainers": [ {"tc": "H:MM:SS", "text": "20-35 words"} ],                          // optional
  "vo_final": {"text": "20-30 words: takeaway + 'watch this next'"},
  "quiz": null,
  "callouts": [ {"tc": "H:MM:SS", "text": "3-7 words said", "accent": "WORD"} ],
  "overlays": [ {"tc": "H:MM:SS", "kind": "fact", "text": "4-8 words", "dur": 4.5, "evidence": "..."} ],
  "trims": [ {"in": "H:MM:SS", "out": "H:MM:SS", "summary": "4-8 word fact"} ],       // optional
  "moments": [ {"tc": "H:MM:SS", "kind": "outburst|crying|shouting|smirk|praying_hands|walk_out|outcome"} ],
  "thumbnail": {"window_in": "H:MM:SS", "window_out": "H:MM:SS (3 s later)", "look_for": "expression",
                "text": "3-4 words", "gold_word": "ONE word from text", "placement": "top",
                "pointer": "arrow|circle", "judge_face": false},
  "titles": [ {"slot": 1, "pattern": "refuses", "text": "..."}, ... exactly 5 ],
  "description": {
    "first_line": "one line restating the title's question",
    "what_happens": "3-4 lines, no ruling",
    "pending_note": null,
    "search_question": "a real search question",
    "answer": "~100 words, not repeating the question as its first words",
    "related_question": "related-video question"
  },
  "chapters": [ {"tc": "H:MM:SS", "label": "story beat"} ],   // first tc = the first case's IN; none in the last 60 s
  "tags": ["12-15 case-specific tags"],
  "pinned_comment": "...",
  "community_post": "~40 words",
  "publish": {"slot": "9am ET"},                         // 9am ET | 1pm ET | 6pm ET
  "verdict_pending": false,
  "followup_owed": null
}}
Do NOT write "title", "backup_title", "rank", "primary" or "ctr_rank" - the script fills them.
