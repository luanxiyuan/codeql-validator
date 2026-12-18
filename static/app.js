"use strict";
const TOKEN = document.querySelector('meta[name="token"]').content;
const $ = (id) => document.getElementById(id);
const SEV_ORDER = ["critical", "high", "medium", "low", "error", "warning", "note"];
const svg = (inner) => `<svg class="ic" viewBox="0 0 24 24">${inner}</svg>`;
const ICON = {
  ok: svg('<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>'),
  bad: svg('<circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/>'),
  warn: svg('<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>'),
  branch: svg('<line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>'),
};

let S = null;                 // server state
let repoId = localStorage.getItem("cv.repo") || "";
let scans = [], scanId = "", data = null;
let editing = null, jobPoll = null, jobNext = 0;
let scanLangSel = {};         // repoId -> selected languages for the next scan
const filters = { rule: "", sev: new Set(), lang: "", path: "", text: "" };

async function api(method, path, body) {
  const res = await fetch("/api/" + path, { method, headers: { "X-Token": TOKEN, "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const json = await res.json();
  if (!res.ok) throw new Error(json.error || res.statusText);
  return json;
}
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
function toast(msg) { const t = $("toast"); t.textContent = msg; t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), 4500); }
const fmtTime = (t) => (t ? new Date(t * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "—");
const repo = () => S && S.repos.find((r) => r.id === repoId);
const openModal = (id) => ($(id).hidden = false);
const closeModal = (id) => ($(id).hidden = true);
document.addEventListener("click", (e) => { const c = e.target.closest("[data-close]"); if (c) closeModal(c.dataset.close); });

// ── state / sidebar ─────────────────────────────────────────────────────────
async function refresh() {
  S = await api("GET", "state");
  if (!S.repos.some((r) => r.id === repoId)) repoId = S.repos[0] ? S.repos[0].id : "";
  renderSidebar(); renderCli();
  if (S.job && S.job.status === "running" && !jobPoll) startPolling(S.job, false);
}
function renderSidebar() {
  $("repoNav").innerHTML = S.repos.map((r) => `<button class="repo-item ${r.id === repoId ? "active" : ""}" data-id="${r.id}">
    <b>${esc(r.name)}</b><small>${r.languages.length} language${r.languages.length > 1 ? "s" : ""} · ${r.scans} scan${r.scans === 1 ? "" : "s"}</small></button>`).join("");
  $("emptyApp").hidden = S.repos.length > 0; $("repoView").hidden = !S.repos.length;
}
$("repoNav").addEventListener("click", (e) => { const b = e.target.closest(".repo-item"); if (b) selectRepo(b.dataset.id); });
$("emptyAdd").onclick = $("repoNew").onclick = () => openForm(null);

async function selectRepo(id) {
  repoId = id; localStorage.setItem("cv.repo", id);
  Object.assign(filters, { rule: "", lang: "", path: "", text: "" }); filters.sev.clear();
  $("ruleInput").value = $("pathFilter").value = $("textFilter").value = ""; $("ruleClear").hidden = true; $("slashHint").hidden = false;
  renderSidebar(); renderHeader(); await loadScans();
}
function renderHeader() {
  const r = repo(); if (!r) return;
  $("repoName").textContent = r.name; $("repoPath").textContent = r.path;
  scanLangSel[r.id] = (scanLangSel[r.id] || r.languages).filter((l) => r.languages.includes(l));
  renderRunLabel();
}
function renderRunLabel() {
  const r = repo(); if (!r) return;
  const n = scanLangSel[r.id].length;
  $("scanRunLabel").textContent = n === r.languages.length ? "Run scan" : `Run scan (${n}/${r.languages.length})`;
}

// ── repository dialog ───────────────────────────────────────────────────────
$("repoEdit").onclick = () => openForm(repo());
function renderLangChecks(el, selected, all) {
  el.innerHTML = all.map((l) => `<label><input type="checkbox" value="${l}" ${selected.includes(l) ? "checked" : ""}> ${l}</label>`).join("");
}
const checked = (el) => [...el.querySelectorAll("input:checked")].map((i) => i.value);
let otherBuilds = {};   // build commands of the repository being edited, per language that needs one (swift, csharp)
function renderOtherBuilds() {
  const langs = checked($("fLangs")).filter((l) => (S.build_languages || []).includes(l));
  $("fOtherBuilds").innerHTML = langs.map((l) => `<label class="field">${esc(l)} build command
    <input type="text" data-build="${esc(l)}" value="${esc(otherBuilds[l] || "")}" placeholder="${l === "swift" ? "xcodebuild -scheme App build" : "dotnet build"}" spellcheck="false">
    <small>${esc(l)} cannot be analysed without building. Without a command it is skipped.</small></label>`).join("");
}
$("fOtherBuilds").addEventListener("input", (e) => { if (e.target.dataset.build) otherBuilds[e.target.dataset.build] = e.target.value; });
$("fLangs").addEventListener("change", renderOtherBuilds);
function openForm(r) {
  editing = r ? r.id : null;
  $("repoFormTitle").textContent = r ? "Repository settings" : "Add repository";
  $("fPath").value = r ? r.path : ""; $("fName").value = r ? r.name : ""; $("fBuild").value = r ? r.java_build_command : "";
  $("fSuite").innerHTML = S.suites.map((s) => `<option>${s}</option>`).join(""); $("fSuite").value = r ? r.suite : "security-extended";
  $("fExcludes").value = (r ? r.excludes : S.default_excludes).join("\n");
  renderLangChecks($("fLangs"), r ? r.languages : [], S.languages);
  otherBuilds = { ...((r && r.build_commands) || {}) }; renderOtherBuilds();
  $("fDelete").hidden = !r; $("fError").textContent = ""; openModal("repoModal");
}
$("fDetect").onclick = async () => {
  try {
    const d = await api("GET", "detect?path=" + encodeURIComponent($("fPath").value));
    if (!$("fName").value) $("fName").value = d.name;
    $("fBuild").value = d.java_build_command; $("fSuite").value = d.suite;
    renderLangChecks($("fLangs"), d.languages, S.languages); renderOtherBuilds(); $("fError").textContent = "";
    toast("Selected: " + (d.languages.join(", ") || "none") + (d.also_detected.length ? ` · also found, left unticked: ${d.also_detected.join(", ")}` : ""));
  } catch (e) { $("fError").textContent = e.message; }
};
$("fSave").onclick = async () => {
  const body = { path: $("fPath").value, name: $("fName").value, suite: $("fSuite").value, languages: checked($("fLangs")),
    java_build_command: $("fBuild").value, excludes: $("fExcludes").value.split("\n"),
    build_commands: Object.fromEntries(Object.entries(otherBuilds).filter(([l]) => checked($("fLangs")).includes(l))) };
  try {
    const saved = await api(editing ? "PUT" : "POST", editing ? "repos/" + editing : "repos", body);
    closeModal("repoModal"); delete scanLangSel[saved.id]; await refresh(); await selectRepo(saved.id); toast("Saved");
  } catch (e) { $("fError").textContent = e.message; }
};
async function removeRepo() {
  const r = repo(); if (!r) return;
  if (!confirm(`Remove “${r.name}” and its scan history? The repository on disk is not touched.`)) return;
  try { await api("DELETE", "repos/" + r.id); closeModal("repoModal"); await refresh(); if (repoId) await selectRepo(repoId); toast("Repository removed"); }
  catch (e) { toast(e.message); }
}
$("fDelete").onclick = $("repoDelete").onclick = removeRepo;
$("scanDelete").onclick = async () => {
  if (!scanId) return;
  const s = scans.find((x) => x.id === scanId);
  if (!confirm(`Delete the scan result from ${fmtTime(s ? s.started : 0)}? This cannot be undone.`)) return;
  try { await api("DELETE", `scans?repo=${repoId}&scan=${scanId}`); await refresh(); await loadScans(); toast("Scan deleted"); }
  catch (e) { toast(e.message); }
};
let browsePath = "";
let browseDrives = false;   // the "This PC" drive list (Windows): entries are absolute paths
async function browse(p) {
  const d = await api("GET", "fs?path=" + encodeURIComponent(p || ""));
  browsePath = d.path; browseDrives = !!d.drives; $("browseChoose").disabled = browseDrives;
  $("browsePath").textContent = d.path + (d.is_git ? "  · git repository" : "");
  $("browseList").innerHTML = d.dirs.map((n) => `<div data-n="${esc(n)}">${esc(n)}</div>`).join("") || '<div class="muted">No sub-folders</div>';
  $("browseUp").dataset.parent = d.parent;
}
$("fBrowse").onclick = async () => {
  if (window.pywebview && window.pywebview.api && window.pywebview.api.pick_folder) {   // native folder dialog in the desktop client
    const p = await window.pywebview.api.pick_folder();
    if (p) { $("fPath").value = p; $("fDetect").click(); }
    return;
  }
  openModal("browseModal"); await browse($("fPath").value);
};
$("browseList").onclick = (e) => e.target.dataset.n && browse(browseDrives ? e.target.dataset.n : browsePath + "/" + e.target.dataset.n);
$("browseUp").onclick = () => browse($("browseUp").dataset.parent);
$("browseChoose").onclick = () => { $("fPath").value = browsePath; closeModal("browseModal"); $("fDetect").click(); };

// ── scan ────────────────────────────────────────────────────────────────────
$("scanRun").onclick = async () => {
  const r = repo(); if (!r) return;
  const langs = scanLangSel[r.id];
  if (!langs.length) return toast("Choose at least one language");
  try { const job = await api("POST", "scan", { repo_id: r.id, languages: langs }); startPolling(job, true); }
  catch (e) { toast(e.message); }
};
$("scanLangsBtn").onclick = (e) => {
  e.stopPropagation();
  const r = repo(), pop = $("langPop");
  if (!pop.hidden) { pop.hidden = true; return; }
  pop.innerHTML = r.languages.map((l) => `<label><input type="checkbox" value="${l}" ${scanLangSel[r.id].includes(l) ? "checked" : ""}> ${l}</label>`).join("")
    + (r.languages.includes("java-kotlin") && r.java_build_command ? '<div class="hint">Java/Kotlin runs the Gradle build (several minutes). Untick it for a quick check.</div>' : "");
  pop.hidden = false;
};
$("langPop").addEventListener("change", () => { scanLangSel[repoId] = checked($("langPop")); renderRunLabel(); });
document.addEventListener("click", (e) => { if (!$("langPop").contains(e.target)) $("langPop").hidden = true; });

// ── job drawer ──────────────────────────────────────────────────────────────
function startPolling(job, openDrawer) {
  jobNext = 0; $("jobLog").textContent = "";
  if (openDrawer) $("drawer").hidden = false;
  clearInterval(jobPoll); jobPoll = setInterval(pollJob, 1000); pollJob();
}
async function pollJob() {
  const j = await api("GET", "job?since=" + jobNext);
  if (!j.id) return;
  const log = $("jobLog");
  if (j.lines.length) {
    const near = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
    log.textContent += j.lines.join("\n") + "\n"; jobNext = j.next;
    if (near) log.scrollTop = log.scrollHeight;
  }
  const running = j.status === "running";
  $("jobTitle").textContent = j.title;
  $("jobStatus").textContent = running ? "Running…" : j.status[0].toUpperCase() + j.status.slice(1);
  $("jobCancel").hidden = !running;
  $("jobPill").hidden = !running || !$("drawer").hidden;
  $("jobPillText").textContent = j.kind === "scan" ? "Scanning… (view log)" : "Updating CodeQL… (view log)";
  $("scanRun").disabled = running; $("cliUpdate").disabled = running;
  if (!running) {
    clearInterval(jobPoll); jobPoll = null; $("jobPill").hidden = true;
    toast(`${j.title}: ${j.status}`);
    await refresh();
    if (j.kind === "scan" && j.status !== "cancelled" && j.repo_id) { if (j.repo_id !== repoId) await selectRepo(j.repo_id); else await loadScans(j.scan_id); }
  }
}
$("jobPill").onclick = () => { $("drawer").hidden = false; $("jobPill").hidden = true; };
function hideDrawer() { $("drawer").hidden = true; if (jobPoll) $("jobPill").hidden = false; }
$("drawerClose").onclick = hideDrawer;
// click anywhere outside the drawer closes it (a running job keeps going; the pill brings the log back)
document.addEventListener("mousedown", (e) => {
  if ($("drawer").hidden || e.target.closest("#drawer, #jobPill, .modal, #toast")) return;
  hideDrawer();
});
$("jobCancel").onclick = () => api("POST", "job/cancel");

// ── CodeQL dialog ───────────────────────────────────────────────────────────
function renderCli() {
  const c = S.cli, s = S.settings;
  $("cliTitle").textContent = c.version ? "CodeQL " + c.version : "CodeQL not installed";
  $("cliSub").textContent = !c.version ? "Click to install" : c.update_available ? `Update ${c.latest} available` : c.latest_error ? "Update check failed" : c.latest ? "Up to date" : "Not checked yet";
  $("cliDot").className = "cli-dot" + (!c.version ? " bad" : c.update_available ? " update" : "");
  const src = { managed: "Built-in (this tool)", homebrew: "Homebrew", system: "System install", none: "Not installed" }[c.source];
  $("cliTable").innerHTML = `<dt>Source</dt><dd>${src}</dd><dt>Installed</dt><dd>${esc(c.version || "—")}</dd>
    <dt>Latest release</dt><dd>${esc(c.latest || "—")}${c.latest_published ? ` <span class="muted">(${esc(c.latest_published.slice(0, 10))})</span>` : ""}</dd>
    <dt>Last check</dt><dd>${fmtTime(c.checked_at)}${c.latest_error ? ` <span class="error">${esc(c.latest_error)}</span>` : ""}</dd>
    <dt>Path</dt><dd class="mono">${esc(c.path || "—")}</dd>`;
  const btn = $("cliUpdate");
  btn.hidden = !(c.updater && (c.update_available || c.source === "none"));
  btn.textContent = c.source === "none" ? `Install CodeQL ${c.latest || ""} (${c.asset_mb || "?"} MB)` : `Update to ${c.latest}`;
  $("cliNote").textContent =
    c.source === "none" ? "No CodeQL CLI found. The bundle includes the CLI and all query packs, like GitHub code scanning."
    : c.source === "homebrew" ? "Updates run “brew upgrade --cask codeql”. Query packs are fetched on every scan."
    : c.source === "system" ? "This install cannot be updated from here."
    : c.update_available ? "A newer bundle is available; scans use the installed version until you update." : c.latest_error ? "The last check failed; see Last check above." : c.latest ? "This is the latest release." : "Click “Check for updates” to see whether a newer release exists.";
  $("sAutoCheck").checked = s.auto_check; $("sBeforeScan").checked = s.check_before_scan; $("sAutoInstall").checked = s.auto_install; $("sInterval").value = s.check_interval_hours;
}
$("cliCard").onclick = () => openModal("cliModal");
$("cliCheck").onclick = async () => {
  const b = $("cliCheck"); b.disabled = true; b.textContent = "Checking…";
  try {
    await api("POST", "cli/check"); await refresh();
    const c = S.cli;
    toast(c.latest_error ? "Could not check for updates: " + c.latest_error
      : !c.latest ? "No release information received"
      : !c.version ? `CodeQL ${c.latest} is available to install`
      : c.update_available ? `Update available: ${c.version} → ${c.latest}`
      : `You're up to date (CodeQL ${c.version})`);
  } catch (e) { toast(e.message); }
  finally { b.disabled = false; b.textContent = "Check for updates"; }
};
$("cliUpdate").onclick = async () => {
  const c = S.cli;
  if (c.updater === "download" && !confirm(`Download the CodeQL bundle (about ${c.asset_mb} MB) from GitHub?`)) return;
  try { const j = await api("POST", "cli/update"); closeModal("cliModal"); startPolling(j, true); } catch (e) { toast(e.message); }
};
for (const id of ["sAutoCheck", "sBeforeScan", "sAutoInstall", "sInterval"]) {
  $(id).onchange = () => api("PUT", "settings", { auto_check: $("sAutoCheck").checked, check_before_scan: $("sBeforeScan").checked,
    auto_install: $("sAutoInstall").checked, check_interval_hours: +$("sInterval").value || 12 }).then(() => toast("Saved"));
}

// ── scans + results ─────────────────────────────────────────────────────────
function gitLabel(g) {
  if (!g || !g.is_git) return "no git info";
  return `${g.branch || "detached HEAD"}@${g.commit}` + (g.dirty_files ? ` +${g.dirty_files}` : "");
}
async function loadScans(select) {
  if (!repoId) return;
  const res = await api("GET", "scans?repo=" + repoId);
  scans = res.scans;
  $("scanSelect").innerHTML = scans.length ? scans.map((s) => `<option value="${s.id}">${esc(fmtTime(s.started))} · ${esc(gitLabel(s.git))}${s.status === "succeeded" ? "" : " · " + s.status}</option>`).join("") : "<option>No scans yet</option>";
  $("scanSelect").disabled = $("scanDelete").disabled = !scans.length;
  if (!scans.length) { data = null; scanId = ""; renderEmptyScan(); return; }
  scanId = select && scans.some((s) => s.id === select) ? select : scans[0].id;
  $("scanSelect").value = scanId;
  await loadResults();
}
$("scanSelect").onchange = () => { scanId = $("scanSelect").value; loadResults(); };
function renderEmptyScan() {
  $("gitBar").hidden = true; $("verdict").hidden = true; $("sevChips").innerHTML = ""; $("quick").innerHTML = ""; $("resSummary").textContent = ""; $("resMeta").textContent = "";
  $("alerts").innerHTML = '<div class="state"><b>No scan yet</b>Run a scan to see alerts and check your rule.</div>';
}
async function loadResults() {
  $("alerts").innerHTML = '<div class="skeleton"></div><div class="skeleton" style="width:70%"></div><div class="skeleton" style="width:85%"></div>';
  try { data = await api("GET", `results?repo=${repoId}&scan=${scanId}`); }
  catch (e) { data = null; $("alerts").innerHTML = `<div class="state"><b>Could not load this scan</b>${esc(e.message)}</div>`; return; }
  const m = data.scan, g = m.git || {};
  $("gitBar").hidden = false;
  $("gitBar").className = "gitbar" + (g.dirty_files || m.git_changed_during_scan ? " warn" : "");
  $("gitBar").innerHTML = (g.is_git
    ? `<span class="chip-git">${ICON.branch}${esc(g.branch || "detached HEAD")} <span class="mono muted">@ ${esc(g.commit)}</span></span><span class="muted">${esc(g.subject || "")}</span>`
      + (g.dirty_files ? `<span>⚠ ${g.dirty_files} uncommitted file${g.dirty_files > 1 ? "s" : ""} included (${g.dirty_sample.slice(0, 2).map(esc).join(", ")}${g.dirty_files > 2 ? ", …" : ""})</span>` : "")
      + (m.git_changed_during_scan ? `<span>⚠ Branch changed during the scan (now ${esc(m.git_changed_during_scan.branch)}@${esc(m.git_changed_during_scan.commit)}). Scan again.</span>` : "")
    : '<span class="muted">No git information for this scan.</span>');
  $("langFilter").innerHTML = '<option value="">All languages</option>' + m.languages.map((l) => `<option>${l}</option>`).join("");
  $("langFilter").value = filters.lang;
  $("resMeta").textContent = `CodeQL ${m.codeql_version} · ${m.suite}` + (Object.keys(m.errors || {}).length ? " · errors: " + Object.keys(m.errors).join(", ") : "")
    + (Object.keys(m.skipped || {}).length ? " · not scanned: " + Object.keys(m.skipped).join(", ") : "");
  renderChips(); renderQuick(); render();
}

function renderChips() {
  // counts follow the other filters (rule, language, path, text) so the numbers match what a click would show
  const counts = Object.fromEntries(SEV_ORDER.map((s) => [s, 0]));
  data.results.filter((r) => matches(r, true)).forEach((r) => counts[r.severity]++);
  $("sevChips").innerHTML = SEV_ORDER.map((s) => `<button class="sev-pill ${filters.sev.has(s) ? "on" : ""} ${counts[s] ? "" : "zero"}" data-sev="${s}" aria-pressed="${filters.sev.has(s)}">${s[0].toUpperCase() + s.slice(1)} ${counts[s]}</button>`).join("");
}
$("sevChips").onclick = (e) => { const s = e.target.closest("[data-sev]")?.dataset.sev; if (!s) return; filters.sev.has(s) ? filters.sev.delete(s) : filters.sev.add(s); render(); };
function renderQuick() {
  const top = data.rules.filter((r) => r.count).slice(0, 6);
  $("quick").hidden = !top.length || !!filters.rule;
  $("quick").innerHTML = top.length ? '<small>Rules with alerts</small>' + top.map((r) => `<button class="chip" data-rule="${esc(r.id)}">${esc(r.id)} <b>${r.count}</b></button>`).join("") : "";
}
$("quick").onclick = (e) => { const b = e.target.closest("[data-rule]"); if (b) comboPick(b.dataset.rule); };
$("langFilter").onchange = () => { filters.lang = $("langFilter").value; render(); };
$("pathFilter").oninput = () => { filters.path = $("pathFilter").value.toLowerCase(); render(); };
$("textFilter").oninput = () => { filters.text = $("textFilter").value.toLowerCase(); render(); };
$("clearFilters").onclick = () => {
  Object.assign(filters, { rule: "", lang: "", path: "", text: "" }); filters.sev.clear();
  $("ruleInput").value = $("pathFilter").value = $("textFilter").value = ""; $("langFilter").value = "";
  $("ruleClear").hidden = true; $("slashHint").hidden = false; if (data) { renderChips(); renderQuick(); render(); }
};

// rule combobox (autocomplete over every rule that ran)
let comboItems = [], comboIdx = -1;
function comboOpen() {
  if (!data) return;
  const q = $("ruleInput").value.trim().toLowerCase();
  comboItems = data.rules.filter((r) => !q || r.id.toLowerCase().includes(q) || r.name.toLowerCase().includes(q))
    .sort((a, b) => (a.id.toLowerCase().startsWith(q) ? 0 : 1) - (b.id.toLowerCase().startsWith(q) ? 0 : 1) || b.count - a.count || a.id.localeCompare(b.id)).slice(0, 80);
  comboIdx = -1;
  $("ruleList").innerHTML = comboItems.map((r, i) => `<li data-i="${i}"><span><span class="rid mono">${esc(r.id)}</span><span class="rname">${esc(r.name)}</span></span>
    <span class="badge ${r.count ? "some" : "zero"}">${r.count ? r.count + (r.count > 1 ? " alerts" : " alert") : "no alerts"}</span></li>`).join("")
    || '<li class="muted">No matching rule in this scan</li>';
  $("ruleList").hidden = false;
}
function comboPick(rule) {
  filters.rule = rule; $("ruleInput").value = rule; $("ruleList").hidden = true;
  $("ruleClear").hidden = !rule; $("slashHint").hidden = !!rule; renderQuick(); render();
}
$("ruleInput").addEventListener("focus", comboOpen);
$("ruleInput").addEventListener("input", () => {
  const v = $("ruleInput").value.trim(); $("ruleClear").hidden = !v; $("slashHint").hidden = !!v;
  if (!v && filters.rule) { filters.rule = ""; renderQuick(); render(); }
  comboOpen();
});
$("ruleInput").addEventListener("keydown", (e) => {
  const lis = [...$("ruleList").querySelectorAll("li[data-i]")];
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault(); if ($("ruleList").hidden) comboOpen();
    comboIdx = (comboIdx + (e.key === "ArrowDown" ? 1 : -1) + lis.length) % lis.length;
    lis.forEach((li, i) => li.classList.toggle("active", i === comboIdx)); lis[comboIdx]?.scrollIntoView({ block: "nearest" });
  } else if (e.key === "Enter") {
    e.preventDefault();
    const pick = comboItems[comboIdx >= 0 ? comboIdx : 0], typed = $("ruleInput").value.trim();
    comboPick(pick ? pick.id : typed);
  } else if (e.key === "Escape") { $("ruleList").hidden = true; $("ruleInput").blur(); }
});
$("ruleList").addEventListener("mousedown", (e) => { const li = e.target.closest("li[data-i]"); if (li) comboPick(comboItems[+li.dataset.i].id); });
document.addEventListener("click", (e) => { if (!$("ruleCombo").contains(e.target)) $("ruleList").hidden = true; });
$("ruleClear").onclick = () => { comboPick(""); $("ruleInput").focus(); };
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) { e.preventDefault(); $("ruleInput").focus(); }
  if (e.key === "Escape") { document.querySelectorAll(".modal").forEach((m) => (m.hidden = true)); $("langPop").hidden = true; if (!$("drawer").hidden) hideDrawer(); }
});

