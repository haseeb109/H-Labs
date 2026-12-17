/* H Labs Studio front end - plain JS, no build step. Talks to tools/studio/server.py (same origin). */
"use strict";
const S = { view: "queue", snap: null, styles: [], judges: [], lib: null, sel: null, logFor: null, logText: [],
  nr: { text: "", probes: {}, style: "", judge: "auto", mode: "all", minCase: "8", voice: true, watermark: true, cleanup: true } };
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ICON = {
  play: '<svg aria-hidden="true" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>',
  folder: '<svg aria-hidden="true" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M3 7h6l2 2h10v10H3z"/></svg>',
};
const MODES = { "30": "30 min videos", "60": "1 hour videos", all: "One video per case", clips: "Clips + editor guide", asis: "As-is re-edit", download: "Download only", index: "Index cases (library)", dossier: "Dossier (one defendant, several hearings)" };
const STAGES = ["Download", "Transcript", "Plan", "Render", "Finish"];

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return r.json();
}
function toast(msg) { const t = $("toast"); t.textContent = msg; t.classList.add("on"); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("on"), 2400); }
async function copy(text) {
  try { await navigator.clipboard.writeText(text); }
  catch (e) { const a = document.createElement("textarea"); a.value = text; document.body.appendChild(a); a.select(); document.execCommand("copy"); a.remove(); }
  toast("Copied");
}
const hms = (s) => { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}:${String(x).padStart(2, "0")}`; };
const styleName = (id) => (S.styles.find((s) => s.id === id) || {}).name || id;
const isLink = (u) => /^https?:\/\//i.test(u);
const shortUrl = (u) => isLink(u) ? u.replace(/^https?:\/\/(www\.)?/, "").slice(0, 60) : (u.length > 60 ? "…" + u.slice(-59) : u);

/* ------------------------------------------------------------------ shell */
function route() {
  S.view = (location.hash || "#queue").slice(1) || "queue";
  document.querySelectorAll(".navlink").forEach((a) => a.classList.toggle("on", a.dataset.view === S.view));
  if (S.view === "library") loadLibrary(); else if (S.view === "cases") loadCases(); else if (S.view === "settings") loadSettings(); else if (S.view === "jsf") loadJsf(); else if (S.view === "sf") loadSf(); else render();
}
window.addEventListener("hashchange", route);

function renderSide() {
  const sn = S.snap; if (!sn) return;
  const waiting = sn.jobs.filter((j) => j.status === "queued" || j.status === "running").length;
  const c = $("navcount"); c.hidden = !waiting; c.textContent = waiting;
  const m = sn.machine || {};
  $("machinebox").innerHTML = `<b>${esc(m.machine || "This PC")}</b>` + (m.checking ? "<span>checking...</span>" :
    `<span>Encode · ${esc(m.encoder === "libx264" ? "CPU (x264)" : (m.encoder || "?").replace("h264_", "").toUpperCase())}</span>
     <span>Decode · ${esc(m.decode === "CPU" ? "CPU" : "GPU (" + m.decode + ")")}</span>
     <span>${m.version ? "Version " + esc(m.version) : ""}</span>
     ${S.ver && S.ver.check && S.ver.check.behind ? `<a href="#settings" class="updpill">⬆ ${S.ver.check.behind} update${S.ver.check.behind > 1 ? "s" : ""} - Settings</a>` : ""}`);
}

function render() {
  renderSide();
  if (S.view === "new") return renderNew();
  if (S.view === "library") return renderLibrary();
  if (S.view === "download") return renderDownload();
  if (S.view === "cases") return CL.data ? renderCases() : loadCases();
  if (S.view === "settings") return S.settings ? null : loadSettings();
  if (S.view === "jsf") return S.settings ? null : loadJsf();
  if (S.view === "sf") return SF.list ? null : loadSf();
  return renderQueue();
}

/* ------------------------------------------------------------------ queue */
function statusChip(j) {
  const map = { queued: ["", "Queued"], running: ["run", "Running"], done: ["ok", "Done"], partial: ["warn", `${(j.failed_videos || []).length || "Some"} video(s) failed`],
    failed: ["bad", "Failed"], stopped: ["", "Stopped"], nothing: ["warn", "Nothing to make"] };
  const [k, t] = map[j.status] || ["", j.status];
  return `<span class="chip ${k}">${esc(t)}</span>`;
}
function stepsHtml(j) {
  return `<ol class="steps">` + STAGES.map((name, i) => {
    const cur = j.stage_idx ?? 0;
    let cls = i < cur ? "done" : i === cur ? "now" : "todo", sub = i < cur ? "Done" : i === cur ? "" : "Waiting";
    let bar = i < cur ? "" : i === cur && j.pct != null ? `<i style="width:${Math.min(100, j.pct)}%"></i>` : i === cur ? `<i style="width:8%"></i>` : "";
    let label = name;
    if (i === 3 && j.videos_total) label = `Render · ${j.mode === "clips" ? "clip" : "video"} ${Math.max(1, j.video_now || 1)} of ${j.videos_total}${j.videos_resumed ? ` (${j.videos_resumed} reused from the stopped run)` : ""}`;
    if (i === cur) sub = (j.pct != null ? Math.round(j.pct) + "%" : "Working") + (j.eta ? ` · ~${esc(j.eta)} left` : "");
    return `<li class="${cls}"><div class="bar">${bar}</div><span style="font-weight:500">${esc(label)}</span><span class="small muted">${sub}</span></li>`;
  }).join("") + `</ol>`;
}
function runningCard(j) {
  const log = (j.log || []).slice(-6);
  return `<article class="card">
    <div style="display:flex;flex-wrap:wrap;gap:12px;align-items:flex-start">
      <div style="display:flex;flex-direction:column;gap:4px;min-width:0">
        <span class="eyebrow">RUNNING NOW</span>
        <h2 style="font-size:17px">${esc(j.title || shortUrl(j.url))}</h2>
        <span class="muted" style="font-size:13px">${j.stream_len ? hms(j.stream_len) + " stream · " : ""}${esc(styleName(j.style))} · ${esc(MODES[j.mode] || j.mode)}${j.note ? " · " + esc(j.note) : ""}${took(j) ? " · ⏱ running " + took(j) : ""}</span>
      </div>
      <div class="spacer actions">
        <button class="btn" onclick="togglePause()">${S.snap.paused ? "Resume queue" : "Pause after this stream"}</button>
        <button class="btn" onclick="openLog('${j.id}')">Full log</button>
        <button class="btn" onclick="copyLog('${j.id}')">Copy log</button>
        <button class="btn danger" onclick="stopRun()">Stop</button>
      </div>
    </div>
    ${stepsHtml(j)}
    <div class="logbox">${log.map((l, i) => `<div class="${i === log.length - 1 ? "last" : ""}">${esc(l)}</div>`).join("") || "Starting..."}</div>
  </article>`;
}
// how long a stream took (started -> ended, or -> now while it runs)
function took(j) {
  if (!j.started) return "";
  const t0 = Date.parse(j.started.replace(" ", "T")), t1 = j.ended ? Date.parse(j.ended.replace(" ", "T")) : Date.now();
  if (!(t1 > t0)) return "";
  const m = Math.round((t1 - t0) / 60000), h = Math.floor(m / 60);
  return h ? `${h}h ${String(m % 60).padStart(2, "0")}m` : `${m} min`;
}
function jobRow(j) {
  const sub = j.status === "failed" || j.status === "partial" || j.status === "nothing" ? `<div class="rowsub bad">${esc(j.error || "")}</div>`
    : `<div class="rowsub">${j.stream_len ? hms(j.stream_len) + " stream · " : ""}${esc(shortUrl(j.url))}${j.ended ? " · " + esc(j.ended.slice(5, 16)) : ""}</div>`;
  const tk = j.status !== "queued" ? took(j) : "";
  let act = "";
  if (j.status === "queued") act = `<button class="btn sm" aria-label="Move up" onclick="jobAct('${j.id}','up')">Up</button><button class="btn sm" aria-label="Move down" onclick="jobAct('${j.id}','down')">Down</button><button class="btn sm" onclick="jobAct('${j.id}','remove')">Remove</button>`;
  else if (j.status !== "running") {
    if (["failed", "partial", "nothing"].includes(j.status))
      act += j.reported ? `<a class="btn sm" href="${esc(j.reported)}" target="_blank" rel="noopener">Sent ✓</a>`
        : `<button class="btn sm" onclick="sendDev(['${j.id}'])">Send to developer</button>`;
    if (["failed", "partial", "stopped", "nothing"].includes(j.status))
      act += `<button class="btn sm accent" onclick="jobAct('${j.id}','retry')">${j.status === "partial" ? "Retry failed video" + ((j.failed_videos || []).length > 1 ? "s" : "") : "Retry"}</button>`;
    if (j.out_dir) act += `<button class="btn sm" onclick="openOut('${esc(j.out_dir.split(/[\\/]/).pop())}')">${ICON.folder}Open</button>`;
    if (j.events) act += `<button class="btn sm" title="${esc(j.events)}" onclick="openLog('${j.id}', true)">Events</button>`;
    act += `<button class="btn sm accent" onclick="copyLog('${j.id}')">Copy log</button><button class="btn sm" onclick="openLog('${j.id}')">Full log</button><button class="btn sm" onclick="jobAct('${j.id}','remove')">Clear</button>`;
  }
  return `<tr class="${j.status === "failed" || j.status === "partial" ? "failed" : ""}">
    <td><div class="rowtitle">${esc(j.title || shortUrl(j.url))}</div>${sub}</td>
    <td>${j.mode === "download" || j.mode === "index" ? "—" : esc(styleName(j.style))}${(j.options || {}).judge && j.options.judge !== "auto" ? `<div class="rowsub">${esc((S.judges.find((x) => x.id === j.options.judge) || { name: j.options.judge }).name)}</div>` : ""}</td><td>${esc(MODES[j.mode] || j.mode)}</td><td>${statusChip(j)}${tk ? `<div class="took">⏱ ${tk}</div>` : ""}</td>
    <td><span class="actions">${act}</span></td></tr>`;
}
function renderQueue() {
  const sn = S.snap; const v = $("view");
  if (!sn) { v.innerHTML = `<div class="empty">Loading...</div>`; return; }
  const run = sn.jobs.find((j) => j.status === "running");
  const waiting = sn.jobs.filter((j) => j.status === "queued");
  const finished = sn.jobs.filter((j) => !["queued", "running"].includes(j.status)).slice(-12).reverse();
  const st = sn.stats || {}, m = sn.machine || {};
  const bad = sn.jobs.filter((j) => j.status === "failed" || j.status === "partial").length;
  const free = m.free_gb || 0;
  v.innerHTML = `
  <header class="top"><h1>Queue</h1>${sn.paused ? '<span class="chip warn">Paused</span>' : ""}
    <div class="spacer actions">${sn.paused ? '<button class="btn" onclick="togglePause()">Resume queue</button>' : ""}
    <a class="btn primary" href="#new">${ICON.play}New run</a></div></header>
  <div class="content">
    <section class="col-main">
      ${S.logFor ? `<article class="card" id="logcard"><div style="display:flex;align-items:center;gap:8px"><h2>${S.logEv ? "Events" : "Log"}</h2><button class="btn sm spacer" onclick="copyLog(S.logFor, S.logEv)">Copy all</button><button class="btn sm" onclick="closeLog()">Close</button></div>
        <div class="logbox" style="max-height:420px;overflow:auto">${S.logText.map(esc).join("\n")}</div></article>` : ""}
      <div class="kpis">
        <div class="kpi"><span>Streams today</span><b>${st.streams_today ?? 0}</b></div>
        <div class="kpi"><span>Videos made today</span><b>${st.videos_today ?? 0}</b></div>
        <div class="kpi"><span>Avg. time per stream</span><b>${st.avg_min != null ? st.avg_min + " min" : "–"}</b></div>
        <div class="kpi"><span>Brain cost today</span><b>$${(st.cost_today || 0).toFixed(2)}</b></div>
      </div>
      ${run ? runningCard(run) : sn.paused && waiting.length ? `<div class="banner">Queue is paused - ${waiting.length} stream(s) waiting. <button class="btn sm" onclick="togglePause()">Resume</button></div>`
        : `<article class="card"><span class="eyebrow">IDLE</span><span class="muted">Nothing is running. Add stream links in <a href="#new">New run</a> - they are processed one after the other.</span></article>`}
      <article class="card flush">
        <div class="cardhead"><h2>Up next</h2><span class="muted" style="font-size:13px">${waiting.length} stream(s) · run one after the other</span></div>
        ${waiting.length ? `<div class="tablewrap"><table><thead><tr><th>Stream</th><th>Template</th><th>Output</th><th>Status</th><th>Action</th></tr></thead><tbody>${waiting.map(jobRow).join("")}</tbody></table></div>`
          : `<div class="empty">The queue is empty.</div>`}
      </article>
      ${finished.length ? `<article class="card flush"><div class="cardhead"><h2>Finished</h2><span class="muted" style="font-size:13px">latest first</span>${(() => { const bad = finished.filter((j) => ["failed", "partial", "nothing"].includes(j.status) && !j.reported); return bad.length ? `<button class="btn sm spacer" onclick='sendDev(${JSON.stringify(bad.map((j) => j.id))})'>Send all failed to developer (${bad.length})</button>` : ""; })()}</div>
        <div class="tablewrap"><table><thead><tr><th>Stream</th><th>Template</th><th>Output</th><th>Status</th><th>Action</th></tr></thead><tbody>${finished.map(jobRow).join("")}</tbody></table></div></article>` : ""}
    </section>
    <aside class="col-side">
      <section class="card"><h2>This machine</h2>
        ${m.checking ? '<span class="muted">Checking...</span>' : `
        <div class="kv"><span>Video encode</span><span class="${m.encoder === "libx264" ? "" : "good"}">${m.encoder === "libx264" ? "CPU (slower)" : "GPU · " + esc((m.encoder || "").replace("h264_", "").toUpperCase())}</span></div>
        <div class="kv"><span>Video decode</span><span class="${m.decode === "CPU" ? "" : "good"}">${m.decode === "CPU" ? "CPU" : "GPU · " + esc((m.decode || "").toUpperCase())}</span></div>
        <div class="kv"><span>Download quality</span><span class="good">${m.min_height || 720}p minimum</span></div>
        <div class="kv"><span>Hive key</span><span class="${m.keys && m.keys.hive ? "good" : "badtext"}">${m.keys && m.keys.hive ? "Set" : "Missing"}</span></div>
        <div class="kv"><span>JSF Labs key (voice)</span><span class="${m.keys && m.keys.jsflabs ? "good" : "badtext"}">${m.keys && m.keys.jsflabs ? "Set" : "Missing"}</span></div>
        <div class="kv"><span>ai33 key (backup)</span><span class="${m.keys && m.keys.ai33 ? "good" : "muted"}">${m.keys && m.keys.ai33 ? "Set" : "Not set (optional)"}</span></div>
        <div class="kv"><span>Free disk</span><span class="${free < 20 ? "badtext" : ""}">${free} GB</span></div>`}
      </section>
      <section class="card"><h2>Needs attention</h2>
        ${bad ? `<div class="attn"><span class="dot" style="background:var(--bad)"></span><div><b>${bad} stream(s) with a failure</b><div class="small muted">Retry from the Finished list - the download is kept.</div></div></div>` : ""}
        ${!m.checking && m.keys && (!m.keys.hive || !m.keys.jsflabs) ? `<div class="attn"><span class="dot" style="background:var(--bad)"></span><div><b>API key missing</b><div class="small muted">${!m.keys.jsflabs ? 'JSF Labs (voice): <a href="#jsf">open JSF Voices</a>. ' : ""}${!m.keys.hive ? "Hive (brain): open Settings." : ""}</div></div></div>` : ""}
        ${free && free < 20 ? `<div class="attn"><span class="dot" style="background:var(--warn)"></span><div><b>Disk almost full</b><div class="small muted">Delete uploaded videos from the output folder.</div></div></div>` : ""}
        ${m.smoke && m.smoke.fails ? `<div class="attn"><span class="dot" style="background:var(--bad)"></span><div><b>Smoke test: ${m.smoke.fails} problem(s) on this PC</b><div class="small muted">${esc(m.smoke.first_fail)} (${esc(m.smoke.date)}) — H Labs.bat → option 6, or option u to undo the last update.</div></div></div>` : ""}
        <div class="attn"><span class="dot" style="background:var(--ok)"></span><div><b>Finished videos</b><div class="small"><a href="#library">Open the library</a></div></div></div>
      </section>
    </aside>
  </div>`;
}
async function jobAct(id, act) { await api(`/api/jobs/${id}/${act}`, {}); await refresh(); }
async function stopRun() { if (!confirm("Stop the running stream now? The queue pauses; press Resume to go on.")) return; await api("/api/stop", {}); await refresh(); }
async function togglePause() { await api("/api/pause", { paused: !S.snap.paused }); await refresh(); }
async function openLog(id, events) {
  S.logFor = id; S.logEv = !!events; S.logText = (await api(`/api/log?id=${id}${events ? "&events=1" : ""}`)).log || [];
  if (!S.logText.length) S.logText = ["(no log lines kept for this stream - see work\\<stream id>\\run_log.txt on this PC)"];
  render(); const c = $("logcard"); if (c) c.scrollIntoView({ behavior: "smooth", block: "start" });
}
// one click -> GitHub issue in the reports repo (this PC's facts + each run's error and log); saved locally without a token
async function sendDev(ids) {
  toast("Sending to the developer...");
  let r;
  try { r = await api("/api/report", { ids }); } catch (e) { r = { message: String(e) }; }
  toast(r.message || (r.ok ? "Sent" : "Not sent"));
  if (!r.ok && r.saved) alert(r.message);
  await refresh();
}
// one click -> the whole log + what the job was, ready to paste into Claude ("what is this error, fix it")
async function copyLog(id, events) {
  const j = ((S.snap && S.snap.jobs) || []).find((x) => x.id === id) || {};
  let lines = [];
  try { lines = (await api(`/api/log?id=${id}${events ? "&events=1" : ""}`)).log || []; } catch (e) { lines = ["(could not read the log: " + e + ")"]; }
  const head = [`H Labs Studio log - ${j.title || j.url || id}`, `URL: ${j.url || "-"}`,
    `Style: ${j.style || "-"} | Judge: ${(j.options || {}).judge || "auto"} | Mode: ${j.mode || "-"} | Status: ${j.status || "-"}${j.stream_len ? " | Stream: " + hms(j.stream_len) : ""}`,
    j.error ? `Error: ${j.error}` : "", `Version: ${(S.ver && S.ver.version) || "-"} | Copied: ${new Date().toLocaleString()}`, "-".repeat(60)].filter(Boolean);
  await copy(head.concat(lines.length ? lines : ["(no log lines kept for this stream)"]).join("\n"));
}
function closeLog() { S.logFor = null; render(); }
async function openOut(run) { await api("/api/open", { rel: run }); toast("Opening the folder"); }

/* ------------------------------------------------------------------ new run */
const PREVIEW = {
  trial_tales: ["#16161A", '<i style="left:10px;top:10px;width:46px;height:7px;background:#E2761B"></i><i style="left:10px;right:10px;top:24px;height:34px;background:#3B3D45"></i><i style="left:10px;bottom:9px;width:70px;height:6px;background:#F4F4F4"></i>'],
  // Trial Tales v11 (Dec 2026 spec): full-frame footage, yellow-accent callout in a black box, gold logo top-right
  trial_tales_v11: ["#0B0B0D", '<i style="left:0;right:0;top:0;bottom:0;background:#34363E"></i><i style="right:6px;top:6px;width:16px;height:7px;background:#C9A227"></i><i style="left:22%;right:22%;bottom:9px;height:11px;background:rgba(0,0,0,.75);border-left:20px solid #FFD400"></i>'],
  overruled: ["#1B2A44", '<i style="left:10px;top:12px;width:62px;height:46px;background:#4A5C7C"></i><i style="right:10px;top:12px;width:44px;height:46px;background:#F3EEE3"></i><i style="left:10px;bottom:9px;width:96px;height:6px;background:#B4232C"></i>'],
  court_beacon: ["#050608", '<i style="left:0;right:0;top:0;height:9px;background:#121722"></i><i style="left:10px;right:10px;top:16px;height:44px;background:#2E3440"></i><i style="right:10px;bottom:8px;width:22px;height:12px;background:#5B8DEF"></i><i style="right:36px;bottom:8px;width:22px;height:12px;background:#5B8DEF"></i>'],
  // documentary styles: their court frame at a glance (2026-11-25)
  case_file_doc: ["#1C1C1F", '<i style="left:10px;right:10px;top:10px;height:50px;background:#3B3D45"></i><i style="left:14px;top:14px;width:40px;height:7px;background:#F5C518"></i><i style="right:14px;bottom:8px;width:34px;height:24px;background:#F4F1EA;transform:rotate(-4deg)"></i>'],
  verdict_first: ["#141012", '<i style="left:10px;right:10px;top:10px;height:50px;background:#3B3D45"></i><i style="left:14px;top:14px;width:40px;height:7px;background:#E63946"></i><i style="right:14px;top:14px;width:30px;height:14px;background:#0E0E10;border-right:3px solid #E63946"></i>'],
  emotional_cut: ["#000", '<i style="left:0;right:0;top:12px;height:46px;background:#4A453E"></i><i style="left:30%;right:30%;bottom:4px;height:4px;background:#D9C5A0"></i>'],
  evidence_board: ["#6B4A2E", '<i style="left:22px;right:22px;top:9px;height:46px;background:#3B3D45;border:3px solid #F4F1EA"></i><i style="left:30px;top:6px;width:7px;height:7px;border-radius:50%;background:#C1121F"></i><i style="right:30px;top:6px;width:7px;height:7px;border-radius:50%;background:#C1121F"></i>'],
  instant_replay: ["#0B1220", '<i style="left:10px;right:10px;top:10px;height:50px;background:#3B3D45"></i><i style="left:14px;top:14px;width:16px;height:8px;background:#00B4FF"></i><i style="left:30px;top:14px;width:30px;height:8px;background:#061626"></i><i style="left:60px;top:14px;width:12px;height:8px;background:#FF2E4C"></i>'],
  docu_series: ["#06181A", '<i style="left:10px;right:10px;top:10px;height:50px;background:#2F4446"></i><i style="left:14px;top:14px;width:44px;height:7px;background:#2EC4B6"></i>'],
  justice_served: ["#121417", '<i style="left:8px;top:8px;width:92px;height:10px;background:#1C2026;border-left:3px solid #FFB000"></i><i style="left:8px;top:24px;width:64px;height:38px;background:#343A44"></i><i style="right:8px;top:24px;width:34px;height:38px;background:#1C2026"></i><i style="left:8px;bottom:6px;width:54px;height:8px;background:#FFB000"></i>'],
};
// one item per line: a YouTube link, or the path of your own video file / folder (D:\Streams\x.mp4, \\server\share, /home/...)
const urlsOf = (t) => [...new Set(t.split(/\r?\n/).map((l) => l.trim().replace(/^["']|["']$/g, "")).flatMap((l) =>
  isLink(l) || !/https?:\/\//i.test(l) ? [isLink(l) ? l.split(/\s+/)[0].replace(/[,;]+$/, "") : l] : (l.match(/https?:\/\/\S+/g) || []))
  .filter((l) => isLink(l) || /^([A-Za-z]:[\\/]|\\\\|\/)/.test(l)))];
function probeRow(u) {
  const p = S.nr.probes[u];
  if (!p) return `<div class="probe"><span class="t">${esc(shortUrl(u))}</span><span class="chip">Not checked</span></div>`;
  if (p.pending) return `<div class="probe"><span class="t">${esc(shortUrl(u))}</span><span class="chip run">Checking...</span></div>`;
  if (!p.ok) return `<div class="probe skip"><span class="t">${esc(shortUrl(u))}</span><span class="chip bad">${esc(p.error || "Could not read")}</span></div>`;
  const low = p.height && p.height < (p.min_height || 720);
  if (p.local) return `<div class="probe"><span class="t" title="${esc(p.video)}">${esc(p.title)}</span><span class="muted small">${hms(p.duration)}</span>
    <span class="chip ${p.transcript ? "ok" : ""}" title="${esc(p.transcript)}">${p.transcript ? "Transcript found" : "No transcript · whisper"}</span>
    <span class="chip ${low ? "warn" : "ok"}">Your file · ${p.height}p</span></div>`;
  return `<div class="probe ${p.live || low ? "skip" : ""}"><span class="t" title="${esc(p.title)}">${esc(p.title)}</span><span class="muted small">${p.live ? "Still live" : hms(p.duration)}</span>
    ${p.live ? '<span class="chip bad">Still live · skipped</span>' : low ? `<span class="chip bad">Only ${p.height}p · skipped</span>` : `<span class="chip ok">${p.height}p${p.kbps ? " · " + (p.kbps / 1000).toFixed(1) + " Mbps" : ""}</span>`}</div>`;
}
function usableUrls() {
  return urlsOf(S.nr.text).filter((u) => { const p = S.nr.probes[u];
    if (!isLink(u)) return !!(p && p.ok);                 // your own file: it must be found first (Check)
    return !p || p.pending || (p.ok && !p.live && !(p.height && p.height < (p.min_height || 720))); });
}
function renderNew() {
  const nr = S.nr; if (!nr.style && S.styles.length) nr.style = S.styles[0].id;
  const urls = urlsOf(nr.text), use = usableUrls(), st = (S.snap && S.snap.stats) || {}, m = (S.snap && S.snap.machine) || {};
  const secs = use.reduce((a, u) => a + ((S.nr.probes[u] || {}).duration || 0), 0);
  const known = use.every((u) => (S.nr.probes[u] || {}).ok);
  const estMin = secs / 60 * (st.min_per_stream_min || 0.5), cost = secs / 60 * (st.usd_per_stream_min || 0.0005);
  $("view").innerHTML = `
  <header class="top"><a href="#queue" class="muted" style="text-decoration:none">Queue</a><span class="muted">/</span><h1>New run</h1></header>
  <div class="content">
    <form class="col-main" onsubmit="return false">
      <section class="card">
        <div class="step"><b>STEP 1</b><h2>Stream links</h2></div>
        <label style="display:flex;flex-direction:column;gap:6px"><span class="muted" style="font-size:13px">One per line: YouTube links, or the path of your own downloaded video / folder (with its transcript if you have one - the download is skipped). Each line becomes one job; they run one after the other.</span>
          <textarea class="links" id="links" placeholder="https://www.youtube.com/live/...&#10;D:\Streams\Smith hearing">${esc(nr.text)}</textarea></label>
        <div class="dropzone" id="dropzone">
          <div><b>Your own video?</b> <span class="muted">Drop the file here, or</span></div>
          <button type="button" class="btn sm" onclick="pickFile()">${ICON.folder}Choose from PC</button>
          <span class="small muted" id="dropmsg">Choose from PC uses the file where it is (fastest). A dropped file is first copied into the H Labs <span class="mono">input</span> folder.</span>
        </div>
        <div class="actions" style="justify-content:flex-start"><button type="button" class="btn" onclick="checkLinks()" ${urls.length ? "" : "disabled"}>Check ${urls.length || ""} link${urls.length === 1 ? "" : "s"}</button>
          <span class="muted small">Checks title, length, quality (${m.min_height || 720}p minimum), whether a stream is still live, and finds the video + transcript in your folder.</span></div>
        ${urls.length ? `<div class="probes">${urls.map(probeRow).join("")}</div>` : ""}
      </section>
      <section class="card">
        <div class="step"><b>STEP 2</b><h2>Channel template</h2></div>
        <div class="templates">${S.styles.map((s) => { const pv = PREVIEW[s.id] || ["#2A2E36", ""];
          return `<button type="button" class="tpl" aria-pressed="${nr.style === s.id}" onclick="pickStyle('${esc(s.id)}')"><div class="pv" style="background:${pv[0]}">${pv[1]}</div>
            <div class="nm"><b>${esc(s.name)}</b><span>${nr.style === s.id ? "Selected" : esc(s.id)}</span></div></button>`; }).join("")}</div>
        ${S.judges.length ? `<div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-top:14px"><span style="font-weight:500">Judge</span>
          <select aria-label="Judge" onchange="S.nr.judge=this.value;renderNew()" style="height:36px;border:1px solid var(--line);border-radius:7px;padding:0 10px;min-width:260px">
            ${S.judges.map((j) => `<option value="${esc(j.id)}" ${nr.judge === j.id ? "selected" : ""}>${esc(j.name)}</option>`).join("")}</select></div>
        <span class="muted small">${(() => { const j = S.judges.find((x) => x.id === nr.judge) || {};
          return j.example ? "A case starts where this judge calls it (locked): " + esc(j.example)
            : "The judge is found in each stream's title; for a judge who is not in the list any usual call-out counts."; })()}</span>` : ""}
      </section>
      <section class="card">
        <div class="step"><b>STEP 3</b><h2>Output</h2></div>
        <div class="seg" role="radiogroup" aria-label="Output">${Object.entries(MODES).filter(([k]) => k !== "download" && k !== "dossier").map(([k, t]) =>
          `<button type="button" role="radio" aria-checked="${nr.mode === k}" onclick="pickMode('${k}')">${esc(t)}</button>`).join("")}</div>
        <span class="muted small">${nr.mode === "clips" ? `Hook + whole case, dead air cut, no overlays / voice / watermark, plus EDITOR_GUIDE.txt for your editor (in this channel's name). Every case of ${nr.minCase}:00 or more.`
          : nr.mode === "all" ? `Every verified case of ${nr.minCase}:00 or more becomes its own fully edited video, ranked.`
          : nr.mode === "download" ? "Only downloads each link as a best-quality MP4 into output/downloads (no transcript, brain, voice or editing; the template is ignored). A video that only exists below 720p is downloaded as it is."
          : nr.mode === "asis" ? "The WHOLE video becomes ONE fully edited video, as it is: no case selection, nothing skipped or cut out - one case or several. For a single video link or your own file."
          : "Several cases joined into one fully edited video."}</span>
        ${nr.mode === "all" || nr.mode === "clips" ? `<div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap"><span style="font-weight:500">Shortest case</span>
          <div class="seg" role="radiogroup" aria-label="Shortest case">${["8", "5"].map((k) =>
            `<button type="button" role="radio" aria-checked="${nr.minCase === k}" onclick="S.nr.minCase='${k}';renderNew()">${k} minutes</button>`).join("")}</div></div>` : ""}
        ${((S.styles.find((x) => x.id === nr.style) || {}).folders || []).length ? `<div class="dossier">
          <b>Folders for this style</b>
          ${(S.styles.find((x) => x.id === nr.style).folders).map((k) => `<div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap">
            <input type="text" style="flex:1;min-width:240px" placeholder="${k === "music" ? "Music folder (any mp3 / wav names)" : "Stock footage folder (any clips, any sub-folders)"}"
              value="${esc((nr.folders || {})[k] || "")}" oninput="S.nr.folders=Object.assign(S.nr.folders||{},{${k}:this.value})">
            <button type="button" class="btn" onclick="pickFolderFor('${k}')">Choose folder</button></div>`).join("")}
          <span class="muted small">The stock clips are picked by their names (police, court, jail...) and rotated so videos do not repeat them.</span></div>` : ""}
        ${(S.styles.find((x) => x.id === nr.style) || {}).dossier ? `<div class="dossier">
          <label class="check"><input type="checkbox" ${nr.dossier ? "checked" : ""} onchange="S.nr.dossier=this.checked;renderNew()"><span><b>These links are hearings of ONE defendant</b> (months or years apart) - make ONE documentary of all of them</span></label>
          ${nr.dossier ? `<input id="dname" placeholder="Defendant's name as the court says it, e.g. Summer Diaz" value="${esc(nr.dname || "")}" oninput="S.nr.dname=this.value">
          <span class="small muted">Each link is downloaded and searched for this name; the older hearings come first as dated chapters, the newest is the main hearing.</span>` : ""}</div>` : ""}
        <label class="check"><input type="checkbox" ${nr.voice && nr.mode !== "clips" ? "checked" : ""} ${nr.mode === "clips" ? "disabled" : ""} onchange="S.nr.voice=this.checked"><span>Allow AI voice-over above 5,000 characters</span></label>
        <label class="check"><input type="checkbox" ${nr.watermark ? "checked" : ""} ${nr.mode === "clips" ? "disabled" : ""} onchange="S.nr.watermark=this.checked"><span>Channel watermark</span></label>
        <label class="check"><input type="checkbox" ${nr.cleanup ? "checked" : ""} onchange="S.nr.cleanup=this.checked"><span>Delete the downloaded stream when its videos are done</span></label>
      </section>
    </form>
    <aside class="col-side"><section class="card">
      <h2>Run summary</h2>
      <div class="kv"><span>Streams</span><span style="font-weight:500">${use.length} to add${urls.length - use.length ? ` · ${urls.length - use.length} skipped` : ""}</span></div>
      <div class="kv"><span>Template</span><span style="font-weight:500">${esc(styleName(nr.style))}</span></div>
      <div class="kv"><span>Judge</span><span style="font-weight:500">${esc((S.judges.find((x) => x.id === nr.judge) || { name: "Auto" }).name)}</span></div>
      <div class="kv"><span>Output</span><span style="font-weight:500">${esc(MODES[nr.mode])}${nr.mode === "all" || nr.mode === "clips" ? " · " + nr.minCase + ":00+" : ""}</span></div>
      <div style="height:1px;background:var(--line2)"></div>
      <span class="small muted" style="font-weight:600">ESTIMATE ON THIS PC${known ? "" : " (check the links for one)"}</span>
      <div class="kv"><span>Time</span><span class="mono">${secs ? "≈ " + hms(estMin * 60) : "–"}</span></div>
      <div class="kv"><span>Brain</span><span class="mono">${secs ? "≈ $" + cost.toFixed(2) : "–"}</span></div>
      <div class="kv"><span>Disk needed</span><span class="mono">${secs ? "≈ " + Math.max(1, Math.round(secs / 3600 * 1.5)) + " GB of " + (m.free_gb || "?") + " GB" : "–"}</span></div>
      <button type="button" class="btn primary lg" onclick="addJobs()" ${use.length ? "" : "disabled"}>Add ${use.length} stream${use.length === 1 ? "" : "s"} to the queue</button>
      ${urls.some((u) => !isLink(u) && !(S.nr.probes[u] || {}).ok) ? '<span class="small" style="color:var(--warn-ink)">Press Check for your own files first.</span>' : ""}
      <span class="small muted">They start one after the other as soon as the PC is free. You can close this tab; keep the Studio window open.</span>
    </section></aside>
  </div>`;
  wireDrop();
  const ta = $("links"); ta.addEventListener("input", () => { S.nr.text = ta.value; clearTimeout(renderNew.t); renderNew.t = setTimeout(() => { const pos = ta.selectionStart; renderNew(); const t2 = $("links"); t2.focus(); t2.setSelectionRange(pos, pos); }, 500); });
}
function pickStyle(id) { S.nr.style = id; renderNew(); }
function pickMode(k) { S.nr.mode = k; renderNew(); }
// your own file: the browser never gives a page the real path, so "Choose from PC" asks the Studio server (it opens the PC's
// own file dialog) and a dropped file is uploaded into H Labs\input (2026-11-21: typed paths kept going wrong)
function addPath(p) {
  if (!p) return;
  S.nr.text = (S.nr.text.trim() ? S.nr.text.trim() + "\n" : "") + p; delete S.nr.probes[p];
  renderNew(); checkLinks();
}
async function pickFile() {
  const m = $("dropmsg"); if (m) m.textContent = "A file window opened on this PC (it may be behind the browser)...";
  const r = await api("/api/pick", {});
  if (r.path) addPath(r.path); else if ($("dropmsg")) $("dropmsg").textContent = "No file chosen.";
}
function wireDrop() {
  const z = $("dropzone"); if (!z) return;
  ["dragenter", "dragover"].forEach((e) => z.addEventListener(e, (ev) => { ev.preventDefault(); z.classList.add("over"); }));
  ["dragleave", "drop"].forEach((e) => z.addEventListener(e, (ev) => { ev.preventDefault(); z.classList.remove("over"); }));
  z.addEventListener("drop", (ev) => { const f = ev.dataTransfer.files[0]; if (f) uploadFile(f); });
}
function uploadFile(f) {
  const m = $("dropmsg"), x = new XMLHttpRequest();
  x.open("PUT", "/api/upload-file?name=" + encodeURIComponent(f.name));
  x.setRequestHeader("Content-Type", "application/octet-stream");
  x.upload.onprogress = (e) => { if (m && e.lengthComputable) m.textContent = `Copying ${f.name}: ${Math.round(e.loaded / e.total * 100)}% (keep this tab open)`; };
  x.onload = () => { let r = {}; try { r = JSON.parse(x.responseText); } catch (e) { /* keep */ }
    if (x.status === 200 && r.path) { toast("Copied into H Labs\\input"); addPath(r.path); } else if (m) m.textContent = "Copy failed: " + (r.error || x.status); };
  x.onerror = () => { if (m) m.textContent = "Copy failed - is the Studio window still open?"; };
  x.send(f);
}
async function checkLinks() {
  const urls = urlsOf(S.nr.text);
  urls.forEach((u) => { if (!S.nr.probes[u] || !S.nr.probes[u].ok) S.nr.probes[u] = { pending: true }; });
  renderNew();
  await Promise.all(urls.map(async (u) => { if (S.nr.probes[u].pending) { S.nr.probes[u] = await api("/api/probe", { url: u }); if (S.view === "new") renderNew(); } }));
}
async function addJobs() {
  const urls = usableUrls(); if (!urls.length) return;
  const nr = S.nr;
  if (nr.dossier && (S.styles.find((x) => x.id === nr.style) || {}).doc) {
    if (!(nr.dname || "").trim()) return toast("Type the defendant's name first");
    const r = await api("/api/jobs", { urls, style: nr.style, mode: "dossier", options: { voice: nr.voice, name: nr.dname.trim() } });
    if (r.error) return toast(r.error);
    toast(`Dossier of ${urls.length} hearing(s) added to the queue`);
    S.nr.text = ""; S.nr.probes = {}; S.nr.dossier = false;
    location.hash = "#queue"; await refresh(); return;
  }
  const r = await api("/api/jobs", { urls, style: nr.style, mode: nr.mode, options: { voice: nr.voice, watermark: nr.watermark, cleanup: nr.cleanup, min_case: nr.minCase, judge: nr.judge,
    broll_folder: (nr.folders || {}).broll || "", music_folder: (nr.folders || {}).music || "" } });
  toast(`${(r.added || []).length} stream(s) added to the queue`);
  S.nr.text = ""; S.nr.probes = {};
  location.hash = "#queue"; await refresh();
}

/* ------------------------------------------------------------------ download only */
const DL = { text: "", height: "1080" };
function renderDownload() {
  const urls = urlsOf(DL.text).filter(isLink);
  $("view").innerHTML = `
  <header class="top"><h1>Download</h1><span class="muted small">YouTube links -> best-quality MP4, nothing else</span></header>
  <div class="content"><section class="col-main"><section class="card">
    <label style="display:flex;flex-direction:column;gap:6px"><span class="muted" style="font-size:13px">Paste YouTube links, one per line. They download one after the other in the queue.</span>
      <textarea class="links" id="dllinks" placeholder="https://www.youtube.com/watch?v=...">${esc(DL.text)}</textarea></label>
    <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap"><span style="font-weight:500">Highest quality</span>
      <div class="seg" role="radiogroup" aria-label="Quality">${[["1080", "1080p"], ["1440", "1440p"], ["2160", "4K"]].map(([k, t]) =>
        `<button type="button" role="radio" aria-checked="${DL.height === k}" onclick="DL.height='${k}';renderDownload()">${t}</button>`).join("")}</div></div>
    <span class="small muted">Best video + best audio up to the height you pick. A video that only exists lower is downloaded as it is. Files go to <span class="mono">output\\downloads</span>; a file already there is skipped.</span>
    <div class="actions" style="justify-content:flex-start"><button class="btn primary lg" onclick="addDownloads()" ${urls.length ? "" : "disabled"}>Download ${urls.length || ""} video${urls.length === 1 ? "" : "s"}</button>
      <button class="btn" onclick="openOut('downloads')">${ICON.folder}Open downloads folder</button></div>
  </section></section></div>`;
  const ta = $("dllinks"); ta.addEventListener("input", () => { DL.text = ta.value; clearTimeout(renderDownload.t);
    renderDownload.t = setTimeout(() => { const pos = ta.selectionStart; renderDownload(); const t2 = $("dllinks"); t2.focus(); t2.setSelectionRange(pos, pos); }, 400); });
}
async function addDownloads() {
  const urls = urlsOf(DL.text).filter(isLink); if (!urls.length) return;
  const r = await api("/api/jobs", { urls, style: "", mode: "download", options: { max_height: DL.height } });
  toast(`${(r.added || []).length} download(s) added to the queue`); DL.text = ""; location.hash = "#queue"; await refresh();
}

/* ------------------------------------------------------------------ case library (2026-12-02) */
const CL = { data: null, cat: "", free: true, q: "", text: "", style: "", editor: (() => { try { return localStorage.getItem("hl_editor") || ""; } catch (e) { return ""; } })() };
async function loadCases() {
  if (!CL.data) $("view").innerHTML = `<header class="top"><h1>Case library</h1></header><div class="empty">Loading the library...</div>`;
  if (!S.styles.length) S.styles = await api("/api/styles");
  [CL.data, CL.ap] = await Promise.all([api("/api/cases"), api("/api/autopilot")]); if (S.view === "cases") renderCases();
}
function autopilotCard() {
  const a = CL.ap; if (!a || !a.settings) return "";
  const s = a.settings, L = a.last || {}, I = a.last_index || {};
  const lanes = a.all_lanes || [];
  const ed = CL.laneEdit;
  const laneRow = (l) => {
    if (ed && ed.id === l.id) {
      return `<tr><td><b>${esc(l.name)}</b></td><td colspan="3">
        <div class="small muted">Categories (from the category libraries):</div>
        <div style="display:flex;flex-wrap:wrap;gap:4px 14px;margin:4px 0 8px">${["*"].concat(a.categories || []).map((c) =>
          `<label class="small"><input type="checkbox" class="lanecat" value="${esc(c)}" ${l.categories.includes(c) ? "checked" : ""}> ${c === "*" ? "Any category" : esc(c)}</label>`).join("")}</div>
        <div class="small muted">Hearings:</div>
        <div style="display:flex;flex-wrap:wrap;gap:4px 14px;margin:4px 0 8px">${["*"].concat(a.hearings || []).map((h) =>
          `<label class="small"><input type="checkbox" class="lanehear" value="${esc(h)}" ${l.hearings.includes(h) ? "checked" : ""}> ${h === "*" ? "Any hearing" : esc(h)}</label>`).join("")}</div>
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
          <label class="small">Cases per run <input type="number" id="laneper" min="0" max="10" value="${l.per_cycle}" style="width:70px"></label>
          <label class="small"><input type="checkbox" id="laneon" ${l.on || !l.changed ? "checked" : ""}> Autopilot makes videos for this channel</label>
          <button class="btn primary" onclick="laneSave('${esc(l.id)}')">Save</button>
          ${l.changed ? `<button class="btn" onclick="laneSave('${esc(l.id)}', true)">Back to the style's own</button>` : ""}
          <button class="btn" onclick="CL.laneEdit=null;renderCases()">Cancel</button></div></td></tr>`;
    }
    return `<tr><td><b>${esc(l.name)}</b>${l.changed ? ' <span class="chip">changed on this PC</span>' : ""}<div class="small muted">${esc(l.lane)}</div></td>
      <td>${l.on ? esc(l.categories.map((c) => c === "*" ? "Any category" : c).join(", ") || "-") : '<span class="muted">off</span>'}</td><td class="small">${esc(l.hearings.map((h) => h === "*" ? "Any hearing" : h).join(", "))}</td>
      <td>${l.on ? l.per_cycle : 0} <button class="btn" style="margin-left:8px" onclick="CL.laneEdit={id:'${esc(l.id)}'};renderCases()">Change</button></td></tr>`;
  };
  const left = I.left ?? L.left, dl = I.left_to_download ?? L.left_to_download;
  return `<section class="card"><b>Autopilot <span class="chip ${s.enabled ? "ok" : ""}">${s.enabled ? "ON" : "OFF"}</span>${a.busy ? ' <span class="chip">running now...</span>' : ""}</b>
    <span class="small muted">Every ${s.every_hours} h: new livestreams of the court channel are ${s.download ? "downloaded and " : ""}indexed, old streams of the whole channel are ${s.download ? "downloaded and " : ""}indexed a few at a time${s.keep_going ? " (and between the full runs every " + s.keep_going_minutes + " min until the channel is done)" : ""}, ${s.make_videos ? "then every channel gets the best free cases of ITS categories - claimed, so no case is made twice - and" : "<b>no videos are made</b> (cases only) -"} the Excel record + category libraries are updated.</span>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px">
      <label class="small">Court channel link<input type="text" id="apch" value="${esc(s.channel)}" placeholder="https://www.youtube.com/@..." style="width:100%"></label>
      <label class="small">Streams folder (downloads go here)<input type="text" id="apfolder" value="${esc(a.streams_folder || "")}" placeholder="${esc(a.default_folder || "H:\\Judge Boyd Live Streams")}" style="width:100%"></label>
      <label class="small">Full run every (hours)<input id="aphours" type="number" min="1" max="168" value="${s.every_hours}" style="width:100%"></label>
      <label class="small">Old streams indexed per run<input id="apback" type="number" min="0" max="200" value="${s.backfill_per_run}" style="width:100%"></label>
      <label class="small">Most autopilot videos waiting in the queue<input id="apwait" type="number" min="1" max="50" value="${s.max_waiting}" style="width:100%"></label>
      <label class="small"><input type="checkbox" id="apdl" ${s.download ? "checked" : ""}> Download whole streams (new + old)</label>
      <label class="small">Streams downloaded per run<input id="apdlper" type="number" min="0" max="50" value="${s.download_per_run}" style="width:100%"></label>
      <label class="small">Stop downloading below (GB free)<input id="apgb" type="number" min="5" max="5000" value="${s.min_free_gb}" style="width:100%"></label>
      <label class="small"><input type="checkbox" id="apvid" ${s.make_videos ? "checked" : ""}> Make videos from the cases (queue edits) - off = only find cases</label>
      <label class="small"><input type="checkbox" id="apkeep" ${s.keep_going ? "checked" : ""}> Keep going between runs until the whole channel is done</label>
      <label class="small">Keep-going run every (minutes)<input id="apkeepmin" type="number" min="5" max="1440" value="${s.keep_going_minutes}" style="width:100%"></label>
    </div>
    <div class="actions" style="justify-content:flex-start">
      <button class="btn primary" onclick="apSave(${!s.enabled})">${s.enabled ? "Switch off" : "Save + switch on"}</button>
      <button class="btn" onclick="apSave(${s.enabled})">Save</button>
      <button class="btn" onclick="apRun()" ${a.busy ? "disabled" : ""}>Run now</button>
      ${a.record ? `<a class="btn" href="/files/${encodeURIComponent(a.record)}" download>Excel record</a>` : ""}
      ${a.catlib ? `<a class="btn" href="/files/${encodeURIComponent(a.catlib)}" download>Category libraries (Excel)</a>` : ""}</div>
    ${L.time ? `<span class="small">Last full run ${esc(L.time)}: ${L.new_streams || 0} new stream(s), ${L.backfilled || 0} old stream(s) indexed, ${L.downloaded || 0} downloaded, ${(L.queued || []).length} case(s) queued${(L.errors || []).length ? ` · <span class="badtext">${esc(L.errors.slice(0, 3).join(" | "))}</span>` : ""}</span>` : ""}
    ${I.time && I.time !== L.time ? `<span class="small">Last keep-going run ${esc(I.time)}: ${I.backfilled || 0} indexed, ${I.downloaded || 0} downloaded${(I.errors || []).length ? ` · <span class="badtext">${esc(I.errors.slice(0, 2).join(" | "))}</span>` : ""}</span>` : ""}
    ${a.streams_total ? `<span class="small">Channel: ${a.streams_total} livestreams · ${left ?? "?"} still to index${s.download ? " · " + (dl ?? "?") + " still to download" : ""}</span>` : ""}
    ${L.categories ? `<span class="small">Category libraries (free cases): ${Object.entries(L.categories).map(([k, v]) => esc(k) + " " + v).join(" · ")}</span>` : ""}
    <table class="tbl"><thead><tr><th>Channel</th><th>Its categories</th><th>Hearings</th><th>Per run</th></tr></thead><tbody>
    ${lanes.map(laneRow).join("")}
    </tbody></table>
    <span class="small muted">Change = this channel takes its cases from other category libraries from the next autopilot run (saved on this PC only).</span></section>`;
}
async function laneSave(id, reset) {
  const body = { style: id };
  if (reset) body.reset = true;
  else {
    body.categories = [...document.querySelectorAll(".lanecat:checked")].map((e) => e.value);
    body.hearings = [...document.querySelectorAll(".lanehear:checked")].map((e) => e.value);
    body.per_cycle = $("laneper").value; body.enabled = $("laneon").checked;
  }
  const r = await api("/api/lanes", body);
  if (r.error) return toast(r.error);
  toast(reset ? "Back to the style's own categories" : "Saved - the next autopilot run uses it");
  CL.laneEdit = null; CL.ap = await api("/api/autopilot"); renderCases();
}
async function apSave(enabled) {
  const r = await api("/api/autopilot", { enabled, channel: $("apch").value.trim(), streams_folder: $("apfolder").value.trim(),
    every_hours: $("aphours").value, backfill_per_run: $("apback").value, max_waiting: $("apwait").value,
    download: $("apdl").checked, download_per_run: $("apdlper").value, min_free_gb: $("apgb").value,
    keep_going: $("apkeep").checked, keep_going_minutes: $("apkeepmin").value, make_videos: $("apvid").checked });
  if (r.error) { toast(r.error); return; }
  toast(enabled ? "Autopilot is on" : "Saved"); CL.ap = await api("/api/autopilot"); renderCases();
}
async function apRun() {
  const r = await api("/api/autopilot/run", {}); toast(r.error || "Autopilot started - new cases appear in the queue");
  CL.ap = await api("/api/autopilot"); renderCases();
}
function renderCases() {
  const d = CL.data || { rows: [], categories: [] };
  const all = d.rows || [];
  const rows = all.filter((r) => (!CL.cat || r.category === CL.cat) && (!CL.free || !r.claim) &&
    (!CL.q || (r.name + " " + r.charge + " " + r.sub + " " + r.story).toLowerCase().includes(CL.q.toLowerCase())))
    .sort((a, b) => b.score - a.score);
  const count = (c) => all.filter((r) => r.category === c && !r.claim).length;
  const links = urlsOf(CL.text).filter(isLink);
  if (!CL.style && S.styles.length) CL.style = S.styles[0].id;
  $("view").innerHTML = `
  <header class="top"><h1>Case library</h1><span class="muted small">${d.shared ? "Shared on GitHub (" + esc(d.repo) + ")" : "This PC only - add the GitHub library key in Settings to share with every PC"} · ${d.streams || 0} streams · ${all.length} cases · ${all.filter((r) => !r.claim).length} free</span></header>
  <div class="content"><section class="col-main">
    ${d.error ? `<section class="card"><b class="badtext">${esc(d.error)}</b></section>` : ""}
    ${autopilotCard()}
    <section class="card">
      <b>Add streams to the library</b>
      <span class="small muted">Paste livestream links (one per line) or ONE channel link (all its past livestreams are listed). Captions are read, the brain lists every case and its 5 categories. Nothing is downloaded or rendered.</span>
      <textarea class="links" id="cllinks" placeholder="https://www.youtube.com/watch?v=...  or  https://www.youtube.com/@channel">${esc(CL.text)}</textarea>
      <div class="actions" style="justify-content:flex-start"><button class="btn primary" onclick="addIndex()" ${links.length ? "" : "disabled"}>Index ${links.length || ""} link${links.length === 1 ? "" : "s"}</button>
        <button class="btn" onclick="CL.data=null;loadCases()">Refresh</button></div>
    </section>
    <section class="card">
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
        <div class="seg" role="radiogroup" aria-label="Category"><button type="button" role="radio" aria-checked="${!CL.cat}" onclick="CL.cat='';renderCases()">All</button>${(d.categories || []).map((c) =>
          `<button type="button" role="radio" aria-checked="${CL.cat === c}" onclick="CL.cat=${esc(JSON.stringify(c))};renderCases()">${esc(c)} <span class="muted">${count(c)}</span></button>`).join("")}</div>
        <label class="small"><input type="checkbox" ${CL.free ? "checked" : ""} onchange="CL.free=this.checked;renderCases()"> only free cases</label>
        <input id="clq" placeholder="search name / charge" value="${esc(CL.q)}" style="flex:1;min-width:140px">
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
        <span class="small">Make in style</span><select id="clstyle" onchange="CL.style=this.value">${S.styles.map((s) => `<option value="${esc(s.id)}" ${s.id === CL.style ? "selected" : ""}>${esc(s.name)}</option>`).join("")}</select>
        <span class="small">Editor</span><input id="cleditor" value="${esc(CL.editor)}" placeholder="your name" style="width:140px">
      </div>
      <table class="tbl"><thead><tr><th>Score</th><th>Case</th><th>Category</th><th>Length</th><th>Stream</th><th></th></tr></thead><tbody>
      ${rows.slice(0, 300).map((r) => `<tr>
        <td><b>${r.score}</b></td>
        <td><b>${esc(r.name)}</b> · ${esc(r.charge)}<div class="small muted">${esc(r.story)}</div></td>
        <td>${esc(r.category)}<div class="small muted">${esc(r.hearing || r.sub || "")}</div></td>
        <td class="mono">${esc(r.in)}<br>${r.minutes} min</td>
        <td class="small"><a href="${esc(r.link)}" target="_blank" rel="noopener">${esc((r.title || r.stream).slice(0, 50))}</a><div class="muted">${esc(r.date)}</div></td>
        <td>${r.claim ? `<span class="chip ok">✓ ${esc(styleName(r.claim.style))}</span><div class="small muted">${esc(r.claim.editor || r.claim.pc || "")}</div>`
          : `<button class="btn primary" onclick="makeCase(${esc(JSON.stringify(r.id))})">Make video</button>`}</td></tr>`).join("") || `<tr><td colspan="6" class="muted">No cases here yet.</td></tr>`}
      </tbody></table>${rows.length > 300 ? `<span class="small muted">First 300 of ${rows.length} - pick a category or search.</span>` : ""}
    </section></section></div>`;
  const ta = $("cllinks"); ta.addEventListener("input", () => { CL.text = ta.value; clearTimeout(renderCases.t);
    renderCases.t = setTimeout(() => { const pos = ta.selectionStart; renderCases(); const t2 = $("cllinks"); t2.focus(); t2.setSelectionRange(pos, pos); }, 500); });
  const q = $("clq"); q.addEventListener("input", () => { CL.q = q.value; clearTimeout(renderCases.q);
    renderCases.q = setTimeout(() => { const pos = q.selectionStart; renderCases(); const q2 = $("clq"); q2.focus(); q2.setSelectionRange(pos, pos); }, 400); });
  $("cleditor").addEventListener("change", (e) => { CL.editor = e.target.value.trim(); try { localStorage.setItem("hl_editor", CL.editor); } catch (x) {} });
}
async function addIndex() {
  const urls = urlsOf(CL.text).filter(isLink); if (!urls.length) return;
  const r = await api("/api/jobs", { urls, style: "", mode: "index", options: {} });
  toast(`${(r.added || []).length} index job(s) added to the queue`); CL.text = ""; location.hash = "#queue"; await refresh();
}
async function makeCase(id) {
  if (!CL.editor) { toast("Write your name in Editor first"); return; }
  const r = await api("/api/cases/make", { id, style: CL.style, editor: CL.editor, options: { voice: true, watermark: true, cleanup: true } });
  if (!r.ok) { toast(r.error || "failed"); CL.data = null; return loadCases(); }
  toast("Claimed - only this case is in the queue"); CL.data = null; location.hash = "#queue"; await refresh();
}

/* ------------------------------------------------------------------ settings: API keys + media library */
async function loadSettings() {
  loadVersion().then(() => { if (S.view === "settings" && S.settings) renderSettings(); });
  if (!S.settings) $("view").innerHTML = `<header class="top"><h1>Settings</h1></header><div class="empty">Loading...</div>`;
  S.settings = await api("/api/settings"); renderSettings();
}
function renderSettings() {
  const st = S.settings; if (!st) return;
  const keyRow = (k) => `<div class="keyrow">
      <div><b>${esc(k.label)}</b> ${k.need ? '<span class="chip">needed</span>' : ""}<div class="small muted">${esc(k.help || "")}</div></div>
      <span class="${k.set ? "good" : (k.need ? "badtext" : "muted")}" style="min-width:70px">${k.set ? "✓ Set" : "Not set"}</span>
      <input type="password" id="key_${k.id}" placeholder="${k.set ? "paste a new key to replace" : "paste key"}" autocomplete="off" spellcheck="false">
      <button class="btn primary" onclick="saveKey('${k.id}')">Save</button>
      ${k.set ? `<button class="btn" onclick="clearKey('${k.id}')">Remove</button>` : ""}</div>`;
  const lib = st.library;
  const grid = (obj) => Object.entries(obj || {}).map(([t, n]) =>
      `<div class="libcell ${n ? "" : "empty0"}"><span class="mono">${esc(t)}</span><b>${n}</b></div>`).join("");
  const stock = st.stock || {};
  const stockKey = st.keys.some((k) => (k.id === "pexels" || k.id === "pixabay") && k.set);
  $("view").innerHTML = `
  <header class="top"><h1>Settings</h1><span class="muted small">Keys are saved only on this PC (your user folder, .config\\umf). They are never shown again, never sent anywhere else.</span></header>
  <div class="content"><section class="col-main">
    ${updateCard()}${accessCard()}
    <section class="card"><h2>API keys</h2>${st.keys.map(keyRow).join("")}</section>
    <section class="card"><h2>JSF Labs voices</h2><div class="small">Key check, channel voices and voice cloning are on their own page: <a href="#jsf">open JSF Labs voices</a>.</div></section>
    <section class="card"><h2 style="display:block;width:100%">B-roll source <span class="small muted">(stock footage for the documentary styles)</span></h2>
      <div class="seg" role="radiogroup" aria-label="B-roll source" style="margin-top:8px">${[["auto", "Both (API first, then my folder)"], ["api", "Pexels / Pixabay only"], ["folder", "My folder only"]].map(([k, t]) =>
        `<button type="button" role="radio" aria-checked="${st.broll_source === k}" onclick="saveBroll({broll_source:'${k}'})">${t}</button>`).join("")}</div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:12px">
        <input id="brollpath" type="text" style="flex:1;min-width:260px" placeholder="Your B-roll folder, e.g. D:\\Stock Footage" value="${esc(st.broll_folder || "")}">
        <button class="btn" onclick="pickBroll()">${ICON.folder || ""}Choose folder</button>
        <button class="btn primary" onclick="saveBroll({broll_folder:$('brollpath').value.trim()})">Save</button></div>
      <div class="small muted" style="margin-top:8px">${st.broll_folder ? `<b>${st.broll_folder_clips}</b> video clip(s) found in your folder (sub-folders too). Clips are picked at random; a file whose name matches the scene (e.g. <span class="mono">police car.mp4</span>) is picked first.` : "Attach a folder with your own B-roll clips (any names, any sub-folders). The styles pick clips from it at random."}</div>
    </section>
    <section class="card"><h2 style="display:block;width:100%">Media library <span class="small muted">(B-roll, music, SFX for the documentary styles)</span></h2>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
        <input id="libpath" style="flex:1;min-width:260px" placeholder="D:\\HLabsLibrary" value="${esc(st.media_library || "")}">
        <button class="btn primary" onclick="saveLib()">Save folder</button>
      ${lib ? `<div class="libwrap">
        <div class="actions" style="justify-content:flex-start;margin-top:12px">
          <button class="btn primary" onclick="fetchStock()" ${stock.running || !stockKey ? "disabled" : ""}>${stock.running ? "Downloading B-roll..." : "Fill empty B-roll folders from Pexels / Pixabay"}</button>
          <label class="small">clips per folder <input id="stockcount" type="number" min="1" max="40" value="8" style="width:64px"></label>
          ${stockKey ? "" : '<span class="small badtext">Add a Pexels or Pixabay key above first.</span>'}</div>
        ${(stock.log || []).length ? `<pre class="logbox">${esc(stock.log.join("\n"))}</pre>` : ""}
        <h3 class="small muted" style="margin-top:14px">B-roll (stock footage)</h3><div class="libgrid">${grid(lib.broll)}</div>
        <h3 class="small muted">Music <span class="muted">- add your own files to music\\&lt;folder&gt;</span></h3><div class="libgrid">${grid(lib.music)}</div>
        <h3 class="small muted">Sound effects <span class="muted">- add your own files to sfx\\&lt;folder&gt;</span></h3><div class="libgrid">${grid(lib.sfx)}</div></div>`
      : '<div class="small muted" style="margin-top:10px">Pick a folder (a full path). The broll, music and sfx folders are created inside it.</div>'}
    </section>
  </section></div>`;
  clearTimeout(renderSettings.t);
  if (stock.running) renderSettings.t = setTimeout(async () => { if (S.view === "settings") { S.settings.stock = await api("/api/stock");
    if (!S.settings.stock.running) S.settings = await api("/api/settings"); renderSettings(); } }, 2000);
}
/* ------------------------------------------------------------------ JSF Labs page (2026-12-17): its own section in the menu.
   Key, check, every channel's voice id, clone a voice, my cloned voices, the voice catalog. Voice ids are saved on this PC. */
function jsfRender() { if (S.view === "jsf") renderJsf(); else if (S.view === "settings") renderSettings(); }
async function loadJsf() {
  if (!S.settings) $("view").innerHTML = `<header class="top"><h1>JSF Labs voices</h1></header><div class="empty">Loading...</div>`;
  S.settings = await api("/api/settings"); renderJsf();
  const k = (S.settings.keys || []).find((x) => x.id === "jsflabs");
  if (k && k.set && !S.jsfCheck) checkJsf();
}
function renderJsf() {
  const st = S.settings; if (!st) return;
  const key = (st.keys || []).find((k) => k.id === "jsflabs") || { set: false };
  const jsfKey = !!key.set, dis = jsfKey ? "" : "disabled";
  const opts = (S.jsfClones || []).map((v) => `<option value="${esc(v.voice_id)}">My clone: ${esc(v.name)} · ${esc(v.gender)}</option>`).join("")
    + (S.jsfVoices || []).map((v) => `<option value="${esc(v.voice_id)}">${esc(v.name)} · ${esc(v.gender)} · ${esc(v.locale)}</option>`).join("");
  const row = (c) => `<div class="keyrow">
      <div><b>${esc(c.name)}</b><div class="small muted mono">${esc(c.id)}${c.source ? " · " + esc(c.source) : ""}</div></div>
      <span class="${c.voice_id ? "good" : "badtext"}" style="min-width:70px">${c.voice_id ? "✓ Set" : "No voice"}</span>
      <input type="text" id="voice_${esc(c.id)}" list="jsfvoices" placeholder="jsf_default_... or a clone jsf_..." value="${esc(c.voice_id || "")}" autocomplete="off" spellcheck="false">
      <button class="btn primary" onclick="saveVoice('${esc(c.id)}')">Save</button></div>`;
  const use = (id) => `<button class="btn sm" onclick="copy('${esc(id)}')">Copy id</button>`;
  const cf = S.cf || (S.cf = { name: "", gender: "Male", lang: "en" });
  $("view").innerHTML = `
  <header class="top"><h1>JSF Labs voices</h1><span class="muted small">The AI voice of every channel. The key and the voice ids stay on this PC.</span></header>
  <div class="content"><section class="col-main">
    <section class="card"><h2 style="display:block;width:100%">1 · JSF Labs key</h2>
      <div class="keyrow">
        <div><b>JSF Labs API key</b> <span class="chip">needed</span><div class="small muted">Starts with jsf_. Copy it from your JSF Labs dashboard.</div></div>
        <span class="${jsfKey ? "good" : "badtext"}" style="min-width:70px">${jsfKey ? "✓ Set" : "Not set"}</span>
        <input type="password" id="key_jsflabs" placeholder="${jsfKey ? "paste a new key to replace" : "paste key (jsf_...)"}" autocomplete="off" spellcheck="false">
        <button class="btn primary" onclick="saveKey('jsflabs')">Save</button>
        ${jsfKey ? `<button class="btn" onclick="clearKey('jsflabs')">Remove</button>` : ""}</div>
      <div style="display:flex;gap:10px;align-items:center;margin-top:10px">
        <button class="btn" onclick="checkJsf()" ${dis}>Check key</button>
        ${S.jsfCheck ? `<span class="small ${S.jsfCheck.ok ? "good" : "badtext"}">${S.jsfCheck.ok ? "✓ " : ""}${esc(S.jsfCheck.message)}</span>`
          : `<span class="small muted">${jsfKey ? "Free check - costs no characters." : "Save the key first."}</span>`}</div>
    </section>

    <section class="card"><h2 style="display:block;width:100%">2 · Clone a voice <span class="small muted">(free on JSF Labs, unlimited clones)</span></h2>
      <div class="small muted" style="margin:4px 0 10px">Sample: <b>one voice only, 10-30 s, clean</b> (no music, no noise, no second speaker). WAV / MP3 / any audio or video file - the first 30 s are used.
        JSF Labs needs at least 10,000 characters left on the key to clone.</div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
        <input type="file" id="clonefile" accept="audio/*,video/*">
        <input type="text" id="clonename" placeholder="Voice name, e.g. SF Narrator" maxlength="80" style="min-width:220px" value="${esc(cf.name)}" oninput="S.cf.name=this.value">
        <select id="clonegender" onchange="S.cf.gender=this.value">${["Male", "Female", "Neutral", "Unspecified"].map((g) => `<option ${cf.gender === g ? "selected" : ""}>${g}</option>`).join("")}</select>
        <select id="clonelang" onchange="S.cf.lang=this.value">${[["en", "English"], ["ur", "Urdu"], ["hi", "Hindi"], ["ar", "Arabic"], ["es", "Spanish"]].map(([k, t]) => `<option value="${k}" ${cf.lang === k ? "selected" : ""}>${t}</option>`).join("")}</select></div>
      <label class="small" style="display:block;margin:12px 0"><input type="checkbox" id="cloneok"> I have the right to clone this voice (my own voice, or the speaker agreed). Never a real person without permission.</label>
      <div style="display:flex;gap:10px;align-items:center"><button class="btn primary" onclick="cloneVoice()" ${jsfKey && !S.cloning ? "" : "disabled"}>${S.cloning ? "Cloning... (up to a minute)" : "Clone voice"}</button>
      ${jsfKey ? "" : '<span class="small badtext">Save the JSF Labs key in step 1 first.</span>'}</div>
      ${S.cloned ? `<div class="attn" style="margin-top:12px"><span class="dot" style="background:var(--ok)"></span><div><b>Cloned: ${esc(S.cloned.name)}</b>
        <div class="small"><span class="mono">${esc(S.cloned.voice_id)}</span> (${S.cloned.seconds} s sample) ${use(S.cloned.voice_id)} - pick it for a channel in step 3.</div></div></div>` : ""}
    </section>

    <section class="card"><h2 style="display:block;width:100%">3 · Channel voices <span class="small muted">(the voice of each channel's voice-over)</span></h2>
      <div class="small muted" style="margin:4px 0 10px">Click a box and pick a voice (your clones + the loaded catalog), or paste an id, then Save. Saved on this PC only - set it on each PC.
        A channel with no voice uses the ai33 backup (if its key is set) or this PC's local voice.</div>
      <datalist id="jsfvoices">${opts}</datalist>
      ${(st.voices || []).map(row).join("")}
    </section>

    <section class="card"><h2 style="display:block;width:100%">4 · My cloned voices ${S.jsfClones ? `<span class="small muted">(${S.jsfClones.length})</span>` : ""}</h2>
      <div style="display:flex"><button class="btn" onclick="loadJsfClones()" ${dis}>${S.jsfClones ? "Refresh" : "Show my cloned voices"}</button></div>
      ${S.jsfClones ? (S.jsfClones.length ? `<div class="tablewrap" style="margin-top:10px"><table><thead><tr><th>Name</th><th>Voice id</th><th>Gender</th><th>Language</th><th></th></tr></thead><tbody>
        ${S.jsfClones.map((v) => `<tr><td>${esc(v.name)}</td><td class="mono">${esc(v.voice_id)}</td><td>${esc(v.gender)}</td><td>${esc(v.language)}</td><td>${use(v.voice_id)}</td></tr>`).join("")}</tbody></table></div>`
        : '<div class="small muted" style="margin-top:10px">No cloned voices yet - clone one in step 2.</div>') : ""}
    </section>

    <section class="card"><h2 style="display:block;width:100%">5 · JSF Labs voice catalog <span class="small muted">(ready-made voices, free to list)</span></h2>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
        <select id="jsflang">${[["en", "English"], ["ur", "Urdu"], ["hi", "Hindi"], ["ar", "Arabic"], ["es", "Spanish"], ["", "All languages"]].map(([k, t]) =>
          `<option value="${k}" ${(S.jsfLang ?? "en") === k ? "selected" : ""}>${t}</option>`).join("")}</select>
        <select id="jsfgender">${[["", "Any voice"], ["male", "Male"], ["female", "Female"]].map(([k, t]) =>
          `<option value="${k}" ${(S.jsfGender || "") === k ? "selected" : ""}>${t}</option>`).join("")}</select>
        <button class="btn" onclick="loadJsfVoices()" ${dis}>${S.jsfLoading ? "Loading..." : "Load voices"}</button>
        ${S.jsfVoices ? `<span class="small muted">${S.jsfVoices.length} voices - they are in the channel boxes of step 3 too</span>` : ""}</div>
      ${S.jsfVoices && S.jsfVoices.length ? `<div class="tablewrap" style="margin-top:10px;max-height:420px;overflow:auto"><table><thead><tr><th>Name</th><th>Voice id</th><th>Gender</th><th>Locale</th><th></th></tr></thead><tbody>
        ${S.jsfVoices.map((v) => `<tr><td>${esc(v.name)}</td><td class="mono">${esc(v.voice_id)}</td><td>${esc(v.gender)}</td><td>${esc(v.locale)}</td><td>${use(v.voice_id)}</td></tr>`).join("")}</tbody></table></div>` : ""}
    </section>
  </section></div>`;
}
async function checkJsf() {
  S.jsfCheck = { ok: false, message: "checking..." }; jsfRender();
  S.jsfCheck = await api("/api/jsf-check"); jsfRender();
}
async function loadJsfClones() {
  const r = await api("/api/jsf-clones");
  if (r.error) return toast(r.error);
  S.jsfClones = r.voices; jsfRender(); toast(`${r.voices.length} cloned voice(s)`);
}
async function cloneVoice() {
  const f = $("clonefile").files[0], name = $("clonename").value.trim();
  if (!f) return toast("Choose the voice sample file first");
  if (name.length < 2) return toast("Give the voice a name");
  if (!$("cloneok").checked) return toast("Tick the permission box first");
  if (f.size > 200 * 1024 * 1024) return toast("That file is too big - use a short audio clip");
  S.cloning = true; S.cloned = null; jsfRender();
  try {
    const up = await fetch("/api/upload-file?name=" + encodeURIComponent(f.name), { method: "PUT", body: f });
    const u = await up.json();
    if (u.error) throw new Error(u.error);
    const r = await api("/api/jsf-clone", { file: f.name, name, gender: S.cf.gender, language: S.cf.lang, consent: true });
    if (r.error) throw new Error(r.error);
    S.cloned = r; S.cf.name = ""; toast("Voice cloned");
    try { const c = await api("/api/jsf-clones"); if (!c.error) S.jsfClones = c.voices; } catch (e) {}
  } catch (e) { toast(String(e.message || e)); }
  S.cloning = false; jsfRender();
}
async function loadJsfVoices() {
  S.jsfLang = $("jsflang").value; S.jsfGender = $("jsfgender").value; S.jsfLoading = true; jsfRender();
  const r = await api(`/api/jsf-voices?language=${encodeURIComponent(S.jsfLang)}&gender=${encodeURIComponent(S.jsfGender)}`);
  S.jsfLoading = false;
  if (r.error) { jsfRender(); return toast(r.error); }
  S.jsfVoices = r.voices; jsfRender(); toast(`${r.voices.length} JSF Labs voices`);
}
async function saveVoice(id) {
  const r = await api("/api/voices", { style: id, voice_id: $("voice_" + id).value.trim() });
  if (r.error) return toast(r.error);
  S.settings.voices = r.voices; jsfRender(); toast("Voice saved for this channel");
}
async function saveKey(id) {
  const v = $("key_" + id).value.trim(); if (!v) return toast("Paste the key first");
  const r = await api("/api/keys", { id, value: v });
  if (r.error) return toast(r.error);
  S.settings.keys = r.keys; if (id === "jsflabs") S.jsfCheck = null; jsfRender(); toast("Key saved"); refresh();
  if (id === "jsflabs" && S.view === "jsf") checkJsf();
}
async function clearKey(id) {
  if (!confirm("Remove this key from this PC?")) return;
  const r = await api("/api/keys", { id, value: "" }); S.settings.keys = r.keys; S.jsfCheck = null; jsfRender(); toast("Key removed"); refresh();
}
async function saveLib() {
  const r = await api("/api/settings", { media_library: $("libpath").value.trim() });
  if (r.error) return toast(r.error);
  S.settings = r; renderSettings(); toast("Library folder saved");
}
async function saveBroll(body) {
  const r = await api("/api/settings", body);
  if (r.error) return toast(r.error);
  S.settings = r; renderSettings(); toast("B-roll setting saved");
}
async function pickFolderFor(k) {
  toast("A folder window opened on this PC");
  const r = await api("/api/pick", { folder: true });
  if (r.path) { S.nr.folders = Object.assign(S.nr.folders || {}, { [k]: r.path }); renderNew(); }
}
async function pickBroll() {
  toast("A folder window opened on this PC");
  const r = await api("/api/pick", { folder: true });
  if (r.path) saveBroll({ broll_folder: r.path });
}
async function fetchStock() {
  const r = await api("/api/stock", { count: +($("stockcount").value || 8) });
  if (r.error) return toast(r.error);
  S.settings.stock = r; renderSettings();
}

/* ------------------------------------------------------------------ library */
async function loadLibrary() { $("view").innerHTML = `<header class="top"><h1>Library</h1></header><div class="empty">Loading...</div>`; S.lib = await api("/api/library"); renderLibrary(); }
let LIBF = { tab: "ready", style: "" };
function vMatches(v, run) {
  if (LIBF.style && run.style !== LIBF.style) return false;
  const up = v.upload && v.upload.uploaded;
  if (LIBF.tab === "ready") return !up && v.kind === "video";
  if (LIBF.tab === "uploaded") return !!up;
  if (LIBF.tab === "clips") return v.kind === "clip";
  return LIBF.tab === "all";
}
function renderLibrary() {
  renderSide();
  const runs = S.lib || [];
  const all = runs.flatMap((r) => r.videos.map((v) => ({ v, r })));
  const n = { ready: all.filter(({ v }) => !(v.upload && v.upload.uploaded) && v.kind === "video").length, uploaded: all.filter(({ v }) => v.upload && v.upload.uploaded).length,
    clips: all.filter(({ v }) => v.kind === "clip").length, review: runs.reduce((a, r) => a + r.review.length, 0), all: all.length };
  const styles = [...new Set(runs.map((r) => r.style).filter(Boolean))];
  const tab = (k, t) => `<button type="button" role="tab" class="btn sm" aria-selected="${LIBF.tab === k}" style="${LIBF.tab === k ? "background:#0F1115;color:#fff;border-color:#0F1115" : ""}" onclick="LIBF.tab='${k}';renderLibrary()">${t} · ${n[k]}</button>`;
  const sel = S.sel && all.find(({ v }) => v.rel === S.sel);
  const body = LIBF.tab === "review"
    ? runs.filter((r) => r.review.length).map((r) => `<div class="runhead"><h2>${esc(r.run)}</h2><span class="muted small">${esc(r.style)}</span></div>
        <div class="lib-grid">${r.review.map((c) => `<article class="vcard" style="cursor:default;border-style:dashed"><div class="vbody"><b>${esc(c.name)} · ${esc(c.in)}-${esc(c.out)}</b><span class="small muted">${esc(c.why || "set aside by the brain")}</span></div></article>`).join("")}</div>`).join("")
    : runs.map((r) => { const vs = r.videos.filter((v) => vMatches(v, r)); if (!vs.length) return "";
        return `<div class="runhead"><h2>${esc(r.run)}</h2><span class="muted small">${esc(r.style || "")}${r.mode ? " · " + esc(MODES[r.mode] || r.mode) : ""} · ${esc(r.time)}</span>
          <button class="btn sm" onclick="openOut('${esc(r.run)}')">${ICON.folder}Folder</button></div>
          <div class="lib-grid">${vs.map((v) => `<button type="button" class="vcard" aria-pressed="${S.sel === v.rel}" onclick="pickVideo('${esc(v.rel)}')">
            <div class="thumb">${v.thumb ? `<img alt="" src="/files/${encodeURI(v.thumb)}" loading="lazy">` : ""}${v.rank ? `<span class="rank">#${v.rank}</span>` : ""}<span class="len">${hms(v.length)}</span></div>
            <div class="vbody"><b>${esc(v.title)}</b><span>${v.qc_ok ? '<span class="chip ok">QC OK</span>' : `<span class="chip warn" title="${esc(v.qc_note)}">QC check</span>`}
              ${v.upload && v.upload.uploaded ? '<span class="chip">Uploaded</span>' : ""}${v.kind === "clip" ? '<span class="chip">Clip</span>' : ""}</span></div></button>`).join("")}</div>`; }).join("");
  $("view").innerHTML = `
  <header class="top"><h1>Library</h1>
    <div role="tablist" aria-label="Filter" class="actions" style="justify-content:flex-start;margin-left:12px">${tab("ready", "Ready to upload")}${tab("uploaded", "Uploaded")}${tab("review", "Needs review")}${tab("clips", "Clips")}${tab("all", "All")}</div>
    <label class="spacer muted" style="display:flex;align-items:center;gap:8px">Template <select onchange="LIBF.style=this.value;renderLibrary()" style="height:34px;border:1px solid var(--line);border-radius:7px;padding:0 8px">
      <option value="">All templates</option>${styles.map((s) => `<option ${LIBF.style === s ? "selected" : ""}>${esc(s)}</option>`).join("")}</select></label>
    <button class="btn" onclick="loadLibrary()">Refresh</button></header>
  <div class="content">
    <section class="col-main">${body || `<div class="card empty">Nothing here yet.</div>`}</section>
    <aside class="col-side">${sel ? kitHtml(sel.v) : `<section class="card"><h2>Upload kit</h2><span class="muted">Pick a video to copy its titles and description and tick off the upload.</span></section>`}</aside>
  </div>`;
  if (sel) loadMeta(sel.v);
}
function kitHtml(v) {
  const up = v.upload || {};
  const box = (k, t) => `<label class="check"><input type="checkbox" ${up[k] ? "checked" : ""} onchange="saveCheck('${esc(v.rel)}','${k}',this.checked)">${t}</label>`;
  return `<section class="card"><div style="display:flex;align-items:center;gap:8px"><h2>${v.rank ? "#" + v.rank + " · " : ""}Upload kit</h2><span class="spacer small muted mono">${hms(v.length)}</span></div>
    ${v.titles.length ? `<div style="display:flex;flex-direction:column;gap:8px"><span class="small muted" style="font-weight:600">TITLES · upload with the first, swap at 48 h if CTR is under 5%</span>
      ${v.titles.map((t, i) => `<div class="titlebox ${i === 0 ? "primary" : ""}"><span>${esc(t)}</span><button class="btn sm" aria-label="Copy title ${i + 1}" onclick='copy(${JSON.stringify(t).replace(/'/g, "&#39;")})'>Copy</button></div>`).join("")}</div>` : ""}
    ${v.thumb_text ? `<div class="kv"><span>Thumbnail text</span><span style="font-weight:600">${esc(v.thumb_text)}</span></div>` : ""}
    <div style="display:flex;flex-direction:column;gap:8px"><span class="small muted" style="font-weight:600">${v.kind === "clip" ? "EDITOR GUIDE" : "DESCRIPTION, CHAPTERS, TAGS"}</span>
      <div class="textdump" id="metatext">Loading...</div>
      <button class="btn" onclick="copy(document.getElementById('metatext').textContent)">Copy all</button></div>
    <fieldset><legend>UPLOAD CHECKLIST</legend>${box("uploaded", "Video uploaded")}${box("thumbnail", "Thumbnail set")}${box("description", "Description + chapters pasted")}${box("pinned", "Pinned comment posted")}</fieldset>
    <div class="actions" style="justify-content:flex-start"><button class="btn primary" onclick="markUploaded('${esc(v.rel)}')">Mark as uploaded</button>
      <button class="btn" onclick="openOut('${esc(v.rel)}')">${ICON.folder}Open folder</button></div></section>`;
}
function pickVideo(rel) { S.sel = rel; renderLibrary(); }
async function loadMeta(v) {
  const r = await api(`/api/text?rel=${encodeURIComponent(v.rel + "/" + v.meta_file)}`);
  const el = $("metatext"); if (el) el.textContent = r.text || "(no file)";
}
function findVideo(rel) { for (const r of S.lib || []) for (const v of r.videos) if (v.rel === rel) return v; return null; }
async function saveCheck(rel, k, val) { const v = findVideo(rel); v.upload = Object.assign({}, v.upload, { [k]: val }); await api("/api/upload", { rel, checks: v.upload }); }
async function markUploaded(rel) { const v = findVideo(rel); v.upload = { uploaded: true, thumbnail: true, description: true, pinned: true }; await api("/api/upload", { rel, checks: v.upload }); toast("Marked as uploaded"); renderLibrary(); }

