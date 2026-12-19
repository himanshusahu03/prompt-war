const AI_CFG_KEY = "yearlens_ai_cfg_v1";

export function loadAiConfig() {
  try {
    const raw = localStorage.getItem(AI_CFG_KEY);
    if (!raw) return { provider: "local", api_key: "", model: "gemini-2.5-flash", base_url: "" };
    return JSON.parse(raw);
  } catch {
    return { provider: "local", api_key: "", model: "gemini-2.5-flash", base_url: "" };
  }
}

export function saveAiConfig(cfg) {
  localStorage.setItem(AI_CFG_KEY, JSON.stringify(cfg));
}

export function aiHeaders() {
  const cfg = loadAiConfig();
  const h = { "x-ai-provider": cfg.provider || "local" };
  if (cfg.api_key) h["x-ai-key"] = cfg.api_key;
  if (cfg.model) h["x-ai-model"] = cfg.model;
  if (cfg.base_url) h["x-ai-base-url"] = cfg.base_url;
  return h;
}

export async function apiJson(url, opts = {}) {
  const headers = {
    ...(opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
    ...aiHeaders(),
    ...(opts.headers || {}),
  };
  const res = await fetch(url, { ...opts, headers });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      msg = err.detail || err.message || msg;
    } catch {}
    throw new Error(msg);
  }
  return res.json();
}

export function esc(str) {
  return String(str ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[c]));
}

/** Minimal safe markdown formatter for AI chat responses & notes. */
export function renderMd(text) {
  const lines = String(text || "").split(/\r?\n/);
  let html = "";
  let inList = false;
  const inline = (s) =>
    esc(s)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/\*(.+?)\*/g, "<em>$1</em>")
      .replace(/`([^`]+)`/g, `<code class="mono" style="background:var(--bg);padding:1px 5px;border-radius:4px;font-size:12px">$1</code>`);

  for (const raw of lines) {
    const line = raw.trim();
    if (!line) {
      if (inList) { html += "</ul>"; inList = false; }
      continue;
    }
    if (line.startsWith("- ") || line.startsWith("* ")) {
      if (!inList) { html += "<ul>"; inList = true; }
      html += `<li>${inline(line.slice(2))}</li>`;
    } else {
      if (inList) { html += "</ul>"; inList = false; }
      html += `<p>${inline(line)}</p>`;
    }
  }
  if (inList) html += "</ul>";
  return html;
}
