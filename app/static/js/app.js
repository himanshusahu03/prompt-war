import { apiJson, esc, loadAiConfig, renderMd, saveAiConfig } from "./api.js";
import { renderCoverageHeatmap, renderStoryMiniArc, renderYearArcChart } from "./charts.js";

const CAT_META = {
  pattern: { label: "Pattern", cls: "badge-pattern" },
  turning_point: { label: "Turning Point", cls: "badge-turning_point" },
  blind_spot: { label: "Blind Spot", cls: "badge-blind_spot" },
  thin_evidence: { label: "Thin Evidence", cls: "badge-thin_evidence" },
};

const CONF_META = {
  strong: { label: "Strong evidence", cls: "badge-strong" },
  moderate: { label: "Moderate", cls: "badge-moderate" },
  thin: { label: "Thin evidence", cls: "badge-thin" },
};

const S = {
  state: null,
  entryMap: new Map(),
  view: "overview",
  insightFilter: "all",
  sourceSearch: "",
  sourceFilter: "all",
  storySlide: 0,
  storyViewMode: "deck", // deck | scroll
  challengeTargetId: null,
  challengeType: "Missing context",
  busy: false,
};

function syncEntryIndex() {
  const m = new Map();
  for (const e of S.state?.entries || []) m.set(e.id, e);
  S.entryMap = m;
}

const $ = (id) => document.getElementById(id);

function toast(msg, kind = "default") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = msg;
  $("toasts").appendChild(el);
  setTimeout(() => el.remove(), 3400);
}

function getEntryById(id) {
  return S.entryMap.get(id) || null;
}

function isSourcePrivate(srcId) {
  return Boolean((S.state?.sources || []).find((s) => s.id === srcId)?.is_private);
}

function isEntryPrivate(entry) {
  if (!entry) return false;
  return Boolean(entry.is_private || isSourcePrivate(entry.source_id));
}

function updateChrome() {
  const st = S.state;
  if (!st) return;

  $("topbarOwner").textContent = st.owner_name;
  $("topbarYear").textContent = String(st.year);
  $("modePersonalBtn").classList.toggle("active", st.mode === "personal");
  $("modePersonalBtn").setAttribute("aria-pressed", String(st.mode === "personal"));
  $("modeTeamBtn").classList.toggle("active", st.mode === "team");
  $("modeTeamBtn").setAttribute("aria-pressed", String(st.mode === "team"));

  const privCount = (st.entries || []).filter((e) => isEntryPrivate(e)).length;
  $("privacyPillText").textContent = `${privCount} private`;

  const ov = st.overview;
  $("badgeOverview").textContent = ov ? `${ov.data_completeness_pct}%` : "—";
  $("badgeSources").textContent = String((st.sources || []).length);
  $("badgeInsights").textContent = String((st.insights || []).length);
  $("badgeChat").textContent = String((st.chat || []).filter((m) => m.role === "user").length);
  $("badgePlan").textContent = String((st.plan?.items || []).length);
  $("badgeStory").textContent = st.story?.privacy_audit?.verified_clean ? "✓" : "!";

  document.querySelectorAll(".nav-item").forEach((b) => {
    const active = b.dataset.view === S.view;
    b.classList.toggle("active", active);
    if (active) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });

  const cfg = loadAiConfig();
  const isLive = cfg.provider !== "local" && Boolean(cfg.api_key);
  const pill = $("enginePill");
  pill.classList.toggle("live", isLive);
  $("enginePillText").textContent = isLive
    ? `Live · ${cfg.provider === "gemini" ? "Gemini" : cfg.provider} (${cfg.model})`
    : (ov?.engine_mode === "live_genai" ? ov.engine_label : "Local Engine");
}

function renderCitationsHtml(citations = []) {
  if (!citations.length) return "";
  return `<div class="citation-row">
    ${citations.map((c) => `
      <button class="cite-chip ${c.is_private ? "private" : ""}" data-open-entry="${esc(c.entry_id)}" title="Inspect exact source excerpt">
        ${c.is_private ? "🔒 " : "↗ "}${esc(c.label)}
      </button>
    `).join("")}
  </div>`;
}

function renderInsightCard(ins) {
  const cat = CAT_META[ins.category] || CAT_META.pattern;
  const conf = CONF_META[ins.confidence] || CONF_META.moderate;
  const isThin = ins.category === "thin_evidence" || ins.confidence === "thin";
  const lastRev = ins.revisions?.length ? ins.revisions[ins.revisions.length - 1] : null;
  const excluded = ins.is_private || ins.exclude_from_story;

  return `
    <article class="insight-card ${isThin ? "is-thin" : ""} ${ins.is_private ? "is-private" : ""}">
      <div class="insight-top">
        <div class="flex gap-2 wrap items-center">
          <span class="badge ${cat.cls}">${esc(cat.label)}</span>
          <span class="badge ${conf.cls}">${esc(conf.label)} · ${Math.round(ins.confidence_score * 100)}%</span>
          ${ins.reshaped ? `<span class="badge badge-reshaped">✎ Reshaped (${ins.revisions.length})</span>` : ""}
          ${ins.is_private ? `<span class="badge badge-private">🔒 Private</span>` : ""}
          ${!ins.is_private && ins.exclude_from_story ? `<span class="badge">Hidden from story</span>` : ""}
        </div>
        <span class="mono muted" style="font-size:11px">${esc(ins.confidence_reason)}</span>
      </div>

      <h3 class="insight-title">${esc(ins.title)}</h3>
      <p class="insight-summary">${esc(ins.summary)}</p>
      ${ins.detail ? `<p class="insight-detail">${esc(ins.detail)}</p>` : ""}

      ${ins.evidence_gap_note ? `<div class="gap-admission"><strong>Plain admission:</strong> ${esc(ins.evidence_gap_note)}</div>` : ""}

      ${lastRev ? `
        <div class="revision-box">
          <strong>Revision history (${esc(lastRev.challenge_type)}):</strong> You pushed back — <em>"${esc(lastRev.user_challenge)}"</em><br/>
          <span>${esc(lastRev.engine_response)}</span>
        </div>
      ` : ""}

      ${renderCitationsHtml(ins.citations)}

      <div class="insight-actions">
        <div class="flex gap-2 wrap">
          <button class="btn btn-sm" data-challenge-id="${esc(ins.id)}">↺ Challenge & Reshape</button>
          ${ins.reshaped ? `<button class="btn btn-sm btn-ghost" data-undo-id="${esc(ins.id)}">Undo reshape</button>` : ""}
        </div>
        <div class="flex gap-2 wrap">
          <button class="btn btn-sm btn-ghost" data-toggle-ins-story="${esc(ins.id)}" data-val="${excluded ? "false" : "true"}">
            ${excluded ? "Include in Story" : "Hide from Story"}
          </button>
          <button class="btn btn-sm btn-ghost" data-toggle-ins-priv="${esc(ins.id)}" data-val="${ins.is_private ? "false" : "true"}">
            ${ins.is_private ? "Unlock Private" : "🔒 Mark Private"}
          </button>
        </div>
      </div>
    </article>
  `;
}