function matches(r, ignoreSeverity) {
  return (!filters.rule || r.rule === filters.rule) && (ignoreSeverity || !filters.sev.size || filters.sev.has(r.severity)) &&
    (!filters.lang || r.language === filters.lang) && (!filters.path || r.path.toLowerCase().includes(filters.path)) &&
    (!filters.text || r.message.toLowerCase().includes(filters.text) || r.rule.toLowerCase().includes(filters.text));
}
const filtered = () => data.results.filter((r) => matches(r, false));
const prevLabel = () => `${fmtTime(data.compare.started)} · ${gitLabel(data.compare.git)}`;
function renderCompare() {
  const c = data.compare, el = $("resCompare");
  el.title = c ? "Compared with the previous scan: " + prevLabel() : "";
  el.innerHTML = !c ? "" : ` · vs previous scan: <b class="c-fixed">${c.fixed} fixed</b> · <b class="c-new">${c.new} new</b> · ${c.unchanged} unchanged`
    + (c.same_codeql ? "" : ` · <span title="Results of different CodeQL versions are not strictly comparable">CodeQL ${esc(c.codeql_version || "?")} → ${esc(data.scan.codeql_version)}</span>`);
}
function renderVerdict() {
  const v = $("verdict");
  if (!filters.rule) { v.hidden = true; return; }
  const rule = data.rules.find((r) => r.id === filters.rule), count = rule ? rule.count : 0, br = data.scan.git && data.scan.git.branch;
  const where = br ? ` on ${esc(br)}` : "";
  const prev = data.compare && rule && data.compare.rule_counts[rule.id] !== undefined ? data.compare.rule_counts[rule.id] : null;   // alerts of this rule in the previous scan
  const was = prev === null ? "" : ` <span class="was">Previous scan (${esc(prevLabel())}): ${prev} alert${prev === 1 ? "" : "s"}.</span>`;
  v.hidden = false;
  if (!rule) {
    v.className = "verdict warn";
    v.innerHTML = `${ICON.warn}<div><b>Rule not evaluated in this scan</b><span><code>${esc(filters.rule)}</code> did not run: its language was not scanned, or it is not in the “${esc(data.scan.suite)}” suite. This does not prove the issue is fixed.</span></div>`;
  } else if (count === 0) {
    v.className = "verdict ok";
    v.innerHTML = `${ICON.ok}<div><b>No alerts for ${esc(rule.id)}${where}</b><span>The rule ran and found nothing. The change fixes this issue.${was}</span></div>`;
  } else {
    v.className = "verdict bad";
    v.innerHTML = `${ICON.bad}<div><b>${count} alert${count > 1 ? "s" : ""} still reported for ${esc(rule.id)}${where}</b><span>Open an alert below to see the code and data flow.${was}</span></div>`;
  }
}
function render() {
  if (!data) return;
  renderChips(); renderVerdict(); renderCompare();
  const list = filtered().sort((a, b) => SEV_ORDER.indexOf(a.severity) - SEV_ORDER.indexOf(b.severity) || a.rule.localeCompare(b.rule) || a.path.localeCompare(b.path) || (a.line || 0) - (b.line || 0));
  $("resSummary").textContent = list.length === data.results.length ? `${list.length} alert${list.length === 1 ? "" : "s"}` : `${list.length} of ${data.results.length} alerts`;
  $("resSummary").title = data.excluded ? `${data.excluded} hidden by ignore paths` : "";
  $("copyAll").hidden = !list.length; $("copyAll").textContent = `Copy ${list.length} for AI`;
  $("alerts").innerHTML = list.length ? list.map((r, i) => {
    const rule = data.rules.find((x) => x.id === r.rule) || {};
    return `<div class="alert" data-i="${i}"><div class="alert-head"><span class="sev ${r.severity}">${r.severity}</span>
      <div class="alert-main"><div class="alert-title">${esc(rule.name || r.rule)}${r.new ? '<span class="badge-new" title="Not reported by the previous scan">new</span>' : ""}</div>
      <div class="alert-sub"><span class="mono">${esc(r.rule)}</span> · <span class="mono">${esc(r.path)}:${r.line ?? "?"}</span></div></div><button class="btn small copy" data-copy="${i}" title="Copy this alert as a prompt for an AI assistant">${svg('<rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>')}Copy for AI</button><span class="lang">${esc(r.language)}</span></div>
      <div class="alert-body"><div>${esc(r.message)}</div><div class="snippet" data-snip>Loading…</div>
      ${r.flow.length > 1 ? `<div class="muted">Data flow, ${r.flow.length} steps</div><ol class="flow">${r.flow.map((f) => `<li><span class="mono">${esc(f.path)}:${f.line ?? "?"}</span> ${esc(f.text)}</li>`).join("")}</ol>` : ""}
      ${rule.description ? `<p class="muted">${esc(rule.description)}</p>` : ""}<div>${(rule.tags || []).map((t) => `<span class="tag">${esc(t)}</span>`).join("")}</div></div></div>`;
  }).join("") : (data.results.length ? '<div class="state"><b>No alerts match these filters</b>Try resetting them.</div>'
    : '<div class="state"><b>No alerts in this scan</b>Nothing was reported for the scanned languages.</div>');
  window._list = list;
}
async function copyText(text) {
  if (window.pywebview && window.pywebview.api && window.pywebview.api.copy_text) { await window.pywebview.api.copy_text(text); return; }
  try { await navigator.clipboard.writeText(text); return; } catch (e) { /* fall back below */ }
  const ta = document.createElement("textarea"); ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
}
async function copyAlerts(ids, btn) {
  const label = btn.textContent; btn.disabled = true; btn.textContent = "Copying…";
  try {
    const res = await api("POST", "alert-text", { repo_id: repoId, scan_id: scanId, ids });
    await copyText(res.text);
    toast(res.count === 1 ? "Copied 1 alert. Paste it into your AI assistant." : `Copied ${res.count} alerts.` + (res.truncated ? ` Limited to the first ${res.count}; narrow the filters for the rest.` : " Paste them into your AI assistant."));
  } catch (err) { toast("Copy failed: " + err.message); }
  btn.disabled = false; btn.textContent = label;
}
$("copyAll").onclick = (e) => { if (window._list && window._list.length) copyAlerts(window._list.map((r) => r.id), e.currentTarget); };
$("alerts").addEventListener("click", async (e) => {
  const copy = e.target.closest("[data-copy]");
  if (copy) { e.stopPropagation(); copyAlerts([window._list[+copy.dataset.copy].id], copy); return; }
  const head = e.target.closest(".alert-head"); if (!head) return;
  const el = head.parentElement; el.classList.toggle("open");
  const snip = el.querySelector("[data-snip]");
  if (el.classList.contains("open") && snip && snip.textContent === "Loading…") {
    const r = window._list[+el.dataset.i];
    try {
      const d = await api("GET", `snippet?repo=${repoId}&path=${encodeURIComponent(r.path)}&line=${r.line || 1}&end=${r.end_line || r.line || 1}`);
      snip.innerHTML = d.missing ? '<div class="muted" style="padding:8px">File not found in the working tree.</div>'
        : d.lines.map((l) => `<div class="${l.hit ? "hit" : ""}"><span class="n">${l.n}</span>${esc(l.text)}</div>`).join("");
    } catch (err) { snip.textContent = err.message; }
  }
});

