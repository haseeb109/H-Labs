"""The 'brain' step = Master Prompt v9 run by Claude. Script-computed Pass 1/2 are injected so nothing is missed,
and every reply is validated; failures go back to the model (up to max_repair_rounds)."""
import json
import time
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import v11 as V11
from . import validate as VAL
from .config import api_key, style_path
from .timeutil import fmt_tc

ROOT = Path(__file__).resolve().parent.parent
# ---------------------------------------------------------------- usage + cost ledger
# USD per 1M tokens: (input, output, cache_write_5m, cache_read). Source: platform.claude.com/docs/en/about-claude/pricing
# (checked 2026-10-25). Override or add models in config.json -> "prices": {"model-id": [in, out, cw, cr]}.
PRICES = {
    "claude-sonnet-5-5": (2.0, 10.0, 2.5, 0.10),
    "claude-sonnet-4-6": (3.0, 15.0, 3.75, 0.30),
    "claude-sonnet-4-5": (3.0, 15.0, 3.75, 0.30),
    "claude-opus-5-5":   (4.0, 20.0, 5.0, 0.20),
    "claude-haiku-4-5":  (1.0, 5.0, 1.25, 0.10),
    # thehive.ai/pricing (checked 2026-10-25); no separate cache-write price
    "deepseek-ai/deepseek-v4.1-flash-1017": (0.10, 0.35, 0.10, 0.003),
    # api-docs.deepseek.com/quick_start/pricing, PEAK rate (off-peak is half; checked 2026-10-25)
    "deepseek-flash": (0.30, 1.20, 0.30, 0.006),
}
USAGE = []      # one dict per API call: model, label, input, output, cache_write, cache_read, cost


def _price(model, cfg):
    p = (cfg or {}).get("prices", {}).get(model) or PRICES.get(model)
    return tuple(p) if p else None


def record_usage(cfg, model, u, label=""):
    """u = {"input", "output", "cache_write", "cache_read"} token counts for one call."""
    row = {"model": model, "label": label or cfg.get("_usage_label", ""), **{k: int(u.get(k) or 0) for k in
           ("input", "output", "cache_write", "cache_read")}}
    p = _price(model, cfg)
    row["cost"] = None if not p else round((row["input"] * p[0] + row["output"] * p[1] + row["cache_write"] * p[2]
                                            + row["cache_read"] * p[3]) / 1e6, 4)
    USAGE.append(row)
    return row


def usage_summary():
    """-> (lines, totals dict) for run_report / console."""
    if not USAGE:
        return ["BRAIN USAGE: no API calls this run"], {}
    t = {k: sum(r[k] for r in USAGE) for k in ("input", "output", "cache_write", "cache_read")}
    known = [r["cost"] for r in USAGE if r["cost"] is not None]
    t["cost"] = round(sum(known), 4) if known else None
    t["calls"] = len(USAGE)
    lines = [f"BRAIN USAGE ({t['calls']} calls)",
             f"  tokens  input {t['input']:,} · cache write {t['cache_write']:,} · cache read {t['cache_read']:,} · output {t['output']:,}",
             f"  cost    ${t['cost']:.2f}" + ("" if len(known) == len(USAGE) else "  (some calls have no price - add config.json 'prices')")
             if t["cost"] is not None else "  cost    unknown (no price for this model - add config.json 'prices')"]
    for r in USAGE:
        c = f"${r['cost']:.3f}" if r["cost"] is not None else "?"
        lines.append(f"    {r['label'] or '-':<22} {r['model']:<20} in {r['input']:>7,}  cw {r['cache_write']:>7,}  "
                     f"cr {r['cache_read']:>7,}  out {r['output']:>6,}  {c}")
    return lines, t


def save_usage(path):
    lines, t = usage_summary()
    try:
        Path(path).write_text(json.dumps({"totals": t, "calls": USAGE}, indent=2), encoding="utf-8")
    except OSError as e:                      # the usage lines are still printed; only the json copy is missing
        print(f"  usage.json skipped: {e}", flush=True)
    return lines


SYSTEM = ("You are the UMF Case Build engine. You follow the CASE BUILD ORDER v9.0 exactly and answer ONLY with the "
          "requested JSON. Timecodes come from the transcript - never invent them.")