// ---------- VIEW: OVERVIEW ----------
function renderOverview() {
  const st = S.state;
  const ov = st.overview;
  if (!st.entries.length) {
    return `<div class="empty-state">
      <h3>Bring whatever pieces of your year you have</h3>
      <p class="muted">Upload journal notes, calendar <code>.ics</code> exports, expense or sprint CSVs, or retrospectives — or try a realistic demo year.</p>
      <div class="flex gap-2 mt-4" style="justify-content:center;flex-wrap:wrap">
        <button class="btn btn-accent" data-goto="sources">Upload Your Sources</button>
        <button class="btn" id="emptyLoadMaya">Load Maya's 2026 Year</button>
        <button class="btn" id="emptyLoadTeam">Load Team 2026 Year</button>
      </div>
    </div>`;
  }

  const featured = (st.insights || []).filter((i) => i.category !== "thin_evidence").slice(0, 2);
  const thinNote = (st.insights || []).find((i) => i.category === "thin_evidence");

  return `
    <div class="stack">
      <div class="hero-card">
        <div class="eyebrow">${esc(st.mode === "team" ? "Team Annual Reflection" : "Personal Annual Reflection")} · ${esc(ov?.engine_label || "Local Engine")}</div>
        <h1 class="hero-headline">${esc(ov?.headline || "Your Year in Honest Focus")}</h1>
        <p class="hero-summary">${esc(ov?.honest_summary || "")}</p>
        <div class="callout-pair">
          <div class="callout-box strength">
            <div class="label">What Worked Best</div>
            ${esc(ov?.biggest_strength || "—")}
          </div>
          <div class="callout-box truth">
            <div class="label">Hardest Honest Truth</div>
            ${esc(ov?.hardest_truth || "—")}
          </div>
        </div>
        <div class="flex gap-2 wrap mt-4">
          <button class="btn btn-primary" data-goto="ask">Ask Anything About ${st.year} →</button>
          <button class="btn" data-goto="insights">Inspect All ${(st.insights || []).length} Insights</button>
          <button class="btn" data-goto="story">Preview Shareable Story</button>
        </div>
      </div>

      <div class="grid-4">
        <div class="kpi-card">
          <div class="kpi-label">Evidence Coverage</div>
          <div class="kpi-value">${ov?.data_completeness_pct ?? 0}%</div>
          <div class="kpi-sub">${ov?.strong_months ?? 0} strong · ${ov?.thin_months ?? 0} thin months</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Records Parsed</div>
          <div class="kpi-value">${ov?.total_entries ?? 0}</div>
          <div class="kpi-sub">${ov?.public_entries ?? 0} public · ${ov?.private_entries ?? 0} private</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Draining Months</div>
          <div class="kpi-value" style="color:var(--accent)">${esc((ov?.draining_months || []).join(" & ") || "—")}</div>
          <div class="kpi-sub">${(ov?.total_meeting_hours || 0).toFixed(0)}h calendar logged</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Energizing Months</div>
          <div class="kpi-value" style="color:var(--sage)">${esc((ov?.energizing_months || []).join(" & ") || "—")}</div>
          <div class="kpi-sub">${ov?.total_spend ? `$${Math.round(ov.total_spend).toLocaleString()} tracked` : "No expense data"}</div>
        </div>
      </div>

      <div class="card">
        <div class="flex items-center justify-between wrap gap-2" style="margin-bottom:10px">
          <div>
            <div class="eyebrow" style="margin:0">Timeline & Rhythm</div>
            <h2 style="font-family:var(--font-serif);font-size:21px;margin:2px 0 0">Energy, calendar load & thin-data gaps</h2>
          </div>
          <button class="btn btn-sm" data-ask-quick="Which months drained me most, and why?">Ask: Why did those months drain me?</button>
        </div>
        ${renderYearArcChart(st.months)}
      </div>

      <div class="card">
        <div class="flex items-center justify-between wrap gap-2" style="margin-bottom:10px">
          <div>
            <div class="eyebrow" style="margin:0">Source Coverage Map</div>
            <h2 style="font-family:var(--font-serif);font-size:21px;margin:2px 0 0">Where Yearlens sees clearly — and where it's guessing</h2>
          </div>
          <span class="small muted">${esc(ov?.missing_sources_hint || "")}</span>
        </div>
        ${renderCoverageHeatmap(st.months)}
      </div>

      ${thinNote ? `<div class="gap-admission">
        <strong>Honest Data Limit:</strong> ${esc(thinNote.title)} — ${esc(thinNote.summary)}
        <button class="btn btn-sm btn-ghost" data-goto="sources" style="margin-left:8px;text-decoration:underline">Add missing month notes</button>
      </div>` : ""}

      ${featured.length ? `
        <div>
          <div class="flex items-center justify-between" style="margin-bottom:10px">
            <h2 style="font-family:var(--font-serif);font-size:21px;margin:0">Top Evidence-Backed Insights</h2>
            <button class="btn btn-sm" data-goto="insights">See all →</button>
          </div>
          <div class="grid-2">${featured.map(renderInsightCard).join("")}</div>
        </div>
      ` : ""}
    </div>
  `;
}

function renderEntryRows(entries) {
  return entries.slice(0, 60).map((e) => {
    const priv = isEntryPrivate(e);
    return `<tr class="${priv ? "is-private" : ""}">
      <td class="mono" style="white-space:nowrap;font-size:12px">${esc(e.date || "undated")}</td>
      <td class="small"><strong>${esc(e.kind)}</strong><br/><span class="muted">${esc(e.row_ref || "")}</span></td>
      <td><button type="button" class="btn-ghost" style="text-align:left;padding:0;border:none;background:none;font-weight:600;color:var(--ink)" data-open-entry="${esc(e.id)}">${esc(e.title)}</button><div class="small muted">${esc(e.text.slice(0, 120))}${e.text.length > 120 ? "…" : ""}</div></td>
      <td class="mono small" style="white-space:nowrap">${e.energy_score != null ? `E: ${e.energy_score > 0 ? "+" : ""}${e.energy_score}` : ""}${e.amount != null ? `<br/>$${e.amount.toFixed(0)}` : ""}${e.duration_hours != null ? `<br/>${e.duration_hours.toFixed(1)}h` : ""}</td>
      <td><button type="button" class="btn btn-sm ${priv ? "btn-primary" : ""}" aria-pressed="${priv}" data-toggle-entry-priv="${esc(e.id)}" data-val="${e.is_private ? "false" : "true"}">${priv ? "🔒 Private" : "Shareable"}</button></td>
    </tr>`;
  }).join("");
}

function getFilteredEntries() {
  return (S.state?.entries || []).filter((e) => {
    if (S.sourceFilter === "private" && !isEntryPrivate(e)) return false;
    if (S.sourceFilter !== "all" && S.sourceFilter !== "private" && e.kind !== S.sourceFilter) return false;
    if (S.sourceSearch) {
      const q = S.sourceSearch.toLowerCase();
      return (e.title + " " + e.text + " " + e.source_name + " " + (e.date || "")).toLowerCase().includes(q);
    }
    return true;
  });
}