// ── resizable sidebar ───────────────────────────────────────────────────────
const SIDE_MIN = 180, SIDE_MAX = 480, SIDE_DEFAULT = 248;
function setSidebar(px, save) {
  const w = Math.min(SIDE_MAX, Math.max(SIDE_MIN, Math.round(px)));
  document.documentElement.style.setProperty("--sidebar", w + "px");
  if (save) localStorage.setItem("cv.sidebar", String(w));
}
setSidebar(+localStorage.getItem("cv.sidebar") || SIDE_DEFAULT, false);
(function () {
  const handle = $("sideResizer");
  handle.addEventListener("pointerdown", (e) => {
    e.preventDefault(); handle.setPointerCapture(e.pointerId); document.body.classList.add("resizing");
  });
  handle.addEventListener("pointermove", (e) => { if (handle.hasPointerCapture(e.pointerId)) setSidebar(e.clientX, false); });
  const end = (e) => {
    if (!handle.hasPointerCapture(e.pointerId)) return;
    handle.releasePointerCapture(e.pointerId); document.body.classList.remove("resizing");
    setSidebar(e.clientX, true);
  };
  handle.addEventListener("pointerup", end); handle.addEventListener("pointercancel", end);
  handle.addEventListener("dblclick", () => { setSidebar(SIDE_DEFAULT, false); localStorage.removeItem("cv.sidebar"); });
})();

(async function init() {
  try { await refresh(); if (repoId) { renderHeader(); await loadScans(); } } catch (e) { toast(e.message); }
})();