def carried_text(items):
    if not items:
        return "none"
    return "; ".join(f"{c['name']} · {c.get('source_file', '?')} · {c['in']}-{c['out']}" for c in items)


OVERRIDES = """
\u2550\u2550\u2550 OWNER OVERRIDES v9.1 (these WIN over any number below) \u2550\u2550\u2550
\u00b7 VIDEO LENGTH: every video is {rmin}\u2013{rmax} minutes (cases + hook + intro; the VO/cards add about two more minutes, so
  aim at the lower half of the band). Where Rule 4 says 20:00-40:00 or "never pad past 40:00", read {rmin}\u2013{rmax}.
\u00b7 MANY VIDEOS PER STREAM: the owner wants as many {rmin}\u2013{rmax} min videos as the stream can honestly fill. After building
  the first, keep building (Rule 4 "open a second video") until the remaining usable minutes cannot reach {rmin}.
\u00b7 INTERESTING FIRST: inside each video put the most interesting case first (judge challenging someone, a number that lands,
  an emotional break, a surprising ruling). It earns the title, the thumbnail and the hook.
\u00b7 HOOK = a TEASER: {hmin}\u2013{hmax} seconds, taken from the most important moment of the FIRST case, inside the back
  60% of its range. It plays at 0:00 labelled COMING UP. Rule 5 content rules still apply.
\u00b7 YIELD: on a plea-heavy docket the surgical IN point can leave cases too short to fill a second video. In that situation
  (and only then) start a case at the plea terms / charge explanation instead of the sentencing statement, never earlier than
  that - not the roll call, oath or discovery questions - and say so in working_note.
\u00b7 CASE START (LOCKED): every case's IN is the moment the judge calls it - "calling CR2469", "court is calling 2024 CR...",
  any case number starting with CR - NOT the plea terms or later. Put the call-out second in cause_no. Only a jury trial that is
  already under way (witness on the stand, no call-out in this stream) may set "resume": true and start at its best opening.
  This beats the YIELD rule below.
\u00b7 TRIAL TALES LOCKED STYLE (owner's own video, now the template for every output): hook teaser then the channel gavel
  intro, then Case 1 straight away (no VO-1 card; still write vo1 but it is not used). After every case except the last comes
  ONE AI recap clip = the "bridge" text: 35-40 words, 2+ sentences, reads in 13-16 s, never above 18 s. The closing "vo_final"
  is read as 2 short sentence-aligned clips, 45-70 words in total, EVERY sentence under 35 words. Every AI-voice clip must
  stay <= 18 seconds. The hook object needs a "headline": 3-9 words, no trailing period, a punchy bottom caption that is true to
  what the clip shows (e.g. "She Blamed Her Lawyer for Bad Advice").
\u00b7 Tags/channel: the channel is {channel}; the courts and judges are whatever the transcript shows.
"""


def examples_on(cfg):
    """Gold examples (prompts/shared/example_pass_*.md, cut from Claude's validated replies) help cheaper
    models hit the schema and depth. "auto" = on for every brain except anthropic; true/false forces it."""
    v = (cfg or {}).get("prompt_examples", "auto")
    if v == "auto":
        return (cfg or {}).get("brain", "anthropic") not in ("anthropic", "mock")
    return bool(v)


def _shared(name, cfg):
    """A v10 prompt module from prompts/shared/ (ROOT-level, shared by every style pack). A style pack may replace one with its
    own file (style.json "prompt_modules": {"titles_core.md": "prompts/..."}; "" = the module is left out)."""
    over = (cfg or {}).get("_prompt_modules") or {}
    if name in over:
        if not over[name]:
            return ""
        from .config import style_path as _sp
        q = _sp(cfg, over[name])
        return q.read_text(encoding="utf-8") if q.exists() else ""
    p = ROOT / "prompts" / "shared" / name
    return p.read_text(encoding="utf-8") if p.exists() else ""