// ---------- VIEW: SOURCES & PRIVACY ----------
function renderSources() {
  const st = S.state;
  const sources = st.sources || [];
  const entries = getFilteredEntries();

  return `
    <div class="stack">
      <div class="page-header">
        <div>
          <div class="eyebrow">Multi-Format Ingestion & Privacy Controls</div>
          <h1 class="page-title">Sources & Privacy Vault</h1>
          <p class="page-desc">Bring journals, calendar exports (<code>.ics</code>), expense or sprint CSVs, retrospectives, PDFs, or raw pastes. Mark anything private here and it stays completely out of your shareable story.</p>
        </div>
        <button class="btn btn-accent" id="sourcesReanalyzeBtn">↻ Re-analyze All Sources</button>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="eyebrow" style="margin:0 0 8px">Upload Files</div>
          <div class="dropzone" id="dropzone">
            <div class="dropzone-icon">📂</div>
            <div style="font-weight:650">Drop files here or click to browse</div>
            <div class="small muted mt-2">Supports <strong>.csv, .ics, .md, .txt, .json, .pdf, .docx</strong></div>
            <input type="file" id="fileUploadInput" multiple accept=".csv,.ics,.md,.txt,.json,.pdf,.docx" hidden />
          </div>
          <div class="grid-2 mt-3">
            <div>
              <label class="field-label" for="uploadKindSelect">Source Type</label>
              <select class="select" id="uploadKindSelect">
                <option value="">Auto-detect</option>
                <option value="journal">Journal / Notes</option>
                <option value="calendar">Calendar Export</option>
                <option value="expense">Expenses / Budget</option>
                <option value="project">Project / Sprint Log</option>
                <option value="retro">Retrospective</option>
                <option value="activity">Activity / Habits</option>
              </select>
            </div>
            <label class="flex items-center gap-2 small" style="margin-top:24px;cursor:pointer">
              <input type="checkbox" id="uploadPrivateCheck" />
              <span>Mark entire file <strong>Private</strong></span>
            </label>
          </div>
        </div>

        <div class="card">
          <div class="eyebrow" style="margin:0 0 8px">Paste Raw Notes or CSV</div>
          <div class="grid-2" style="margin-bottom:8px">
            <input class="input" id="pasteName" placeholder="e.g. Q3-Retro.md" />
            <select class="select" id="pasteKind">
              <option value="journal">Journal / Notes</option>
              <option value="retro">Retrospective</option>
              <option value="project">Project Log</option>
              <option value="expense">Expense CSV</option>
              <option value="calendar">Calendar ICS</option>
            </select>
          </div>
          <textarea class="textarea" id="pasteContent" style="min-height:112px" placeholder="Paste markdown notes, CSV rows, or write a quick reflection... Prefix any line with [PRIVATE] to auto-lock it!"></textarea>
          <div class="flex items-center justify-between mt-3">
            <label class="flex items-center gap-2 small" style="cursor:pointer">
              <input type="checkbox" id="pastePrivateCheck" />
              <span>Private only</span>
            </label>
            <button class="btn btn-primary btn-sm" id="submitPasteBtn">Add Pasted Source</button>
          </div>
        </div>
      </div>

      <!-- Privacy Redaction Rules -->
      <div class="card">
        <div class="flex items-center justify-between wrap gap-2">
          <div>
            <div class="eyebrow" style="margin:0">Story Redaction Engine</div>
            <h3 style="font-family:var(--font-serif);font-size:19px;margin:2px 0 0">Global Privacy & Redaction Rules</h3>
          </div>
          <span class="badge badge-strong">Applied automatically to Shareable Story</span>
        </div>
        <div class="grid-2 mt-3">
          <div>
            <label class="field-label" for="redactionInput">Redacted terms (names, clients, salaries, companies)</label>
            <div class="flex gap-2">
              <input class="input" id="redactionInput" placeholder="Type a word or phrase & click Add" />
              <button class="btn" id="addRedactionBtn">Add</button>
            </div>
            <div class="tag-list mt-2">
              ${(st.privacy?.redaction_terms || []).map((t) => `
                <span class="tag-chip">${esc(t)} <button data-rm-term="${esc(t)}" title="Remove">×</button></span>
              `).join("") || `<span class="small muted">No custom terms yet.</span>`}
            </div>
          </div>
          <div class="stack" style="gap:9px;margin-top:4px">
            <label class="flex items-center gap-2 small" style="cursor:pointer"><input type="checkbox" id="privEmails" ${st.privacy?.auto_redact_emails ? "checked" : ""} /> Auto-redact email addresses</label>
            <label class="flex items-center gap-2 small" style="cursor:pointer"><input type="checkbox" id="privCurrency" ${st.privacy?.auto_redact_currency ? "checked" : ""} /> Redact all currency amounts ($/€/£)</label>
            <label class="flex items-center gap-2 small" style="cursor:pointer"><input type="checkbox" id="privHideQuotes" ${st.privacy?.hide_raw_quotes_in_story ? "checked" : ""} /> Hide verbatim journal quotes in story</label>
            <label class="flex items-center gap-2 small" style="cursor:pointer"><input type="checkbox" id="privHideBlinds" ${st.privacy?.hide_blind_spots_in_story ? "checked" : ""} /> Hide blind-spot reflections in public story</label>
          </div>
        </div>
      </div>

      <!-- Connected Source Files -->
      <div class="card">
        <h3 style="font-family:var(--font-serif);font-size:20px;margin:0 0 12px">Connected Sources (${sources.length})</h3>
        <div class="stack" style="gap:10px">
          ${sources.map((s) => `
            <div class="source-item ${s.is_private ? "private" : ""}">
              <div style="min-width:0">
                <div class="flex items-center gap-2 wrap">
                  <strong style="font-size:14px">${esc(s.name)}</strong>
                  <span class="badge">${esc(s.kind)}</span>
                  <span class="badge mono">.${esc(s.format)}</span>
                  ${s.is_private ? `<span class="badge badge-private">🔒 Private File</span>` : ""}
                </div>
                <div class="small muted mt-2">${esc(s.summary || `${s.entry_count} entries`)}</div>
              </div>
              <div class="flex gap-2 wrap">
                <button class="btn btn-sm" data-toggle-src-priv="${esc(s.id)}" data-val="${s.is_private ? "false" : "true"}">
                  ${s.is_private ? "Unlock" : "🔒 Mark Private"}
                </button>
                <button class="btn btn-sm btn-ghost" style="color:var(--rose)" data-delete-src="${esc(s.id)}">Remove</button>
              </div>
            </div>
          `).join("") || `<p class="muted small">No sources connected yet.</p>`}
        </div>
      </div>

      <!-- Entry Browser -->
      <div class="card">
        <div class="flex items-center justify-between wrap gap-2" style="margin-bottom:12px">
          <h3 id="entryBrowserTitle" style="font-family:var(--font-serif);font-size:20px;margin:0">Individual Entries (${entries.length})</h3>
          <div class="flex gap-2 wrap">
            <label for="sourceFilterSelect" class="sr-only">Filter entries by source type</label>
            <select class="select" id="sourceFilterSelect" style="width:auto">
              <option value="all" ${S.sourceFilter === "all" ? "selected" : ""}>All kinds</option>
              <option value="private" ${S.sourceFilter === "private" ? "selected" : ""}>🔒 Private only</option>
              <option value="journal" ${S.sourceFilter === "journal" ? "selected" : ""}>Journals</option>
              <option value="calendar" ${S.sourceFilter === "calendar" ? "selected" : ""}>Calendar</option>
              <option value="expense" ${S.sourceFilter === "expense" ? "selected" : ""}>Expenses</option>
              <option value="project" ${S.sourceFilter === "project" ? "selected" : ""}>Projects</option>
              <option value="retro" ${S.sourceFilter === "retro" ? "selected" : ""}>Retros</option>
            </select>
            <label for="sourceSearchInput" class="sr-only">Search entries</label>
            <input class="input" id="sourceSearchInput" style="width:220px" placeholder="Search entries…" value="${esc(S.sourceSearch)}" />
          </div>
        </div>
        <div style="overflow-x:auto">
          <table class="entry-table" aria-label="Source entries">
            <thead>
              <tr><th scope="col">Date</th><th scope="col">Source</th><th scope="col">Excerpt</th><th scope="col">Signal</th><th scope="col">Privacy</th></tr>
            </thead>
            <tbody id="entryTableBody">
              ${renderEntryRows(entries)}
            </tbody>
          </table>
          <p id="entryTableMeta" class="small muted mt-2">${entries.length > 60 ? `Showing first 60 of ${entries.length} matching entries. Use search to narrow.` : ""}</p>
        </div>
      </div>
    </div>
  `;
}

// ---------- VIEW: INSIGHTS & EVIDENCE ----------
function renderInsights() {
  const all = S.state?.insights || [];
  const filtered = S.insightFilter === "all"
    ? all
    : S.insightFilter === "reshaped"
      ? all.filter((i) => i.reshaped)
      : all.filter((i) => i.category === S.insightFilter);

  const countOf = (c) => all.filter((i) => (c === "reshaped" ? i.reshaped : i.category === c)).length;

  return `
    <div class="stack">
      <div class="page-header">
        <div>
          <div class="eyebrow">Evidence-Tied Reflection</div>
          <h1 class="page-title">Patterns, Turning Points & Blind Spots</h1>
          <p class="page-desc">Click any citation chip to inspect the exact verbatim source record. Disagree with something? Hit <strong>Challenge & Reshape</strong> to push back and rewrite the conclusion.</p>
        </div>
        <button class="btn btn-accent" id="insightsReanalyzeBtn">↻ Re-run Reflection</button>
      </div>

      <div class="pill-tabs">
        <button class="pill-tab ${S.insightFilter === "all" ? "active" : ""}" data-ifilter="all">All (${all.length})</button>
        <button class="pill-tab ${S.insightFilter === "pattern" ? "active" : ""}" data-ifilter="pattern">Patterns (${countOf("pattern")})</button>
        <button class="pill-tab ${S.insightFilter === "turning_point" ? "active" : ""}" data-ifilter="turning_point">Turning Points (${countOf("turning_point")})</button>
        <button class="pill-tab ${S.insightFilter === "blind_spot" ? "active" : ""}" data-ifilter="blind_spot">Blind Spots (${countOf("blind_spot")})</button>
        <button class="pill-tab ${S.insightFilter === "thin_evidence" ? "active" : ""}" data-ifilter="thin_evidence">Thin Evidence (${countOf("thin_evidence")})</button>
        <button class="pill-tab ${S.insightFilter === "reshaped" ? "active" : ""}" data-ifilter="reshaped">Reshaped (${countOf("reshaped")})</button>
      </div>

      ${filtered.length
        ? `<div class="stack">${filtered.map(renderInsightCard).join("")}</div>`
        : `<div class="empty-state"><h3>No insights in this filter yet</h3><p class="muted">Try switching tabs or running analysis on your uploaded sources.</p></div>`
      }
    </div>
  `;
}