/* ------------------------------------------------------------------ polling */
async function refresh() {
  try { S.snap = await api("/api/state"); } catch (e) { return; }
  if (S.logFor) { try { S.logText = (await api(`/api/log?id=${S.logFor}${S.logEv ? "&events=1" : ""}`)).log || []; } catch (e) { /* keep */ } }
  if (S.view === "queue") render(); else renderSide();
}
/* ------------------------------------------------------------------ update from the Studio (2026-11-23) */
// Update button: the Studio server exits, the window ("H Labs Studio.bat") runs the normal update + smoke test and starts the
// Studio again; this page waits, reconnects and shows old -> new version with the list of changes.
const UPD = { busy: false, since: 0, checking: false };
async function loadVersion() { try { S.ver = await api("/api/version"); } catch (e) { /* server restarting */ } renderSide(); return S.ver; }
function verLine(v) { return v ? `v${esc(v.version)} <span class="mono">(${esc(v.commit || "?")})</span>` : "…"; }
// this PC's own read-only key to the private H-Labs repo (ucf/access.py)
const ACC = { st: null, busy: false };
function accessCard() {
  if (!ACC.st && !ACC.busy) { ACC.busy = true; api("/api/access").then((r) => { ACC.st = r; ACC.busy = false; if (S.view === "settings") renderSettings(); }); }
  const a = ACC.st || {};
  return `<section class="card"><h2 style="display:block;width:100%">GitHub access (this PC: ${esc(a.pc || "...")})</h2>
    <p class="small muted">H-Labs is private: every PC updates with its OWN key. Make it here once, then add the key on GitHub:
      H-Labs &gt; Settings &gt; Deploy keys &gt; Add, title <b>${esc(a.pc || "")}</b>, <b>Allow write access OFF</b>.
      A lost PC or someone who leaves: delete only that key on GitHub.</p>
    <div style="display:flex;gap:10px;flex-wrap:wrap;margin:10px 0">
      <button class="btn primary" onclick="accessAct('make')" ${ACC.busy ? "disabled" : ""}>${a.key ? "Use this PC's key" : "Make this PC's key"}</button>
      <button class="btn" onclick="accessAct('test')" ${ACC.busy || !a.key ? "disabled" : ""}>Test access</button></div>
    ${a.public_key ? `<div class="small muted">Key to paste on GitHub:</div><div class="titlebox"><span class="mono" style="word-break:break-all;font-size:12px">${esc(a.public_key)}</span>
      <button class="btn sm" onclick='copy(${JSON.stringify(a.public_key)})'>Copy</button></div>` : ""}
    ${a.message ? `<div class="small ${a.ok ? "good" : "badtext"}" style="margin-top:8px">${a.ok ? "✓ " : ""}${esc(a.message)}</div>` : ""}</section>`;
}
async function accessAct(action) {
  ACC.busy = true; renderSettings();
  try { ACC.st = await api("/api/access", { action }); } catch (e) { ACC.st = Object.assign(ACC.st || {}, { ok: false, message: String(e) }); }
  ACC.busy = false; renderSettings();
}
function updateCard() {
  const v = S.ver || {}, c = v.check, last = v.last_update, running = S.snap && S.snap.running;
  const changes = (list) => (list || []).length ? `<ul class="chg">${list.map((x) => `<li><span class="mono">${esc(x.commit)}</span> ${esc(x.text)}</li>`).join("")}</ul>` : "";
  return `<section class="card" id="updcard"><h2 style="display:block;width:100%">H Labs version</h2>
    <div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap"><span style="font-size:20px;font-weight:700">${verLine(v)}</span>
      <button class="btn" onclick="checkUpdate()" ${UPD.checking ? "disabled" : ""}>${UPD.checking ? "Checking..." : "Check for updates"}</button>
      <button class="btn primary" onclick="doUpdate()" ${running || !v.can_update ? "disabled" : ""}>Update now</button></div>
    ${running ? '<div class="small" style="color:var(--warn-ink)">A stream is being made - update when the queue is idle.</div>' : ""}
    ${v.can_update && !v.restart_ok ? `<div class="small" style="color:var(--warn-ink)">This Studio was not opened with <b>H Labs Studio.bat</b> (or menu 0): close it and open it that way once, then this button works.</div>` : ""}
    ${c ? (c.ok ? (c.behind ? `<div style="margin-top:10px"><b>${c.behind} new change${c.behind > 1 ? "s" : ""}</b> waiting${c.remote_version ? ` (v${esc(c.remote_version)})` : ""}:</div>${changes(c.changes)}`
      : `<div class="small good" style="margin-top:8px">✓ This PC has the newest code.</div>`) : `<div class="small badtext" style="margin-top:8px">${esc(c.error)}</div>`) : ""}
    ${last ? `<div class="lastupd"><b>Last update (${esc(last.finished || "")}):</b> ${last.not_applied ? `<span class="badtext">did NOT apply - still ${last.not_applied.behind} change(s) behind${(last.not_applied.edited || []).length ? " (edited here: " + last.not_applied.edited.map(esc).join(", ") + ")" : ""}</span>` : last.changed ? `v${esc(last.from_version)} (${esc(last.from_commit)}) → <b>v${esc(last.to_version)} (${esc(last.to_commit)})</b>` : `no new code - already up to date (v${esc(last.to_version)})`}
      ${last.smoke ? (last.smoke.fails.length ? `<div class="small badtext">Smoke test: FAILED ${esc(last.smoke.fails.join(", "))} - see the Studio window</div>` : '<div class="small good">Smoke test passed - this PC makes videos.</div>') : ""}
      ${changes(last.changes)}</div>` : ""}
  </section>`;
}
async function checkUpdate() {
  UPD.checking = true; renderSettings();
  try { const r = await api("/api/update-check", {}); S.ver = Object.assign(S.ver || {}, { check: r }); } finally { UPD.checking = false; renderSettings(); }
}
async function doUpdate() {
  if (!confirmBox("Update H Labs now? The Studio restarts (about 3-6 minutes: newest code, packages, smoke test). The queue waits.")) return;
  const r = await api("/api/update", {}).catch(() => ({ error: "no answer from the Studio" }));
  if (r.error) return toast(r.error);
  UPD.busy = true; UPD.since = Date.now(); showUpdating();
  setTimeout(waitBack, 6000);
}
function confirmBox(msg) { try { return window.confirm(msg); } catch (e) { return true; } }
function showUpdating(extra) {
  let o = $("updlayer");
  if (!o) { o = document.createElement("div"); o.id = "updlayer"; document.body.appendChild(o); }
  const mins = Math.floor((Date.now() - UPD.since) / 60000);
  o.innerHTML = `<div class="updbox"><div class="spin"></div><h2>Updating H Labs…</h2>
    <p>Getting the newest code, packages and yt-dlp, then the smoke test. The Studio window shows every step. This page reconnects by itself.</p>
    <p class="small muted">${mins} min so far${extra ? " · " + esc(extra) : ""}</p></div>`;
}
async function waitBack() {
  if (!UPD.busy) return;
  try {
    const r = await fetch("/api/ping", { cache: "no-store" });
    if (r.ok) {
      const v = await api("/api/version");
      if (v.last_update && v.last_update.finished && !v.last_update.seen && Date.now() - UPD.since > 8000) {
        UPD.busy = false; S.ver = v; $("updlayer") && $("updlayer").remove();
        showUpdateResult(v.last_update); return;
      }
    }
  } catch (e) { /* down while updating: expected */ }
  showUpdating(); if (Date.now() - UPD.since < 30 * 60000) setTimeout(waitBack, 3000);
  else showUpdating("taking long - look at the Studio window");
}
function showUpdateResult(u) {
  let o = $("updlayer"); if (!o) { o = document.createElement("div"); o.id = "updlayer"; document.body.appendChild(o); }
  const na = u.not_applied;
  o.innerHTML = `<div class="updbox"><h2${na ? ' class="badtext"' : ""}>${na ? "✗ The update did NOT apply" : u.changed ? "✓ H Labs updated" : "Already up to date"}</h2>
    ${na ? `<p class="badtext">This PC is still ${na.behind} change(s) behind GitHub. ${(na.edited || []).length
      ? `These files of the H Labs folder were edited on this PC and block the update: <b>${na.edited.map(esc).join(", ")}</b>. Undo those edits (own settings belong in config.local.json) and press Update again.`
      : "GitHub could not be reached or git stopped - check the internet and press Update again."} The Studio window shows git's own message.</p>` : ""}
    <p style="font-size:18px">${u.changed ? `v${esc(u.from_version)} <span class="mono">(${esc(u.from_commit)})</span> → <b>v${esc(u.to_version)} <span class="mono">(${esc(u.to_commit)})</span></b>` : `v${esc(u.to_version)} (${esc(u.to_commit)})`}</p>
    ${u.smoke ? (u.smoke.fails.length ? `<p class="badtext">Smoke test FAILED: ${esc(u.smoke.fails.join(", "))}. The Studio window says how to fix it (Settings → Undo is menu u in H Labs.bat).</p>` : '<p class="good">Smoke test passed - this PC makes videos.</p>') : ""}
    ${(u.changes || []).length ? `<div style="text-align:left"><b>What changed:</b><ul class="chg">${u.changes.map((x) => `<li>${esc(x.text)}</li>`).join("")}</ul></div>` : ""}
    <button class="btn primary lg" onclick="closeUpdateResult()">OK</button></div>`;
}
async function closeUpdateResult() { $("updlayer") && $("updlayer").remove(); await api("/api/update-seen", {}); location.reload(); }

(async function start() {
  S.styles = await api("/api/styles").catch(() => []);
  S.judges = await api("/api/judges").catch(() => []);
  const v = await loadVersion();
  if (v && v.last_update && !v.last_update.seen) showUpdateResult(v.last_update);
  api("/api/update-check", {}).then((c) => { if (S.ver) { S.ver.check = c; renderSide(); } }).catch(() => {});
  await refresh(); route();
  setInterval(refresh, 2000);
})();

/* ------------------------------------------------------------------ Sovereign Files v11 (2026-12-17)
   One case per video from a job folder: hearing video + Step 2 cut list + Step 4 script (+ fact sheet, titles).
   The flow is the channel doc's master prompt: paste it in Claude with the transcript, type NEXT for each step. */
const SF = { list: null, job: null, sel: "", poll: null, busy: false };
const SF_BOX = [
  ["cuts", "Step 2 · Cut list", "Paste the CUT LIST table and the REMOVE list exactly as Claude gives them. The script's [CLIP n] reads IN / OUT from here.", 8],
  ["script", "Step 4 · Script", "V1, V2 ... narration blocks and the tags [CLIP n] [LABEL: Month Year, Place] [KEY] [SENTENCE: exact words] [BROLL: source] [BLUR a to b: what], ending with [END].", 14],
  ["facts", "Step 3 · Fact sheet (Full Story)", "The fact sheet with sources. LABEL dates / places and CHARGE statutes must be in here. A Hearing Cut can leave the hearing facts here.", 6],
  ["titles", "Step 5 · Titles", "One title a line - each is checked: Judge Boyd in the first 45 characters, 55-80 characters, one CAPS word, (Full Story) only on a Full Story, no banned words.", 3],
];
async function loadSf(name) {
  if (name !== undefined) SF.sel = name;
  const r = await api("/api/sf");
  SF.list = r.jobs || []; SF.status = r;
  if (!SF.sel && SF.list.length) SF.sel = SF.list[0].name;
  SF.job = SF.sel ? await api("/api/sf?name=" + encodeURIComponent(SF.sel)) : null;
  if (SF.job && SF.job.error) SF.job = null;
  renderSf(); sfPoll();
}
function sfPoll() {
  clearTimeout(SF.poll);
  if (!(SF.status && SF.status.running) && !(SF.job && SF.job.running)) return;
  SF.poll = setTimeout(async () => {
    if (S.view !== "sf") return;
    const st = await api("/api/sf"); SF.status = st;
    if (SF.job && st.job === SF.job.name) Object.assign(SF.job, { running: st.running, log: st.log, exit: st.exit, action: st.action });
    if (!st.running && SF.job) SF.job = await api("/api/sf?name=" + encodeURIComponent(SF.job.name));
    renderSfRun(); sfPoll();
  }, 2000);
}
function sfField(id) { const e = $(id); return e ? e.value : undefined; }
function sfCollect() {
  const d = { name: SF.job ? SF.job.name : (sfField("sfnew") || "").trim(), variant: sfField("sfvariant"), date: sfField("sfdate"), defendant: sfField("sfdef") };
  for (const [k] of SF_BOX) { const v = sfField("sf_" + k); if (v !== undefined) d[k] = v; }
  return d;
}
async function sfSave(extra, quiet) {
  const d = Object.assign(sfCollect(), extra || {});
  if (!d.name) return toast("Type a job name first");
  const r = await api("/api/sf", d);
  if (r.error) { toast(r.error); return null; }
  SF.job = r; SF.sel = r.name;
  const l = await api("/api/sf"); SF.list = l.jobs || [];
  if (!quiet) toast("Saved");
  renderSf(); return r;
}
async function sfNew() {
  const n = (sfField("sfnew") || "").trim();
  if (!n) return toast("Type a name, e.g. 2026-12-18 Smith HC");
  SF.job = null; SF.sel = n;
  await sfSave({ name: n, variant: sfField("sfvariant") || "hearing_cut", date: new Date().toISOString().slice(0, 10), defendant: "" });
}
async function sfPick(kind) {
  if (!SF.job) return toast("Make or open a job first");
  toast("A file window opened on this PC ...");
  const r = await api("/api/pick", {});
  if (!r.path) return;
  await sfSave(kind === "video" ? { video: r.path } : { transcript_file: r.path });
}
async function sfRun(action) {
  if (!SF.job) return;
  if (!(await sfSave(null, true))) return;
  const confirm_tts = !!($("sfconfirm") && $("sfconfirm").checked);
  const r = await api("/api/sf-run", { name: SF.job.name, action, confirm_tts });
  if (r.error) return toast(r.error);
  Object.assign(SF.job, r); SF.status = r; renderSfRun(); sfPoll();
}
async function sfCopyPrompt() {
  const r = await api("/api/sf-prompt" + (SF.job ? "?name=" + encodeURIComponent(SF.job.name) : ""));
  if (r.error) return toast(r.error);
  copy(r.text);
  if (SF.job && !SF.job.transcript) toast("Copied - the transcript is not in it yet: press Make transcript first, or paste it yourself");
}
function renderSfRun() {
  const box = $("sfrun"); if (!box || !SF.job) return;
  const j = SF.job, mine = j.job === j.name || SF.status && SF.status.job === j.name;
  const busy = j.running, other = SF.status && SF.status.running && SF.status.job !== j.name;
  const ACT = { transcript: "Making the transcript", check: "Checking", test: "Rendering the 60 s test", render: "Rendering the full video" };
  box.innerHTML = `
    <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
      <button class="btn" onclick="sfRun('check')" ${busy || other ? "disabled" : ""}>Check</button>
      <button class="btn" onclick="sfRun('test')" ${busy || other ? "disabled" : ""}>60 s test render</button>
      <button class="btn primary" onclick="sfRun('render')" ${busy || other ? "disabled" : ""}>Render full video</button>
      <label class="small"><input type="checkbox" id="sfconfirm"> Sardar OK'd voice over 5,000 characters</label>
      <span class="small muted">${busy ? esc(ACT[j.action] || j.action) + " ..." : other ? "busy with " + esc(SF.status.job) : ""}</span></div>
    ${mine && j.log && j.log.length ? `<pre class="mono small" style="margin-top:10px;max-height:300px;overflow:auto;white-space:pre-wrap">${esc(j.log.join("\n"))}</pre>` : ""}
    ${!busy && mine && j.exit != null ? `<div class="small ${j.exit === 0 ? "good" : "badtext"}" style="margin-top:6px">${j.exit === 0 ? "✓ done" : "stopped - read the lines above (exit " + j.exit + ")"}</div>` : ""}
    ${(j.outputs || []).length ? `<div style="margin-top:12px"><b>Videos</b>${j.outputs.map((o) => `<div class="small"><a href="/files/${o.rel.split("/").map(encodeURIComponent).join("/")}" target="_blank">${esc(o.name)}</a> <span class="muted">${o.mb} MB</span></div>`).join("")}</div>` : ""}`;
}
function renderSf() {
  if (S.view !== "sf") return;
  renderSide();
  const j = SF.job, m = (j && j.meta) || {};
  const jobs = SF.list || [];
  const opt = jobs.map((x) => `<option value="${esc(x.name)}" ${j && j.name === x.name ? "selected" : ""}>${esc(x.name)} · ${x.variant === "full_story" ? "FS" : "HC"}${x.videos ? " · " + x.videos + " video" : ""}</option>`).join("");
  const hasVid = j && j.source.some((f) => /\.(mp4|mkv|webm|mov|m4v)$/i.test(f));
  const hasTx = j && (j.source.some((f) => /\.(json3?|vtt|srt)$/i.test(f)) || j.source.some((f) => /\[[A-Za-z0-9_-]{11}\]/.test(f)));
  $("view").innerHTML = `
  <header class="top"><h1>Sovereign Files v11</h1><span class="muted small">One Judge Boyd case per video · Hearing Cut 8-12 min · Full Story 35-45 min · own look, voice and music</span></header>
  <div class="content"><section class="col-main">
    <section class="card"><h2 style="display:block;width:100%">1 · Job (one case = one job)</h2>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
        ${jobs.length ? `<select onchange="loadSf(this.value)">${opt}</select>` : ""}
        <input type="text" id="sfnew" placeholder="new job, e.g. 2026-12-18 Smith HC" maxlength="60" style="min-width:240px">
        <button class="btn" onclick="sfNew()">New job</button></div>
      ${j ? `<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:12px">
        <select id="sfvariant">${[["hearing_cut", "Hearing Cut (8-12 min)"], ["full_story", "Full Story (35-45 min)"]].map(([k, t]) => `<option value="${k}" ${(m.variant || "hearing_cut") === k ? "selected" : ""}>${t}</option>`).join("")}</select>
        <label class="small">Publish date <input type="text" id="sfdate" placeholder="YYYY-MM-DD" maxlength="10" style="width:120px" value="${esc(m.date || "")}"></label>
        <input type="text" id="sfdef" placeholder="Defendant name" value="${esc(m.defendant || "")}" maxlength="80">
        <button class="btn" onclick="sfSave()">Save</button></div>
        <div class="small muted" style="margin-top:6px">Export name: SF_${esc(m.date || "YYYY-MM-DD")}_${(m.variant || "hearing_cut") === "full_story" ? "FS" : "HC"}_${esc(((m.defendant || "").trim().split(/\s+/).pop()) || "Defendant")}.mp4 · folder <span class="mono">${esc(j.folder)}</span></div>` : `<div class="small muted" style="margin-top:8px">Type a name and press New job.</div>`}
    </section>
    ${j ? `
    <section class="card"><h2 style="display:block;width:100%">2 · Hearing video + transcript</h2>
      <div class="small muted" style="margin-bottom:10px">Download the stream on the Download page first (its file name keeps the [video id], so Judge Boyd transcripts that ship with H Labs are found).
        No transcript file? Make transcript uses the shipped one, or whisper on this PC.</div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
        <button class="btn" onclick="sfPick('video')">${ICON.folder} Pick hearing video</button>
        <button class="btn" onclick="sfPick('transcript')">${ICON.folder} Pick transcript (.vtt / .srt / .json)</button>
        <span class="small ${hasVid ? "good" : "badtext"}">${hasVid ? "✓ video" : "no video yet"}</span>
        <span class="small ${hasTx ? "good" : "muted"}">${hasTx ? "✓ transcript" : "transcript: shipped or whisper"}</span></div>
      ${j.source.length ? `<div class="small mono muted" style="margin-top:6px">${j.source.map(esc).join(" · ")}</div>` : ""}
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:12px">
        <button class="btn" onclick="sfRun('transcript')" ${hasVid ? "" : "disabled"}>Make transcript for Claude</button>
        <button class="btn primary" onclick="sfCopyPrompt()">Copy master prompt${j.transcript ? " + transcript" : ""}</button>
        <span class="small muted">Paste it in a new Claude chat. Claude gives Step 1, then type NEXT for each step (PICK 4 HC · REDO · CUTS · STATUS).</span></div>
    </section>
    <section class="card"><h2 style="display:block;width:100%">3 · Claude's answers</h2>
      ${SF_BOX.map(([k, t, help, rows]) => `<div style="margin-bottom:14px"><b>${t}</b><div class="small muted">${help}</div>
        <textarea class="links" id="sf_${k}" rows="${rows}" spellcheck="false" style="margin-top:6px;min-height:${rows * 20}px">${esc(j.texts[k] || "")}</textarea></div>`).join("")}
      <button class="btn primary" onclick="sfSave()">Save</button>
    </section>
    <section class="card"><h2 style="display:block;width:100%">4 · Check and render</h2>
      <div class="small muted" style="margin-bottom:10px">Check runs every rule first (cut list, clip order, cold open, word counts, SENTENCE matches the judge, titles, voice). Render makes the voice with the Sovereign Files JSF Labs voice (set it on <a href="#jsf">JSF Voices</a>), then the video at 1920x1080 30 fps, -14 LUFS.</div>
      <div id="sfrun"></div>
    </section>` : ""}
  </section></div>`;
  renderSfRun();
}