def build_prompt(plan_inputs, scan_text, lines, carried, cfg=None):
    cfg = cfg or {}
    master = style_path(cfg, cfg.get("_prompt_master", "prompts/master_v9.md")).read_text(encoding="utf-8")
    addendum = style_path(cfg, cfg.get("_prompt_addendum", "prompts/json_addendum.md")).read_text(encoding="utf-8")
    # v10 module chain: schema + boundary rules always; mode_all only in mode "all";
    # titles + overlays when title_system v10 is on. Placeholders filled by the script.
    judge = plan_inputs.get("judge_name") or cfg.get("judge_name", "Judge Boyd")
    fill10 = {"{JUDGE_NAME}": judge, "{CHANNEL}": plan_inputs.get("channel_name", cfg.get("channel_name", "")),
              "{MIN_CASE}": fmt_tc(float(cfg.get("min_case_minutes", 8.0)) * 60, False)}
    mods = [_shared("schema_v10.md", cfg), _shared("boundary_rules.md", cfg)]
    if cfg.get("mode") == "all":
        mods.append(_shared("mode_all.md", cfg))
        if cfg.get("_asis"):                              # as-is re-edit: the whole video is ONE case
            mods.append(_shared("mode_asis.md", cfg))
    if cfg.get("_cases_only") and examples_on(cfg):
        mods.append(_shared("example_pass_a.md", cfg))
    # titles/overlays modules only when the run will actually package videos (Pass B) - Pass A stays lean
    if cfg.get("title_system", "v10") == "v10" and not cfg.get("_cases_only"):
        mods.append(_shared("titles_core.md", cfg))
        tr = cfg.get("_title_rules")
        mods.append(style_path(cfg, tr).read_text(encoding="utf-8") if tr else "")
        mods.append(_shared("overlays.md", cfg))
    idx = master.rfind(" TRANSCRIPT")
    head = master
    if idx > 0:
        cut = master.rfind("\u2550" * 20, 0, idx)
        head = master[:cut] if cut > 0 else master
    ov = OVERRIDES.format(rmin=int(cfg.get("runtime_min", 1200) // 60), rmax=int(cfg.get("runtime_max", 1800) // 60),
                          hmin=int(cfg.get("hook_min", 10)), hmax=int(cfg.get("hook_max", 15)),
                          channel=plan_inputs["channel_name"])
    from . import judges as _J
    ov += _J.prompt_rule(cfg)                             # this court's own call-out (LOCKED per judge)
    if cfg.get("_prompt_extra"):
        ov += style_path(cfg, cfg["_prompt_extra"]).read_text(encoding="utf-8")
    fill = {"{{SOURCE_FILE}}": plan_inputs["source_file"], "{{STREAM_LENGTH}}": plan_inputs["stream_length"],
            "{{CARRIED}}": carried_text(carried), "{{CHANNEL_NAME}}": plan_inputs["channel_name"]}
    for k, v in fill.items():
        head = head.replace(k, v)
        addendum = addendum.replace(k, v)
    v10 = ""
    for m in mods:
        if m:
            for k, v in fill10.items():
                m = m.replace(k, v)
            v10 += "\n\n" + m
    bev = cfg.get("_boundary_evidence")
    if bev:
        v10 += "\n\n" + "═" * 64 + "\n BOUNDARY EVIDENCE (script-computed, trust these timecodes)\n" + "═" * 64 + "\n" + bev
    bar = "\u2550" * 64
    return (head + ov + addendum + v10 + "\n" + bar + "\n SCRIPT-COMPUTED SCAN (trust these timecodes)\n" + bar + "\n"
            + scan_text + "\n\n" + bar + "\n TRANSCRIPT  ([H:MM:SS] = stream clock)\n" + bar + "\n"
            + "\n".join(lines) + "\n\nNow output the single JSON object.")


def _stream_anthropic(messages, cfg, on_text=None):
    key = api_key("ANTHROPIC_API_KEY", "anthropic.env")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY missing. Put it in ~/.config/umf/anthropic.env as ANTHROPIC_API_KEY=... "
                           "or use --brain manual (paste the prompt into Claude, save the JSON reply, pass --plan).")
    req_body = {"model": cfg["model"], "max_tokens": int(cfg["max_tokens"]), "system": SYSTEM,
                "messages": messages, "stream": True}
    if cfg.get("disable_thinking", False):
        # Off by default: the run of 2026-10-25 with "between_tools" spent all 32k output tokens and streamed
        # zero text (x3 calls, $1.08). Runs without a thinking param (adaptive) returned full JSON plans.
        req_body["thinking"] = {"type": "between_tools"}
    if cfg.get("effort"):
        req_body["output_config"] = {"effort": cfg["effort"]}
    if _temperature_ok(cfg["model"], cfg):
        req_body["temperature"] = 0.3
    if cfg.get("prompt_cache", True):
        # automatic prompt caching: the long prompt is written once, repair rounds re-read it at ~5% of the price
        req_body["cache_control"] = {"type": "ephemeral"}
    body = json.dumps(req_body).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    out = []
    u = {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0}
    stop_reason = None
    try:
        with urllib.request.urlopen(req, timeout=1800) as r:
            for raw in r:
                line = raw.decode("utf-8", "ignore").strip()
                if not line.startswith("data:"):
                    continue
                try:
                    ev = json.loads(line[5:].strip())
                except ValueError:                 # keep-alive / partial SSE line: not an event
                    continue
                typ = ev.get("type")
                if typ == "content_block_delta" and ev["delta"].get("type") == "text_delta":
                    out.append(ev["delta"]["text"])
                    if on_text:
                        on_text(len(out))
                elif typ == "message_start":
                    mu = (ev.get("message") or {}).get("usage") or {}
                    u["input"] = mu.get("input_tokens", 0)
                    u["cache_write"] = mu.get("cache_creation_input_tokens", 0) or 0
                    u["cache_read"] = mu.get("cache_read_input_tokens", 0) or 0
                    u["output"] = mu.get("output_tokens", 0) or 0
                elif typ == "message_delta":
                    stop_reason = (ev.get("delta") or {}).get("stop_reason") or stop_reason
                    du = ev.get("usage") or {}
                    if du.get("output_tokens") is not None:
                        u["output"] = du["output_tokens"]
                    for k_api, k in (("input_tokens", "input"), ("cache_creation_input_tokens", "cache_write"),
                                     ("cache_read_input_tokens", "cache_read")):
                        if du.get(k_api):
                            u[k] = du[k_api]
                elif typ == "error":
                    raise RuntimeError(_friendly_api_error(ev))
    except urllib.error.HTTPError as e:
        try:
            ev = json.loads(e.read().decode("utf-8", "ignore"))
        except (ValueError, OSError):              # an HTML error page / a closed socket: keep the HTTP status as the message
            ev = {"error": {"message": str(e)}}
        msg = ((ev.get("error") or {}).get("message") or "").lower()
        if "temperature" in msg and "temperature" in req_body:      # newer models reject sampling params: retry once
            _NO_TEMP.add(cfg["model"])
            return _stream_anthropic(messages, cfg, on_text)
        raise RuntimeError(_friendly_api_error(ev)) from None
    finally:
        if any(u.values()):
            record_usage(cfg, cfg["model"], u)
    return _check_reply("".join(out), stop_reason, u.get("output", 0), cfg)