// ---------- VIEW: ASK YOUR YEAR ----------
function renderAsk() {
  const st = S.state;
  const chat = st.chat || [];
  const starters = st.mode === "team"
    ? [
        "Which months drained the team most, and why?",
        "What am I not seeing about our incidents?",
        "Compare Q1 vs Q4 honestly",
        "Where did budget spike beyond baseline?",
        "Which team experiments actually worked?",
        "Where is our evidence thinnest?",
      ]
    : [
        "Which months drained me most, and why?",
        "What am I ignoring or blind to this year?",
        "Which habits actually energized me?",
        "Where did my spending spike, and why?",
        "Did I live up to my stated goals?",
        "Where is my evidence thinnest?",
      ];

  return `
    <div class="stack chat-shell">
      <div class="page-header" style="margin-bottom:4px">
        <div>
          <div class="eyebrow">Grounded Conversational Reflection</div>
          <h1 class="page-title">Ask Anything About ${st.year}</h1>
          <p class="page-desc">Every answer pulls direct evidence, admits when data is thin, and lets you push back or promote takeaways into your ${st.year + 1} Plan.</p>
        </div>
        ${chat.length ? `<button class="btn btn-sm" id="clearChatBtn">Clear Thread</button>` : ""}
      </div>

      <div class="prompt-chips">
        ${starters.map((q) => `<button class="prompt-chip" data-ask-quick="${esc(q)}">${esc(q)}</button>`).join("")}
      </div>

      <div class="chat-stream" id="chatStream">
        ${chat.length ? chat.map((m) => {
          if (m.role === "user") {
            return `<div class="chat-msg user">${esc(m.content)}</div>`;
          }
          const conf = m.confidence ? (CONF_META[m.confidence] || CONF_META.moderate) : null;
          return `<div class="chat-msg assistant">
            <div class="flex items-center justify-between wrap gap-2" style="margin-bottom:8px">
              <div class="flex gap-2 items-center wrap">
                <strong style="font-family:var(--font-serif);font-size:15px">Yearlens</strong>
                ${conf ? `<span class="badge ${conf.cls}">${esc(conf.label)}</span>` : ""}
                ${m.challenged ? `<span class="badge badge-reshaped">Challenged</span>` : ""}
              </div>
              <span class="mono muted" style="font-size:10.5px">${esc(m.engine_label || "")}</span>
            </div>
            <div>${renderMd(m.content)}</div>
            ${m.evidence_note ? `<div class="gap-admission mt-2" style="background:var(--surface-soft);border-color:var(--line);color:var(--ink-2)"><strong>Evidence note:</strong> ${esc(m.evidence_note)}</div>` : ""}
            ${renderCitationsHtml(m.citations)}
            <div class="flex gap-2 wrap mt-3" style="padding-top:10px;border-top:1px solid var(--line)">
              <button class="btn btn-sm" data-chat-challenge="${esc(m.id)}">↺ Challenge Answer</button>
              <button class="btn btn-sm" data-promote-plan="${esc(m.content.slice(0, 140))}">+ Add to ${st.year + 1} Plan</button>
              ${(m.follow_ups || []).map((f) => `<button class="btn btn-sm btn-ghost" data-ask-quick="${esc(f)}">↳ ${esc(f)}</button>`).join("")}
            </div>
          </div>`;
        }).join("") : `
          <div class="empty-state">
            <h3>Ask an uncomfortable or curious question</h3>
            <p class="muted">Click any prompt above or ask your own below — Yearlens will cite real entries and tell you plainly when it's guessing.</p>
          </div>
        `}
      </div>

      <form class="chat-composer" id="chatForm" role="search" aria-label="Ask a question about your year">
        <label for="chatInput" class="sr-only">Ask a question about your year</label>
        <input id="chatInput" placeholder="e.g., Which months drained me most, and why?" autocomplete="off" />
        <button class="btn btn-primary" type="submit" id="chatSendBtn">Ask →</button>
      </form>
    </div>
  `;
}

// ---------- VIEW: 2027 PLAN ----------
function renderPlan() {
  const st = S.state;
  const plan = st.plan;
  const nextYear = st.year + 1;
  const buckets = [
    { key: "keep", label: "Keep Doing", color: "var(--sage)", desc: "Verified energy & output drivers" },
    { key: "stop", label: "Stop / Trim", color: "var(--accent)", desc: "Repeat drains to cut first" },
    { key: "start", label: "Start / Test", color: "var(--indigo)", desc: "Bounded experiments tied to blind spots" },
  ];

  return `
    <div class="stack">
      <div class="page-header">
        <div>
          <div class="eyebrow">Realistic, Evidence-Backed Action</div>
          <h1 class="page-title">${nextYear} Plan Builder</h1>
          <p class="page-desc">Converts your active — and user-reshaped — ${st.year} insights into realistic guardrails sized to your real weekly bandwidth.</p>
        </div>
        ${plan ? `<button class="btn" id="exportPlanMdBtn">↓ Export Markdown</button>` : ""}
      </div>

      <div class="card">
        <div class="grid-3">
          <div>
            <label class="field-label" for="planAmbition">Ambition & Pace</label>
            <select class="select" id="planAmbition">
              <option value="gentle" ${plan?.ambition === "gentle" ? "selected" : ""}>Gentle reset (recovery first)</option>
              <option value="steady" ${!plan || plan?.ambition === "steady" ? "selected" : ""}>Steady compound (sustainable)</option>
              <option value="stretch" ${plan?.ambition === "stretch" ? "selected" : ""}>Focused stretch (high leverage)</option>
            </select>
          </div>
          <div>
            <label class="field-label" for="planHours">Weekly discretionary capacity: <strong id="planHoursVal">${plan?.weekly_hours ?? 8}</strong> hrs/wk</label>
            <input type="range" id="planHours" min="3" max="20" value="${plan?.weekly_hours ?? 8}" style="width:100%;margin-top:8px;accent-color:var(--accent)" />
          </div>
          <div>
            <label class="field-label" for="planConstraint">Real-world constraint (optional)</label>
            <input class="input" id="planConstraint" placeholder="e.g., Moving in June, baby due, Q2 launch" value="${esc(plan?.constraint_note || "")}" />
          </div>
        </div>
        <div class="flex items-center justify-between wrap gap-2 mt-3">
          <span class="small muted">${plan ? `Last built by ${esc(plan.engine_label)}` : "Generate your tailored plan from active insights."}</span>
          <button class="btn btn-accent" id="regenPlanBtn">↻ Generate Realistic ${nextYear} Plan</button>
        </div>
      </div>

      ${plan ? `
        <div class="card-soft">
          <div class="eyebrow" style="margin:0">Reality Audit</div>
          <h2 style="font-family:var(--font-serif);font-size:22px;margin:4px 0 6px">${esc(plan.headline)}</h2>
          <p class="small" style="margin:0;color:var(--ink-2)">${esc(plan.reality_audit)}</p>
          ${plan.overcommit_warning ? `<div class="gap-admission mt-3"><strong>⚠ Overcommit Warning:</strong> ${esc(plan.overcommit_warning)}</div>` : ""}
        </div>

        <div class="grid-3">
          ${buckets.map((b) => {
            const list = (plan.items || []).filter((i) => i.bucket === b.key);
            return `<div class="card" style="padding:18px">
              <div class="plan-bucket-head">
                <div>
                  <strong style="font-family:var(--font-serif);font-size:18px;color:${b.color}">${b.label}</strong>
                  <div class="small muted">${b.desc}</div>
                </div>
                <span class="badge">${list.length}</span>
              </div>
              <div class="stack" style="gap:10px">
                ${list.map((it) => `
                  <div class="plan-item ${it.done ? "done" : ""}">
                    <div class="flex items-center justify-between gap-2">
                      <label class="flex items-center gap-2" style="cursor:pointer;flex:1">
                        <input type="checkbox" ${it.done ? "checked" : ""} data-toggle-plan="${esc(it.id)}" />
                        <span class="plan-item-title">${esc(it.title)}</span>
                      </label>
                      <button class="btn-ghost" style="padding:2px 6px;border:none;background:none;font-size:14px" data-del-plan="${esc(it.id)}" title="Remove">×</button>
                    </div>
                    <div class="small muted">${esc(it.rationale)}</div>
                    <div class="small"><strong>Guardrail:</strong> ${esc(it.guardrail)}</div>
                    <div class="flex gap-2 wrap">
                      <span class="badge">${esc(it.quarter || "Ongoing")}</span>
                      <span class="badge">${esc(it.metric)}</span>
                    </div>
                    ${renderCitationsHtml(it.citations)}
                  </div>
                `).join("")}
              </div>
            </div>`;
          }).join("")}
        </div>

        <div class="card">
          <h3 style="font-family:var(--font-serif);font-size:20px;margin:0 0 12px">Add a Custom ${nextYear} Commitment</h3>
          <form id="addPlanForm" class="grid-3" style="align-items:end">
            <div>
              <label class="field-label">Bucket</label>
              <select class="select" id="newPlanBucket">
                <option value="keep">Keep</option>
                <option value="stop">Stop / Trim</option>
                <option value="start" selected>Start / Test</option>
              </select>
            </div>
            <div>
              <label class="field-label">Action</label>
              <input class="input" id="newPlanTitle" placeholder="e.g., Block Friday afternoons for review" required />
            </div>
            <div class="flex gap-2">
              <input class="input" id="newPlanGuardrail" placeholder="Guardrail (optional)" />
              <button class="btn btn-primary" type="submit">Add</button>
            </div>
          </form>
        </div>

        <div>
          <h2 style="font-family:var(--font-serif);font-size:22px;margin:0 0 12px">Quarter-by-Quarter Arc</h2>
          <div class="grid-4">
            ${(plan.quarters || []).map((q) => `
              <div class="quarter-card">
                <span class="quarter-tag">${esc(q.quarter)}</span>
                <strong style="font-family:var(--font-serif);font-size:18px;line-height:1.2">${esc(q.theme)}</strong>
                <div class="small" style="color:var(--ink-2)">${esc(q.focus)}</div>
                <div class="small"><strong>Checkpoint:</strong> ${esc(q.checkpoint)}</div>
                <div class="small muted">${esc(q.capacity_note)}</div>
              </div>
            `).join("")}
          </div>
        </div>
      ` : `<div class="empty-state"><h3>No ${nextYear} plan generated yet</h3><p class="muted">Click Generate above to turn your ${st.year} insights into a realistic roadmap.</p></div>`}
    </div>
  `;
}

