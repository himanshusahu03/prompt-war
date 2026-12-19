import { esc } from "./api.js";

/** Dual Energy Line + Calendar/Drain Bar SVG chart across 12 months. */
export function renderYearArcChart(months = []) {
  if (!months.length) return `<p class="muted small">No monthly data yet.</p>`;
  const W = 760;
  const H = 228;
  const padL = 42;
  const padR = 20;
  const padT = 22;
  const padB = 38;
  const innerW = W - padL - padR;
  const innerH = H - padT - padB;
  const stepX = innerW / 12;

  const maxMtg = Math.max(10, ...months.map((m) => m.meeting_hours || 0));
  const yForEnergy = (v) => padT + ((2 - v) / 4) * innerH;
  const midY = yForEnergy(0);

  // Build thin-gap background bands
  const gaps = months
    .map((m, i) => {
      if (m.coverage_level !== "thin") return "";
      const x = padL + i * stepX + 3;
      return `<rect x="${x}" y="${padT}" width="${stepX - 6}" height="${innerH}" rx="6" fill="#fbf3e2" stroke="#e8cf97" stroke-dasharray="4 3" opacity="0.72" />`;
    })
    .join("");

  // Meeting load bars along the bottom
  const bars = months
    .map((m, i) => {
      const h = ((m.meeting_hours || 0) / maxMtg) * (innerH * 0.42);
      const x = padL + i * stepX + stepX * 0.28;
      const w = stepX * 0.44;
      const y = padT + innerH - h;
      const fill = m.drain_score >= 55 ? "#c2522e" : "#9ab0cc";
      return `<rect x="${x}" y="${y}" width="${w}" height="${Math.max(0, h)}" rx="3" fill="${fill}" opacity="${m.drain_score >= 55 ? 0.55 : 0.4}">
        <title>${esc(m.label)}: ${m.meeting_hours}h calendar · drain ${m.drain_score}/100</title>
      </rect>`;
    })
    .join("");

  // Energy line path (break on null months)
  let path = "";
  let open = false;
  const points = [];
  months.forEach((m, i) => {
    const cx = padL + i * stepX + stepX / 2;
    if (m.avg_energy == null) {
      open = false;
      return;
    }
    const cy = yForEnergy(m.avg_energy);
    path += open ? ` L ${cx} ${cy}` : ` M ${cx} ${cy}`;
    open = true;
    const dotCol = m.avg_energy >= 0.35 ? "#2e5e4e" : m.avg_energy <= -0.35 ? "#c2522e" : "#354f7c";
    points.push(`<circle cx="${cx}" cy="${cy}" r="5.2" fill="${dotCol}" stroke="#fff" stroke-width="2">
      <title>${esc(m.label)} · Energy: ${m.avg_energy > 0 ? "+" : ""}${m.avg_energy} · Entries: ${m.entry_count} (${esc(m.coverage_level)})</title>
    </circle>`);
  });

  const labels = months
    .map((m, i) => {
      const cx = padL + i * stepX + stepX / 2;
      const tag = m.coverage_level === "thin" ? `<text x="${cx}" y="${H - 6}" text-anchor="middle" font-size="8.5" fill="#a86d15" font-family="JetBrains Mono, monospace">thin</text>` : "";
      return `<text x="${cx}" y="${H - 19}" text-anchor="middle" font-size="11" fill="#5a554c" font-family="JetBrains Mono, monospace" font-weight="600">${esc(m.label)}</text>${tag}`;
    })
    .join("");

  return `
    <div class="chart-wrap">
      <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block" role="img" aria-labelledby="arcChartTitle arcChartDesc">
        <title id="arcChartTitle">12-month energy and calendar load chart</title>
        <desc id="arcChartDesc">Line graph showing average monthly energy from minus 2 to plus 2 alongside meeting load bars and dashed amber bands marking thin-evidence months.</desc>
        ${gaps}
        <line x1="${padL}" y1="${midY}" x2="${W - padR}" y2="${midY}" stroke="#d2c9b8" stroke-dasharray="4 4" />
        <text x="${padL - 8}" y="${padT + 8}" text-anchor="end" font-size="10" fill="#797267" font-family="JetBrains Mono, monospace">+2</text>
        <text x="${padL - 8}" y="${midY + 4}" text-anchor="end" font-size="10" fill="#797267" font-family="JetBrains Mono, monospace">0</text>
        <text x="${padL - 8}" y="${padT + innerH}" text-anchor="end" font-size="10" fill="#797267" font-family="JetBrains Mono, monospace">-2</text>
        ${bars}
        ${path ? `<path d="${path}" fill="none" stroke="#1c1a16" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" />` : ""}
        ${points.join("")}
        ${labels}
      </svg>
    </div>
    <div class="flex gap-3 wrap small muted mt-2" style="font-size:11.5px">
      <span><strong style="color:#1c1a16">●—</strong> Avg energy (−2 drained to +2 energized)</span>
      <span><strong style="color:#c2522e">▮</strong> Heavy drain / calendar load</span>
      <span><strong style="color:#a86d15">▭</strong> Thin-evidence month (dashed)</span>
    </div>
  `;
}

/** 12-Month Source Coverage Matrix Heatmap. */
export function renderCoverageHeatmap(months = []) {
  const rows = [
    { key: "journal_count", label: "Journals" },
    { key: "calendar_count", label: "Calendar" },
    { key: "expense_count", label: "Expenses" },
    { key: "project_count", label: "Projects" },
    { key: "retro_count", label: "Retros" },
  ];
  const cellCls = (n) => (n <= 0 ? "hm-0" : n === 1 ? "hm-1" : n <= 3 ? "hm-2" : "hm-3");
  return `
    <div class="chart-wrap">
      <div class="heatmap-grid" role="table" aria-label="12-month source coverage matrix">
        <div role="columnheader"><span class="sr-only">Source Type</span></div>
        ${months.map((m) => `<div class="hm-head" role="columnheader">${esc(m.label)}</div>`).join("")}
        ${rows.map((r) => `
          <div class="hm-label" role="rowheader">${r.label}</div>
          ${months.map((m) => {
            const n = m[r.key] || 0;
            const aria = `${m.label} ${r.label}: ${n} ${n === 1 ? "entry" : "entries"}`;
            return `<div class="hm-cell ${cellCls(n)}" role="cell" aria-label="${esc(aria)}" title="${esc(aria)}">${n || "·"}</div>`;
          }).join("")}
        `).join("")}
      </div>
    </div>
  `;
}

/** Compact energy bars for story preview. */
export function renderStoryMiniArc(arc = []) {
  return `<div style="display:flex;gap:5px;align-items:flex-end;height:86px;padding:12px 10px 6px;border-radius:12px;background:rgba(255,255,255,0.08);margin-top:16px">
    ${arc.map((m) => {
      const v = m.avg_energy;
      const h = v == null ? 6 : Math.max(12, Math.round(((v + 2) / 4) * 58));
      const c = v == null ? "rgba(255,255,255,0.22)" : v >= 0.3 ? "#6fc29f" : v <= -0.3 ? "#eb8665" : "#9cb7db";
      return `<div style="flex:1;display:flex;flex-direction:column;align-items:center;gap:4px">
        <div title="${esc(m.label)}: ${v == null ? 'thin data' : v}" style="width:72%;height:${h}px;background:${c};border-radius:5px 5px 2px 2px"></div>
        <span class="mono" style="font-size:9.5px;opacity:0.78">${esc(m.label)}</span>
      </div>`;
    }).join("")}
  </div>`;
}