class BrainStop(RuntimeError):
    """A reply that a repair round cannot fix (empty, cut off, refused). Retrying would only spend money again,
    so the run stops. `.text` holds whatever partial text arrived, so callers can still save it."""

    def __init__(self, msg, text=""):
        super().__init__(msg)
        self.text = text


def _check_reply(text, stop_reason, out_tokens, cfg):
    model = cfg.get("model")
    if stop_reason == "refusal":
        raise BrainStop(f"{model} declined this request (stop_reason=refusal) - not retrying. "
                        "Try --brain deepseek / --brain manual.", text)
    if not text.strip():
        raise BrainStop(f"{model} returned NO text ({out_tokens:,} output tokens, stop_reason={stop_reason}) - "
                        "stopped instead of paying for the same call again. If config 'disable_thinking' is true, "
                        "set it to false and rerun.", text)
    if stop_reason == "max_tokens":
        raise BrainStop(f"{model} hit max_tokens ({cfg.get('max_tokens')}) before finishing the JSON - raise "
                        "'max_tokens' in config.json and rerun (the partial reply was saved).", text)
    return text


def stream_and_save(messages, cfg, save_path=None, on_text=None):
    """_stream_any + always write the reply (even a partial one) to save_path before any error goes up."""
    try:
        txt = _stream_any(messages, cfg, on_text)
    except BrainStop as e:
        if save_path:
            Path(save_path).write_text(e.text, encoding="utf-8")
        raise
    if save_path:
        Path(save_path).write_text(txt, encoding="utf-8")
    return txt