// ---------- VIEW: SHAREABLE STORY ----------
function renderStory() {
  const st = S.state;
  const story = st.story;
  const audit = story?.privacy_audit;
  const slides = story?.slides || [];
  if (S.storySlide >= slides.length) S.storySlide = 0;
  const cur = slides[S.storySlide];
  const shareUrl = story ? `${window.location.origin}/story/${story.id}` : "";

  return `
    <div class="stack">
      <div class="page-header">
        <div>
          <div class="eyebrow">Privacy-First Year in Review</div>
          <h1 class="page-title">Shareable Story</h1>
          <p class="page-desc">Every item you mark private, every excluded insight, and every redacted term is stripped out and audited before creating a shareable link.</p>
        </div>
        ${story ? `
          <div class="flex gap-2 wrap">
            <button class="btn btn-sage" id="copyShareLinkBtn">🔗 Copy Share Link</button>
            <a class="btn" href="/story/${encodeURIComponent(story.id)}" target="_blank">↗ Open Link</a>
            <a class="btn" href="/api/stories/${encodeURIComponent(story.id)}/export-html">↓ Download HTML</a>
            <button class="btn" id="copyStoryMdBtn">Copy Markdown</button>
          </div>
        ` : ""}
      </div>

      ${audit ? `
        <div class="privacy-shield ${audit.verified_clean ? "" : "warn"}">
          <div>
            <strong style="font-size:15px;color:${audit.verified_clean ? "var(--sage)" : "var(--rose)"}">
              ${audit.verified_clean ? "✓ Privacy Shield Verified Clean — Zero Private Leaks Detected" : "⚠ Privacy Alert: Residual Items Detected"}
            </strong>
            <div class="small mt-2" style="color:var(--ink-2)">
              Excluded <strong>${audit.excluded_files_count}</strong> private file(s),
              <strong>${audit.excluded_entries_count}</strong> private entry/entries,
              <strong>${audit.excluded_insights_count}</strong> insight(s) ·
              Redacted <strong>${audit.redacted_occurrences_count}</strong> term occurrence(s)
              ${audit.redacted_terms_hit?.length ? ` (${esc(audit.redacted_terms_hit.join(", "))})` : ""}.
            </div>
            ${audit.residual_leaks?.length ? `<div class="small mt-2" style="color:var(--rose)"><strong>Leaks:</strong> ${esc(audit.residual_leaks.join("; "))}</div>` : ""}
          </div>
          <button class="btn btn-sm" data-goto="sources">Manage Privacy & Redactions</button>
        </div>
      ` : ""}

      <div class="card">
        <div class="grid-3" style="align-items:end">
          <div>
            <label class="field-label" for="storyTone">Narrative Tone</label>
            <select class="select" id="storyTone">
              <option value="warm" ${!story || story.tone === "warm" ? "selected" : ""}>Honest & Warm</option>
              <option value="minimal" ${story?.tone === "minimal" ? "selected" : ""}>Minimal & Crisp</option>
              <option value="retro" ${story?.tone === "retro" ? "selected" : ""}>Team Retrospective</option>
              <option value="playful" ${story?.tone === "playful" ? "selected" : ""}>Playful Wrapped</option>
            </select>
          </div>
          <div>
            <label class="field-label" for="storyAudience">Audience</label>
            <select class="select" id="storyAudience">
              <option value="public" ${!story || story.audience === "public" ? "selected" : ""}>Public / Social</option>
              <option value="friends" ${story?.audience === "friends" ? "selected" : ""}>Close Friends</option>
              <option value="team" ${story?.audience === "team" ? "selected" : ""}>Team Stakeholders</option>
              <option value="keepsake" ${story?.audience === "keepsake" ? "selected" : ""}>Private Keepsake</option>
            </select>
          </div>
          <div class="flex gap-2">
            <button class="btn btn-accent" style="flex:1" id="regenStoryBtn">↻ Regenerate & Re-audit</button>
            <button class="btn" id="toggleStoryLayoutBtn">${S.storyViewMode === "deck" ? "Scroll View" : "Deck View"}</button>
          </div>
        </div>
        ${story ? `<div class="small muted mt-3 mono">Public link: <a href="${esc(shareUrl)}" target="_blank" style="color:var(--accent)">${esc(shareUrl)}</a></div>` : ""}
      </div>

      ${story && cur ? (S.storyViewMode === "deck" ? `
        <div class="story-deck tone-${esc(story.tone)}">
          <div>
            <div class="eyebrow">${esc(cur.eyebrow)} · Slide ${S.storySlide + 1} / ${slides.length}</div>
            <h2 class="story-deck-title">${esc(cur.title)}</h2>
            <p class="story-deck-body">${esc(cur.body)}</p>
            ${cur.type === "arc" ? renderStoryMiniArc(story.monthly_arc) : ""}
            ${cur.stats?.length ? `<div class="story-deck-stats">${cur.stats.map((x) => `<div class="story-stat"><div class="val">${esc(x.value)}</div><div class="lbl">${esc(x.label)}</div></div>`).join("")}</div>` : ""}
            ${cur.bullets?.length ? `<ul>${cur.bullets.map((b) => `<li>${esc(b)}</li>`).join("")}</ul>` : ""}
            ${cur.quotes?.length ? cur.quotes.map((q) => `<div class="story-quote">"${esc(q.text)}"<div class="small" style="opacity:0.7;margin-top:4px">— ${esc(q.source)}</div></div>`).join("") : ""}
          </div>
          <div class="story-nav">
            <button class="btn btn-sm" id="prevSlideBtn" ${S.storySlide === 0 ? "disabled" : ""}>← Prev</button>
            <div class="story-dots">
              ${slides.map((_, idx) => `<button class="story-dot ${idx === S.storySlide ? "active" : ""}" data-slide-idx="${idx}" aria-label="Slide ${idx + 1}"></button>`).join("")}
            </div>
            <button class="btn btn-sm" id="nextSlideBtn" ${S.storySlide === slides.length - 1 ? "disabled" : ""}>Next →</button>
          </div>
        </div>
      ` : `
        <div class="stack">
          ${slides.map((s) => `
            <section class="story-scroll-card">
              <div class="eyebrow">${esc(s.eyebrow)}</div>
              <h2 style="font-family:var(--font-serif);font-size:28px;margin:4px 0 8px">${esc(s.title)}</h2>
              <p style="color:var(--ink-2);margin:0">${esc(s.body)}</p>
              ${s.stats?.length ? `<div class="grid-4 mt-3">${s.stats.map((x) => `<div class="kpi-card" style="text-align:center"><div class="kpi-value">${esc(x.value)}</div><div class="kpi-label">${esc(x.label)}</div></div>`).join("")}</div>` : ""}
              ${s.bullets?.length ? `<ul style="margin:14px 0 0;padding-left:20px;display:grid;gap:8px">${s.bullets.map((b) => `<li>${esc(b)}</li>`).join("")}</ul>` : ""}
              ${s.quotes?.length ? s.quotes.map((q) => `<blockquote class="story-quote" style="background:var(--bg);border-left-color:var(--sage)">"${esc(q.text)}"<div class="small muted mt-2">— ${esc(q.source)}</div></blockquote>`).join("") : ""}
            </section>
          `).join("")}
        </div>
      `) : `<div class="empty-state"><h3>No story generated yet</h3><p class="muted">Click Regenerate above to build your privacy-audited year in review.</p></div>`}

      ${audit?.excluded_reasons?.length ? `
        <div class="card-soft">
          <div class="eyebrow" style="margin:0 0 8px">Audit Log — What Was Left Out</div>
          <ul class="small muted" style="margin:0;padding-left:18px;display:grid;gap:4px">
            ${audit.excluded_reasons.map((r) => `<li>${esc(r)}</li>`).join("")}
          </ul>
        </div>
      ` : ""}
    </div>
  `;
}

// ---------- RENDER ROUTER ----------
function render() {
  if (!S.state) return;
  syncEntryIndex();
  updateChrome();
  const root = $("viewRoot");
  if (S.view === "overview") root.innerHTML = renderOverview();
  else if (S.view === "sources") root.innerHTML = renderSources();
  else if (S.view === "insights") root.innerHTML = renderInsights();
  else if (S.view === "ask") {
    root.innerHTML = renderAsk();
    const stream = $("chatStream");
    if (stream) stream.scrollTop = stream.scrollHeight;
  } else if (S.view === "plan") root.innerHTML = renderPlan();
  else if (S.view === "story") root.innerHTML = renderStory();
  bindViewEvents();
}

let lastFocusedEl = null;

function openOverlay(id) {
  lastFocusedEl = document.activeElement;
  const el = $(id);
  if (!el) return;
  el.classList.add("open");
  el.setAttribute("aria-hidden", "false");
  const focusable = el.querySelector("button, input, textarea, select, [tabindex='0']");
  if (focusable) focusable.focus();
}

function closeOverlay(id) {
  const el = $(id);
  if (!el) return;
  el.classList.remove("open");
  el.setAttribute("aria-hidden", "true");
  if (lastFocusedEl && typeof lastFocusedEl.focus === "function") {
    lastFocusedEl.focus();
    lastFocusedEl = null;
  }
}