_NO_TEMP = set()
_NO_TEMP_PREFIXES = ("claude-sonnet-5", "claude-opus-5", "claude-haiku-5", "claude-fable", "claude-mythos")


def _temperature_ok(model, cfg):
    """Claude 5.x models reject `temperature` ("deprecated for this model"); older ones accept it."""
    if cfg.get("send_temperature") is not None:
        return bool(cfg["send_temperature"])
    return model not in _NO_TEMP and not str(model).startswith(_NO_TEMP_PREFIXES)


def _friendly_api_error(ev):
    msg = ((ev or {}).get("error") or {}).get("message") or str(ev)
    low = msg.lower()
    if "credit balance" in low or "billing" in low:
        return ("Anthropic credit khatam (credit balance too low). Top up at console.anthropic.com -> Plans & Billing, "
                "or rerun with --brain deepseek / --brain manual. Saved prompts and replies are in work/<stream id>/.")
    if "overloaded" in low or "rate" in low:
        return f"Anthropic is busy or rate-limited - wait a minute and rerun ({msg})"
    if "model" in low and ("not found" in low or "invalid" in low):
        return f"Model id not accepted: {msg} - check config 'model' / provider_models"
    return f"API error: {msg}"


# Provider registry. deepseek/openai speak the OpenAI chat-completions dialect; anthropic has its own.
PROVIDERS = {
    "anthropic": {"key_env": "ANTHROPIC_API_KEY", "model": "claude-sonnet-5-5",
                  "base_url": "https://api.anthropic.com/v1/messages", "env_file": "anthropic.env"},
    "deepseek": {"key_env": "DEEPSEEK_API_KEY", "model": "deepseek-flash", "json_mode": True, "max_tokens": 64000,
                 "base_url": "https://api.deepseek.com/chat/completions", "env_file": "deepseek.env"},
    "openai": {"key_env": "OPENAI_API_KEY", "model": "gpt-4o",
               "base_url": "https://api.openai.com/v1/chat/completions", "env_file": "openai.env"},
    # DeepSeek V4.1 Flash resold by Hive (docs.thehive.ai/docs/chat-completions-openai-compatible-llms).
    # Smoke-tested 2026-10-25: max_tokens 64000, temperature, stream_options and json_object are accepted;
    # the model always thinks (reasoning_content deltas), "thinking": disabled is ignored.
    "hive": {"key_env": "HIVE_API_KEY", "model": "deepseek-ai/deepseek-v4.1-flash-1017", "json_mode": True,
             "max_tokens": 64000, "base_url": "https://api-cdn.thehive.ai/api/v3/chat/completions",
             "env_file": "hive.env"},
}

# params a provider may reject; dropped one at a time (and remembered) when the API answers 400 about them
_OPTIONAL_PARAMS = ("response_format", "temperature", "stream_options")
_DROPPED = {}


def cfg_for(cfg, provider):
    """Config copy for one provider: brain + its model + its max_tokens. config "provider_models" wins over
    the registry default, so an owner override in config.json still applies."""
    prov = PROVIDERS.get(provider, {})
    model = (cfg.get("provider_models") or {}).get(provider) or prov.get("model") or cfg.get("model")
    mt = (cfg.get("provider_max_tokens") or {}).get(provider) or prov.get("max_tokens") or cfg.get("max_tokens")
    return dict(cfg, brain=provider, model=model, max_tokens=mt)