// ---------- EVIDENCE DRAWER ----------
function openEvidenceDrawer(entryId) {
  const entry = getEntryById(entryId);
  const body = $("drawerBody");
  if (!entry) {
    body.innerHTML = `<p class="muted">This source record is no longer in the workspace.</p>`;
  } else {
    const priv = isEntryPrivate(entry);
    const filePriv = isSourcePrivate(entry.source_id);
    body.innerHTML = `
      <div class="flex gap-2 wrap">
        <span class="badge">${esc(entry.kind)}</span>
        <span class="badge mono">${esc(entry.date || "undated")}</span>
        ${entry.row_ref ? `<span class="badge mono">${esc(entry.row_ref)}</span>` : ""}
        ${priv ? `<span class="badge badge-private">🔒 Private</span>` : `<span class="badge badge-strong">Shareable</span>`}
      </div>
      <div class="card-soft">
        <div class="small muted" style="margin-bottom:4px">From <strong>${esc(entry.source_name)}</strong></div>
        <h4 style="font-family:var(--font-serif);font-size:19px;margin:0 0 8px">${esc(entry.title)}</h4>
        <div style="white-space:pre-wrap;font-size:14px;line-height:1.6">${esc(entry.text)}</div>
      </div>
      <div class="grid-3">
        <div class="kpi-card"><div class="kpi-label">Energy</div><div class="kpi-value" style="font-size:20px">${entry.energy_score != null ? (entry.energy_score > 0 ? "+" : "") + entry.energy_score : "—"}</div></div>
        <div class="kpi-card"><div class="kpi-label">Duration</div><div class="kpi-value" style="font-size:20px">${entry.duration_hours != null ? entry.duration_hours.toFixed(1) + "h" : "—"}</div></div>
        <div class="kpi-card"><div class="kpi-label">Amount</div><div class="kpi-value" style="font-size:20px">${entry.amount != null ? "$" + entry.amount.toFixed(0) : "—"}</div></div>
      </div>
      ${filePriv
        ? `<div class="gap-admission">This entire source file is locked Private. Unlock the file in Sources & Privacy to share this entry.</div>`
        : `<button class="btn ${entry.is_private ? "btn-primary" : ""}" id="drawerTogglePrivBtn">${entry.is_private ? "Mark Entry Shareable" : "🔒 Mark Entry Private (Exclude from Story)"}</button>`
      }
    `;
    const btn = $("drawerTogglePrivBtn");
    if (btn) {
      btn.onclick = async () => {
        S.state = await apiJson(`/api/entries/${entry.id}/privacy`, {
          method: "PATCH",
          body: JSON.stringify({ is_private: !entry.is_private }),
        });
        toast(entry.is_private ? "Entry marked shareable" : "Entry locked private", "success");
        openEvidenceDrawer(entry.id);
        render();
      };
    }
  }
  $("drawerTitle").textContent = entry ? entry.source_name : "Evidence Record";
  openOverlay("evidenceDrawer");
}