def _stream_openai_compat(messages, cfg, on_text=None, _attempt=0):
    """Streaming chat-completions for Hive / DeepSeek / OpenAI (same SSE dialect)."""
    import time
    prov = PROVIDERS[cfg["brain"]]
    key = api_key(prov["key_env"], prov["env_file"])
    if not key:
        raise RuntimeError(f"{prov['key_env']} missing. Put it in ~/.config/umf/{prov['env_file']} as "
                           f"{prov['key_env']}=... or use --brain manual / --brain mock.")
    msgs = [{"role": "system", "content": SYSTEM}] + messages
    req_body = {"model": cfg["model"], "messages": msgs, "stream": True, "temperature": 0.3,
                "max_tokens": int(cfg["max_tokens"]), "stream_options": {"include_usage": True}}
    if prov.get("json_mode") and cfg.get("json_mode", True):
        req_body["response_format"] = {"type": "json_object"}
    for p in _DROPPED.get(cfg["brain"], set()):
        req_body.pop(p, None)
    req = urllib.request.Request(prov["base_url"], data=json.dumps(req_body).encode(), headers={
        "Authorization": f"Bearer {key}", "content-type": "application/json"})
    out = []
    usage = None
    finish = None
    try:
        with urllib.request.urlopen(req, timeout=1800) as r:
            for raw in r:
                line = raw.decode("utf-8", "ignore").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    ev = json.loads(payload)
                except ValueError:                 # keep-alive / partial SSE line: not an event
                    continue
                if ev.get("usage"):
                    usage = ev["usage"]           # some providers repeat it per chunk: keep the last, record once
                for ch in ev.get("choices", []) or []:
                    delta = ch.get("delta", {}) or {}
                    piece = delta.get("content")
                    if piece:
                        out.append(piece)
                        if on_text:
                            on_text(len(out))
                    finish = ch.get("finish_reason") or finish
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "ignore")[:400]
        if e.code == 400:
            bad = next((p for p in _OPTIONAL_PARAMS if p in req_body and p.split("_")[0] in msg.lower()), None)
            if bad:
                _DROPPED.setdefault(cfg["brain"], set()).add(bad)
                return _stream_openai_compat(messages, cfg, on_text, _attempt)
        if e.code == 429 and _attempt < 4:            # rate limit (Hive default 5 req/s): back off and retry
            time.sleep(5 * (2 ** _attempt))
            return _stream_openai_compat(messages, cfg, on_text, _attempt + 1)
        if e.code in (402, 405) or "balance" in msg.lower():
            raise RuntimeError(f"{cfg['brain']}: account out of balance - top up the {cfg['brain']} credit and "
                               f"rerun ({msg})") from None
        raise RuntimeError(f"{cfg['brain']} API error HTTP {e.code}: {msg}") from None
    finally:
        if usage:
            cached = ((usage.get("prompt_tokens_details") or {}).get("cached_tokens")
                      or usage.get("prompt_cache_hit_tokens") or 0)
            record_usage(cfg, cfg["model"], {"input": (usage.get("prompt_tokens") or 0) - cached,
                                             "cache_read": cached, "output": usage.get("completion_tokens") or 0})
    if finish == "length":
        raise BrainStop(f"{cfg['model']} hit max_tokens ({cfg['max_tokens']}) before finishing the JSON - raise "
                        "max_tokens and rerun (the partial reply was saved).", "".join(out))
    return _check_reply("".join(out), finish, (usage or {}).get("completion_tokens", 0), cfg)


def _stream_mock(messages, cfg, on_text=None):
    """Offline test provider: pops cfg['_mock_queue'] (per-pass reply files), then cfg['mock_reply_file'],
    else echoes the last user text. Zero network."""
    q = cfg.get("_mock_queue")
    if q:
        return Path(q.pop(0)).read_text(encoding="utf-8")
    f = cfg.get("mock_reply_file")
    if f:
        return Path(f).read_text(encoding="utf-8")
    return messages[-1]["content"]


def _stream_any(messages, cfg, on_text=None):
    brain = cfg.get("brain", "anthropic")
    if brain == "anthropic":
        return _stream_anthropic(messages, cfg, on_text)
    if brain in ("hive", "deepseek", "openai"):
        return _stream_openai_compat(messages, cfg, on_text)
    if brain == "mock":
        return _stream_mock(messages, cfg, on_text)
    raise RuntimeError(f"unknown brain provider: {brain}")


def extract_json(text):
    m = re.search(r"```json\s*(\{.*\})\s*```", text, re.S)
    s = m.group(1) if m else text[text.find("{"): text.rfind("}") + 1]
    return json.loads(s)


STUB_CHARS, STUB_RETRIES, STUB_WAIT_S = 200, 2, 5     # a reply this short is no plan: asked again, at most twice per plan


def _is_stub(txt):
    """An (almost) empty reply: short AND no JSON object with something in it ('{"note": ..}' is a real reply: repair)."""
    t = (txt or "").strip()
    if len(t) >= STUB_CHARS:
        return False
    try:
        return not extract_json(t)
    except ValueError:
        return True