// ---------- ACTIONS ----------
async function setBusy(btn, label, fn) {
  if (!btn) return fn();
  const prev = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span> ${label}`;
  try {
    return await fn();
  } finally {
    btn.disabled = false;
    btn.innerHTML = prev;
  }
}

async function runReanalyze(btn) {
  await setBusy(btn, "Analyzing…", async () => {
    S.state = await apiJson("/api/analyze", { method: "POST" });
    toast("Reflection updated with latest evidence", "success");
    render();
  });
}

async function loadSample(mode) {
  try {
    toast(`Loading ${mode === "team" ? "Northstar Team" : "Maya Chen"} 2026 sample…`);
    S.state = await apiJson("/api/sample", {
      method: "POST",
      body: JSON.stringify({ mode }),
    });
    S.storySlide = 0;
    S.insightFilter = "all";
    render();
    toast("Demo year loaded & analyzed!", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function sendQuestion(question) {
  const q = question.trim();
  if (!q) return;
  if (S.view !== "ask") {
    S.view = "ask";
    render();
  }
  const btn = $("chatSendBtn");
  const input = $("chatInput");
  if (input) input.value = "";
  await setBusy(btn, "Thinking…", async () => {
    const data = await apiJson("/api/chat", {
      method: "POST",
      body: JSON.stringify({ question: q }),
    });
    S.state = data.state;
    render();
  });
}

async function savePrivacy(patch) {
  const next = { ...(S.state.privacy || {}), ...patch };
  S.state = await apiJson("/api/privacy", {
    method: "PUT",
    body: JSON.stringify(next),
  });
  render();
  toast("Privacy rules saved — regenerate story to re-audit", "success");
}

function downloadText(filename, text, type = "text/markdown") {
  const blob = new Blob([text], { type });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}

// ---------- VIEW EVENT BINDING ----------
function bindViewEvents() {
  // Navigation shortcuts
  document.querySelectorAll("[data-goto]").forEach((el) => {
    el.onclick = () => { S.view = el.dataset.goto; render(); window.scrollTo({ top: 0, behavior: "smooth" }); };
  });

  // Citation chips anywhere
  document.querySelectorAll("[data-open-entry]").forEach((el) => {
    el.onclick = () => openEvidenceDrawer(el.dataset.openEntry);
  });

  // Quick Ask buttons
  document.querySelectorAll("[data-ask-quick]").forEach((el) => {
    el.onclick = () => sendQuestion(el.dataset.askQuick).catch((e) => toast(e.message, "error"));
  });

  // Empty state sample loaders
  const emptyMaya = $("emptyLoadMaya");
  if (emptyMaya) emptyMaya.onclick = () => loadSample("personal");
  const emptyTeam = $("emptyLoadTeam");
  if (emptyTeam) emptyTeam.onclick = () => loadSample("team");

  // Reanalyze shortcuts
  const srBtn = $("sourcesReanalyzeBtn");
  if (srBtn) srBtn.onclick = () => runReanalyze(srBtn).catch((e) => toast(e.message, "error"));
  const irBtn = $("insightsReanalyzeBtn");
  if (irBtn) irBtn.onclick = () => runReanalyze(irBtn).catch((e) => toast(e.message, "error"));

  // Upload & Drag/Drop
  const dz = $("dropzone");
  const fi = $("fileUploadInput");
  if (dz && fi) {
    const handleFiles = async (files) => {
      if (!files.length) return;
      for (const f of files) {
        const fd = new FormData();
        fd.append("file", f);
        fd.append("kind", $("uploadKindSelect").value || "");
        fd.append("is_private", $("uploadPrivateCheck").checked ? "true" : "false");
        try {
          const res = await apiJson("/api/sources/upload", { method: "POST", body: fd });
          S.state = res.state;
          toast(`Uploaded ${f.name} (${res.added_entries} entries)`, "success");
        } catch (err) {
          toast(`Failed ${f.name}: ${err.message}`, "error");
        }
      }
      render();
    };
    dz.onclick = () => fi.click();
    fi.onchange = () => handleFiles(fi.files);
    dz.ondragover = (e) => { e.preventDefault(); dz.classList.add("dragover"); };
    dz.ondragleave = () => dz.classList.remove("dragover");
    dz.ondrop = (e) => { e.preventDefault(); dz.classList.remove("dragover"); handleFiles(e.dataTransfer.files); };
  }

  // Paste Source
  const pasteBtn = $("submitPasteBtn");
  if (pasteBtn) {
    pasteBtn.onclick = async () => {
      const content = $("pasteContent").value.trim();
      if (!content) return toast("Paste some notes or CSV rows first", "error");
      try {
        const res = await apiJson("/api/sources/paste", {
          method: "POST",
          body: JSON.stringify({
            name: $("pasteName").value.trim() || "Pasted Notes",
            kind: $("pasteKind").value,
            format: $("pasteKind").value === "expense" ? "csv" : ($("pasteKind").value === "calendar" ? "ics" : "md"),
            content,
            is_private: $("pastePrivateCheck").checked,
          }),
        });
        S.state = res.state;
        toast(`Added ${res.added_entries} entries from paste`, "success");
        render();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  }

  // Privacy Redaction Rules
  const addRedBtn = $("addRedactionBtn");
  if (addRedBtn) {
    addRedBtn.onclick = async () => {
      const term = $("redactionInput").value.trim();
      if (!term) return;
      const terms = [...(S.state.privacy?.redaction_terms || [])];
      if (!terms.includes(term)) terms.push(term);
      await savePrivacy({ redaction_terms: terms });
    };
  }
  document.querySelectorAll("[data-rm-term]").forEach((el) => {
    el.onclick = () => {
      const terms = (S.state.privacy?.redaction_terms || []).filter((t) => t !== el.dataset.rmTerm);
      savePrivacy({ redaction_terms: terms });
    };
  });
  const pe = $("privEmails"), pc = $("privCurrency"), pq = $("privHideQuotes"), pb = $("privHideBlinds");
  if (pe) pe.onchange = () => savePrivacy({ auto_redact_emails: pe.checked });
  if (pc) pc.onchange = () => savePrivacy({ auto_redact_currency: pc.checked });
  if (pq) pq.onchange = () => savePrivacy({ hide_raw_quotes_in_story: pq.checked });
  if (pb) pb.onchange = () => savePrivacy({ hide_blind_spots_in_story: pb.checked });

  // Source privacy & delete
  document.querySelectorAll("[data-toggle-src-priv]").forEach((el) => {
    el.onclick = async () => {
      S.state = await apiJson(`/api/sources/${el.dataset.toggleSrcPriv}/privacy`, {
        method: "PATCH",
        body: JSON.stringify({ is_private: el.dataset.val === "true" }),
      });
      toast("Source privacy updated", "success");
      render();
    };
  });
  document.querySelectorAll("[data-delete-src]").forEach((el) => {
    el.onclick = async () => {
      if (!confirm("Remove this source and all its entries?")) return;
      S.state = await apiJson(`/api/sources/${el.dataset.deleteSrc}`, { method: "DELETE" });
      toast("Source removed");
      render();
    };
  });
  document.querySelectorAll("[data-toggle-entry-priv]").forEach((el) => {
    el.onclick = async () => {
      S.state = await apiJson(`/api/entries/${el.dataset.toggleEntryPriv}/privacy`, {
        method: "PATCH",
        body: JSON.stringify({ is_private: el.dataset.val === "true" }),
      });
      toast("Entry privacy updated", "success");
      render();
    };
  });

  // Entry filters (targeted tbody update avoids rebuilding whole view per keystroke)
  const updateFilteredTable = () => {
    const filtered = getFilteredEntries();
    const tbody = $("entryTableBody");
    const title = $("entryBrowserTitle");
    const meta = $("entryTableMeta");
    if (!tbody) return;
    tbody.innerHTML = renderEntryRows(filtered);
    if (title) title.textContent = `Individual Entries (${filtered.length})`;
    if (meta) meta.textContent = filtered.length > 60 ? `Showing first 60 of ${filtered.length} matching entries. Use search to narrow.` : "";
    tbody.querySelectorAll("[data-open-entry]").forEach((el) => {
      el.onclick = () => openEvidenceDrawer(el.dataset.openEntry);
    });
    tbody.querySelectorAll("[data-toggle-entry-priv]").forEach((el) => {
      el.onclick = async () => {
        S.state = await apiJson(`/api/entries/${el.dataset.toggleEntryPriv}/privacy`, {
          method: "PATCH",
          body: JSON.stringify({ is_private: el.dataset.val === "true" }),
        });
        toast("Entry privacy updated", "success");
        syncEntryIndex();
        updateChrome();
        updateFilteredTable();
      };
    });
  };
  const sfs = $("sourceFilterSelect");
  if (sfs) sfs.onchange = () => { S.sourceFilter = sfs.value; updateFilteredTable(); };
  const ssi = $("sourceSearchInput");
  if (ssi) {
    let timer = null;
    ssi.oninput = () => {
      S.sourceSearch = ssi.value;
      clearTimeout(timer);
      timer = setTimeout(updateFilteredTable, 120);
    };
  }

  // Insight filters & actions
  document.querySelectorAll("[data-ifilter]").forEach((el) => {
    el.onclick = () => { S.insightFilter = el.dataset.ifilter; render(); };
  });
  document.querySelectorAll("[data-challenge-id]").forEach((el) => {
    el.onclick = () => {
      const ins = (S.state.insights || []).find((i) => i.id === el.dataset.challengeId);
      if (!ins) return;
      S.challengeTargetId = ins.id;
      $("challengeOriginalBox").innerHTML = `<strong>${esc(ins.title)}</strong><div class="muted mt-2">${esc(ins.summary)}</div>`;
      $("challengeText").value = "";
      openOverlay("challengeModal");
    };
  });
  document.querySelectorAll("[data-undo-id]").forEach((el) => {
    el.onclick = async () => {
      S.state = await apiJson(`/api/insights/${el.dataset.undoId}/undo`, { method: "POST" });
      toast("Reverted last reshape");
      render();
    };
  });
  document.querySelectorAll("[data-toggle-ins-priv]").forEach((el) => {
    el.onclick = async () => {
      S.state = await apiJson(`/api/insights/${el.dataset.toggleInsPriv}`, {
        method: "PATCH",
        body: JSON.stringify({ is_private: el.dataset.val === "true" }),
      });
      render();
    };
  });
  document.querySelectorAll("[data-toggle-ins-story]").forEach((el) => {
    el.onclick = async () => {
      S.state = await apiJson(`/api/insights/${el.dataset.toggleInsStory}`, {
        method: "PATCH",
        body: JSON.stringify({ exclude_from_story: el.dataset.val === "true" }),
      });
      render();
    };
  });

  // Chat
  const cf = $("chatForm");
  if (cf) {
    cf.onsubmit = (e) => {
      e.preventDefault();
      sendQuestion($("chatInput").value).catch((err) => toast(err.message, "error"));
    };
  }
  const clearChat = $("clearChatBtn");
  if (clearChat) clearChat.onclick = async () => {
    S.state = await apiJson("/api/chat", { method: "DELETE" });
    render();
  };
  document.querySelectorAll("[data-chat-challenge]").forEach((el) => {
    el.onclick = async () => {
      const push = prompt("What did this answer miss or get wrong? Push back here:");
      if (!push || !push.trim()) return;
      try {
        const res = await apiJson(`/api/chat/${el.dataset.chatChallenge}/challenge`, {
          method: "POST",
          body: JSON.stringify({ pushback: push }),
        });
        S.state = res.state;
        render();
        toast("Re-evaluated with your pushback", "success");
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
  document.querySelectorAll("[data-promote-plan]").forEach((el) => {
    el.onclick = async () => {
      const title = prompt("Add takeaway to your 2027 Plan:", el.dataset.promotePlan.replace(/[*#\n]/g, " ").slice(0, 80));
      if (!title || !title.trim()) return;
      S.state = await apiJson("/api/plan/items", {
        method: "POST",
        body: JSON.stringify({ bucket: "start", title }),
      });
      toast("Added to 2027 Plan!", "success");
      updateChrome();
    };
  });

  // Plan
  const ph = $("planHours");
  if (ph) ph.oninput = () => { $("planHoursVal").textContent = ph.value; };
  const rp = $("regenPlanBtn");
  if (rp) rp.onclick = () => setBusy(rp, "Planning…", async () => {
    S.state = await apiJson("/api/plan/generate", {
      method: "POST",
      body: JSON.stringify({
        ambition: $("planAmbition").value,
        weekly_hours: parseInt($("planHours").value, 10) || 8,
        constraint_note: $("planConstraint").value,
      }),
    });
    toast("Generated realistic plan from your insights", "success");
    render();
  }).catch((e) => toast(e.message, "error"));

  const apf = $("addPlanForm");
  if (apf) apf.onsubmit = async (e) => {
    e.preventDefault();
    const title = $("newPlanTitle").value.trim();
    if (!title) return;
    S.state = await apiJson("/api/plan/items", {
      method: "POST",
      body: JSON.stringify({
        bucket: $("newPlanBucket").value,
        title,
        guardrail: $("newPlanGuardrail").value.trim(),
      }),
    });
    toast("Added plan item", "success");
    render();
  };
  document.querySelectorAll("[data-toggle-plan]").forEach((el) => {
    el.onchange = async () => {
      S.state = await apiJson(`/api/plan/items/${el.dataset.togglePlan}`, {
        method: "PATCH",
        body: JSON.stringify({ done: el.checked }),
      });
      render();
    };
  });
  document.querySelectorAll("[data-del-plan]").forEach((el) => {
    el.onclick = async () => {
      S.state = await apiJson(`/api/plan/items/${el.dataset.delPlan}`, { method: "DELETE" });
      render();
    };
  });
  const expPlan = $("exportPlanMdBtn");
  if (expPlan && S.state.plan) {
    expPlan.onclick = () => {
      const p = S.state.plan;
      const md = [
        `# ${p.headline}`,
        "",
        p.reality_audit,
        "",
        "## Action Items",
        ...p.items.map((i) => `- [${i.done ? "x" : " "}] **${i.bucket.toUpperCase()}**: ${i.title} — *Guardrail:* ${i.guardrail}`),
        "",
        "## Quarterly Arc",
        ...p.quarters.map((q) => `### ${q.quarter}: ${q.theme}\n${q.focus}\n- Checkpoint: ${q.checkpoint}`),
      ].join("\n");
      downloadText(`yearlens-plan-${p.year}.md`, md);
    };
  }

  // Story
  const rs = $("regenStoryBtn");
  if (rs) rs.onclick = () => setBusy(rs, "Building & auditing…", async () => {
    const res = await apiJson("/api/story/generate", {
      method: "POST",
      body: JSON.stringify({
        tone: $("storyTone").value,
        audience: $("storyAudience").value,
      }),
    });
    S.state = res.state;
    S.storySlide = 0;
    toast("Story regenerated & privacy audited!", "success");
    render();
  }).catch((e) => toast(e.message, "error"));

  const tsl = $("toggleStoryLayoutBtn");
  if (tsl) tsl.onclick = () => { S.storyViewMode = S.storyViewMode === "deck" ? "scroll" : "deck"; render(); };

  const prev = $("prevSlideBtn"), next = $("nextSlideBtn");
  if (prev) prev.onclick = () => { S.storySlide = Math.max(0, S.storySlide - 1); render(); };
  if (next) next.onclick = () => { S.storySlide = Math.min((S.state.story?.slides?.length || 1) - 1, S.storySlide + 1); render(); };
  document.querySelectorAll("[data-slide-idx]").forEach((el) => {
    el.onclick = () => { S.storySlide = parseInt(el.dataset.slideIdx, 10); render(); };
  });

  const copyLink = $("copyShareLinkBtn");
  if (copyLink && S.state.story) {
    copyLink.onclick = async () => {
      const url = `${window.location.origin}/story/${S.state.story.id}`;
      try { await navigator.clipboard.writeText(url); toast("Shareable public link copied!", "success"); }
      catch { prompt("Copy shareable link:", url); }
    };
  }
  const copyMd = $("copyStoryMdBtn");
  if (copyMd && S.state.story) {
    copyMd.onclick = async () => {
      try { await navigator.clipboard.writeText(S.state.story.summary_markdown); toast("Story Markdown copied!", "success"); }
      catch { downloadText(`yearlens-story-${S.state.year}.md`, S.state.story.summary_markdown); }
    };
  }
}