def make_plan(prompt, stream_len, segs, cfg, ui=print, save_dir=None, tag=""):
    msgs = [{"role": "user", "content": prompt}]
    plan, errs, warns = None, [], []
    best = None                                   # the best real plan of all rounds (a later round can be a stub)
    rounds, rnd, stubs = int(cfg["max_repair_rounds"]) + 1, 0, 0
    while rnd < rounds:
        rnd += 1
        ui(f"  asking {cfg.get('brain', 'anthropic')} ({cfg['model']}) round {rnd}...")
        cfg["_usage_label"] = f"plan {tag}r{rnd}"
        txt = stream_and_save(msgs, cfg, Path(save_dir) / f"brain_reply_{tag}{rnd}.txt" if save_dir else None,
                              on_text=lambda n: n % 400 == 0 and ui(f"    ...{n} chunks"))
        if _is_stub(txt) and stubs < STUB_RETRIES:
            # 2026-12-17 (report 14): deepseek flash answered round 1 AND the repair round with ~8 tokens - the plan never got
            # its one repair. An empty / stub reply is asked again and does not use up a round.
            stubs += 1
            rounds += 1
            ui(f"  the brain sent an empty reply ({len((txt or '').strip())} characters) - asking again ({stubs}/{STUB_RETRIES})")
            time.sleep(STUB_WAIT_S)
            continue
        try:
            plan = extract_json(txt)
        except ValueError as e:                    # repair round: the brain gets its own reply back with the reason
            errs = [f"your reply was not valid JSON ({e}). Reply with ONE complete JSON object only."]
            msgs = [msgs[0], {"role": "assistant", "content": txt}, {"role": "user", "content": errs[0]}]
            continue
        if not isinstance(plan, dict) or not isinstance(plan.get("cases"), list) or not isinstance(plan.get("videos"), list):
            # 2026-11-28: Hive answered in 3 s with a small object without "cases"; the run then crashed (KeyError 'cases')
            errs = ['your reply has no "cases" / "videos" list - reply with the COMPLETE plan JSON (cases, videos, gaps), nothing else']
            msgs = [msgs[0], {"role": "assistant", "content": txt}, {"role": "user", "content": errs[0]}]
            plan = None
            continue
        bad = [k for k in ("cases", "videos") if any(not isinstance(x, dict) for x in plan[k])]
        if bad:
            # 2026-12-15 (report 13): deepseek flash gave "cases": [1, 2, ...] (ids, not objects) - validator crashed
            # ('int' object has no attribute 'get'); send it back like any other bad shape
            errs = [f'every item of {" / ".join(bad)} must be a full JSON object (id, name, in, out, ...), not a number or text '
                    '- reply with the COMPLETE plan JSON']
            msgs = [msgs[0], {"role": "assistant", "content": txt}, {"role": "user", "content": errs[0]}]
            plan = None
            continue
        for n in VAL.autofix(plan, segs, cfg):
            ui(f"  fixed by the script: {n}")
        errs, warns = VAL.validate(plan, stream_len, segs, cfg)
        if not errs:
            return plan, [], warns
        if best is None or len(errs) <= len(best[1]):
            best = (plan, errs, warns)
        ui(f"  validator: {len(errs)} problem(s) -> sending back")
        fix = ("The validator rejected this plan. Fix EVERY item and return the COMPLETE corrected JSON (same schema):\n- "
               + "\n- ".join(errs[:40]))
        # audit 2026-12-05: only the LAST plan goes back (the conversation grew by a full plan every round and a 3 h docket ran
        # past the model's context), and it is the plan WITH the script's fixes, so the brain does not undo them
        msgs = [msgs[0], {"role": "assistant", "content": json.dumps(plan, ensure_ascii=False)}, {"role": "user", "content": fix}]
    if best and best[1] and V11.on(cfg):
        # v11: every round failed - mechanical last-resort repairs, then one more check (no extra brain call)
        lp = json.loads(json.dumps(best[0]))
        notes = V11.last_resort(lp, segs, cfg)
        V11.classify_holes(lp, stream_len, notes)
        e2, w2 = VAL.validate(lp, stream_len, segs, cfg)
        for n in notes:
            ui(f"  fixed by the script (last resort): {n}")
        if len(e2) < len(best[1]):
            best = (lp, e2, w2)
    if best:
        return best
    return plan, errs or ["the brain gave no plan"], warns