// ---------- GLOBAL SHELL WIRING ----------
function initChrome() {
  document.querySelectorAll(".nav-item").forEach((b) => {
    b.onclick = () => {
      S.view = b.dataset.view;
      $("sidebar").classList.remove("open");
      render();
      window.scrollTo({ top: 0 });
    };
  });

  $("mobileMenuBtn").onclick = () => {
    const isOpen = $("sidebar").classList.toggle("open");
    $("mobileMenuBtn").setAttribute("aria-expanded", String(isOpen));
  };
  $("closeDrawerBtn").onclick = () => closeOverlay("evidenceDrawer");
  $("evidenceDrawer").onclick = (e) => { if (e.target === $("evidenceDrawer")) closeOverlay("evidenceDrawer"); };

  document.querySelectorAll("[data-close-modal]").forEach((b) => {
    b.onclick = () => closeOverlay(b.dataset.closeModal);
  });
  document.querySelectorAll(".modal-backdrop").forEach((bd) => {
    bd.onclick = (e) => { if (e.target === bd) closeOverlay(bd.id); };
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      ["evidenceDrawer", "challengeModal", "engineModal", "workspaceModal"].forEach((id) => {
        if ($(id)?.classList.contains("open")) closeOverlay(id);
      });
    }
  });

  $("modePersonalBtn").onclick = () => { if (S.state?.mode !== "personal") loadSample("personal"); };
  $("modeTeamBtn").onclick = () => { if (S.state?.mode !== "team") loadSample("team"); };
  $("loadPersonalSampleBtn").onclick = () => loadSample("personal");
  $("loadTeamSampleBtn").onclick = () => loadSample("team");
  $("reanalyzeBtn").onclick = () => runReanalyze($("reanalyzeBtn")).catch((e) => toast(e.message, "error"));
  $("privacyPill").onclick = () => { S.view = "sources"; render(); };

  // Challenge Modal
  document.querySelectorAll("#challengeTypeTabs .pill-tab").forEach((t) => {
    t.onclick = () => {
      document.querySelectorAll("#challengeTypeTabs .pill-tab").forEach((x) => x.classList.remove("active"));
      t.classList.add("active");
      S.challengeType = t.dataset.ctype;
    };
  });
  $("submitChallengeBtn").onclick = async () => {
    const text = $("challengeText").value.trim();
    if (!text) return toast("Tell us what to change or add", "error");
    await setBusy($("submitChallengeBtn"), "Reshaping…", async () => {
      const res = await apiJson(`/api/insights/${S.challengeTargetId}/challenge`, {
        method: "POST",
        body: JSON.stringify({ challenge_type: S.challengeType, user_challenge: text }),
      });
      S.state = res.state;
      closeOverlay("challengeModal");
      toast("Conclusion reshaped & logged in revision history!", "success");
      render();
    }).catch((e) => toast(e.message, "error"));
  };

  // AI Engine Modal
  const syncEngFields = () => {
    const p = $("engProvider").value;
    $("engKeyFields").style.display = p === "local" ? "none" : "flex";
    $("engBaseUrlWrap").style.display = p === "custom" ? "block" : "none";
    if (p === "gemini" && !$("engModel").value) $("engModel").value = "gemini-2.5-flash";
    if (p === "openai" && !$("engModel").value) $("engModel").value = "gpt-4o-mini";
  };
  $("engProvider").onchange = () => {
    const p = $("engProvider").value;
    if (p === "gemini") $("engModel").value = "gemini-2.5-flash";
    else if (p === "openai") $("engModel").value = "gpt-4o-mini";
    syncEngFields();
  };
  $("enginePill").onclick = () => {
    const cfg = loadAiConfig();
    $("engProvider").value = cfg.provider || "local";
    $("engApiKey").value = cfg.api_key || "";
    $("engModel").value = cfg.model || "gemini-2.5-flash";
    $("engBaseUrl").value = cfg.base_url || "";
    $("engTestResult").textContent = "";
    syncEngFields();
    openOverlay("engineModal");
  };
  $("testEngineBtn").onclick = async () => {
    const resEl = $("engTestResult");
    resEl.textContent = "Testing connection…";
    try {
      const data = await apiJson("/api/engine/test", {
        method: "POST",
        body: JSON.stringify({
          provider: $("engProvider").value,
          api_key: $("engApiKey").value.trim(),
          model: $("engModel").value.trim(),
          base_url: $("engBaseUrl").value.trim(),
        }),
      });
      resEl.style.color = data.ok ? "var(--sage)" : "var(--rose)";
      resEl.textContent = data.message;
    } catch (err) {
      resEl.style.color = "var(--rose)";
      resEl.textContent = err.message;
    }
  };
  $("saveEngineBtn").onclick = () => {
    saveAiConfig({
      provider: $("engProvider").value,
      api_key: $("engApiKey").value.trim(),
      model: $("engModel").value.trim(),
      base_url: $("engBaseUrl").value.trim(),
    });
    $("engineModal").classList.remove("open");
    $("engineModal").setAttribute("aria-hidden", "true");
    updateChrome();
    toast("AI Engine settings saved! Hit Re-analyze to use.", "success");
  };

  // Workspace Settings Modal
  $("openWorkspaceSettingsBtn").onclick = () => {
    $("wsOwnerInput").value = S.state.owner_name;
    $("wsYearInput").value = S.state.year;
    $("wsGoalsInput").value = (S.state.stated_goals || []).join("\n");
    openOverlay("workspaceModal");
  };
  $("saveWorkspaceBtn").onclick = async () => {
    S.state = await apiJson("/api/workspace", {
      method: "PATCH",
      body: JSON.stringify({
        owner_name: $("wsOwnerInput").value.trim(),
        year: parseInt($("wsYearInput").value, 10) || 2026,
        stated_goals: $("wsGoalsInput").value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean),
      }),
    });
    closeOverlay("workspaceModal");
    render();
    toast("Workspace context saved", "success");
  };
  $("importWsInput").onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    try {
      S.state = await apiJson("/api/workspace/import", { method: "POST", body: fd });
      $("workspaceModal").classList.remove("open");
      render();
      toast("Workspace imported!", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  };
  $("clearWsBtn").onclick = async () => {
    if (!confirm("Clear all loaded sources, insights, chat, and plans?")) return;
    S.state = await apiJson("/api/workspace/clear", { method: "POST" });
    $("workspaceModal").classList.remove("open");
    render();
    toast("Workspace cleared");
  };

  // Keyboard nav for Story Deck
  document.addEventListener("keydown", (e) => {
    if (S.view === "story" && S.storyViewMode === "deck" && S.state?.story?.slides?.length) {
      if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
      if (e.key === "ArrowRight") {
        S.storySlide = Math.min(S.state.story.slides.length - 1, S.storySlide + 1);
        render();
      } else if (e.key === "ArrowLeft") {
        S.storySlide = Math.max(0, S.storySlide - 1);
        render();
      }
    }
  });
}

async function boot() {
  initChrome();
  try {
    S.state = await apiJson("/api/state");
    render();
  } catch (err) {
    $("viewRoot").innerHTML = `<div class="empty-state"><h3>Could not load workspace</h3><p class="muted">${esc(err.message)}</p></div>`;
  }
}

boot();
