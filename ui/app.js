"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const GB = 1024 ** 3;
const UNITS = ["B", "KB", "MB", "GB", "TB"];

const state = {
  history: [],
  current: null,
  path: null,
  entries: [],
  total: 0,
  sortKey: "size",
  sortDir: -1,
  chart: null,
};

/* ---------------------------------------------------------------- helpers */

function fmtBytes(b) {
  if (b == null || isNaN(b)) return "–";
  let v = Math.abs(b), i = 0;
  while (v >= 1024 && i < UNITS.length - 1) { v /= 1024; i++; }
  const sign = b < 0 ? "−" : "";
  return `${sign}${v >= 100 ? v.toFixed(0) : v.toFixed(1)} ${UNITS[i]}`;
}

const fmtSigned = b => (b > 0 ? "+" : b < 0 ? "−" : "±") + fmtBytes(Math.abs(b));

const escapeHtml = s => String(s).replace(/[&<>"']/g, c => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
));

const isoDate = d =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

async function fetchJSON(url) {
  const res = await fetch(url);
  const data = await res.json();
  if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

/* ---------------------------------------------------------------- theme */

function initTheme() {
  const saved = localStorage.getItem("dd-theme");
  const prefersLight = window.matchMedia("(prefers-color-scheme: light)").matches;
  document.documentElement.dataset.theme = saved || (prefersLight ? "light" : "dark");
  $("#theme-toggle").addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("dd-theme", next);
  });
}

/* ---------------------------------------------------------------- stats + gauge */

function renderStats(c) {
  $("#stat-total").textContent = fmtBytes(c.total);
  $("#stat-used").textContent = fmtBytes(c.used);
  $("#stat-used-sub").textContent = `${c.pct}% of total`;
  $("#stat-free").textContent = fmtBytes(c.free);

  const deltaEl = $("#stat-delta");
  const deltaSub = $("#stat-delta-sub");
  deltaEl.classList.remove("pos", "neg");
  deltaSub.classList.remove("pos", "neg");
  if (c.delta == null) {
    deltaEl.textContent = "–";
    deltaSub.textContent = "no prior snapshot";
  } else {
    deltaEl.textContent = fmtSigned(c.delta);
    deltaSub.textContent = c.delta >= 0 ? "added since last snapshot" : "freed since last snapshot";
    const cls = c.delta > 0 ? "pos" : c.delta < 0 ? "neg" : "";
    if (cls) { deltaEl.classList.add(cls); deltaSub.classList.add(cls); }
  }

  $("#gauge-pct").textContent = `${c.pct}% used`;
  const fill = $("#gauge-fill");
  fill.style.width = `${Math.min(100, c.pct)}%`;
  fill.classList.toggle("warn", c.pct > 70 && c.pct <= 90);
  fill.classList.toggle("danger", c.pct > 90);

  $("#updated").textContent = "updated " + new Date().toLocaleTimeString();
}

/* ---------------------------------------------------------------- line chart */

function renderChart() {
  const svg = $("#chart");
  const rows = state.history;
  const W = 640, H = 240, padL = 48, padR = 14, padT = 14, padB = 24;

  if (!rows.length) {
    svg.innerHTML = `<text x="${W / 2}" y="${H / 2}" class="axis-label" text-anchor="middle">no snapshots yet</text>`;
    $("#chart-range").textContent = "–";
    state.chart = null;
    return;
  }

  const used = rows.map(r => r.used_bytes);
  let min = Math.min(...used), max = Math.max(...used);
  if (min === max) { min -= GB; max += GB; }
  const span = max - min;
  min -= span * 0.12;
  max += span * 0.12;

  const plotW = W - padL - padR, plotH = H - padT - padB;
  const n = rows.length;
  const xs = rows.map((_, i) => n === 1 ? padL + plotW / 2 : padL + (i * plotW) / (n - 1));
  const ys = rows.map(r => padT + (1 - (r.used_bytes - min) / (max - min)) * plotH);

  let inner = `
    <defs>
      <linearGradient id="areaGradient" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" style="stop-color: var(--accent); stop-opacity: .30"/>
        <stop offset="1" style="stop-color: var(--accent); stop-opacity: 0"/>
      </linearGradient>
    </defs>`;

  const ticks = 4;
  for (let t = 0; t <= ticks; t++) {
    const v = min + ((max - min) * t) / ticks;
    const y = padT + (1 - t / ticks) * plotH;
    inner += `<line class="grid-line" x1="${padL}" x2="${W - padR}" y1="${y}" y2="${y}"/>`;
    inner += `<text class="axis-label" x="${padL - 8}" y="${y + 3.5}" text-anchor="end">${(v / GB).toFixed(0)}G</text>`;
  }

  inner += `<text class="axis-label" x="${padL}" y="${H - 6}">${rows[0].date}</text>`;
  if (n > 1) {
    inner += `<text class="axis-label" x="${W - padR}" y="${H - 6}" text-anchor="end">${rows[n - 1].date}</text>`;
  }

  const line = xs.map((x, i) => `${i ? "L" : "M"}${x.toFixed(1)},${ys[i].toFixed(1)}`).join(" ");
  const area = `${line} L${xs[n - 1].toFixed(1)},${H - padB} L${xs[0].toFixed(1)},${H - padB} Z`;

  inner += `<path class="chart-area" d="${area}"/>`;
  inner += `<path class="chart-line" d="${line}"/>`;

  if (n <= 60) {
    xs.forEach((x, i) => { inner += `<circle class="chart-dot" cx="${x}" cy="${ys[i]}" r="3"/>`; });
  }

  svg.innerHTML = inner;
  $("#chart-range").textContent = n === 1 ? rows[0].date : `${rows[0].date} → ${rows[n - 1].date}`;
  state.chart = { xs, ys };
}

function onChartMove(ev) {
  if (!state.chart) return;
  const svg = $("#chart");
  const rect = svg.getBoundingClientRect();
  if (!rect.width) return;
  const scaleX = 640 / rect.width;
  const mx = (ev.clientX - rect.left) * scaleX;
  const { xs, ys } = state.chart;
  let best = 0, bestD = Infinity;
  xs.forEach((x, i) => {
    const d = Math.abs(x - mx);
    if (d < bestD) { bestD = d; best = i; }
  });
  const row = state.history[best];
  const tip = $("#chart-tip");
  tip.textContent = `${row.date} · ${fmtBytes(row.used_bytes)} used`;
  tip.style.left = `${(xs[best] / 640) * rect.width}px`;
  tip.style.top = `${ys[best]}px`;
  tip.classList.remove("hidden");
}

/* ---------------------------------------------------------------- heatmap */

function renderHeatmap() {
  const el = $("#heatmap");
  el.innerHTML = "";
  const map = new Map(state.history.map(r => [r.date, r]));
  const values = state.history.map(r => r.used_bytes);
  const min = values.length ? Math.min(...values) : 0;
  const max = values.length ? Math.max(...values) : 1;

  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const start = new Date(today);
  start.setDate(start.getDate() - (12 * 7 - 1));
  start.setDate(start.getDate() - start.getDay()); // align to Sunday

  for (const d = new Date(start); d <= today; d.setDate(d.getDate() + 1)) {
    const key = isoDate(d);
    const row = map.get(key);
    const cell = document.createElement("i");
    cell.className = "cell";
    if (row) {
      const t = max === min ? 1 : (row.used_bytes - min) / (max - min);
      const lvl = Math.min(5, Math.max(1, Math.ceil(t * 5)));
      cell.classList.add(`lvl-${lvl}`);
      cell.title = `${key} · ${fmtBytes(row.used_bytes)} used`;
    } else {
      cell.classList.add("empty");
      cell.title = `${key} · no snapshot`;
    }
    el.appendChild(cell);
  }
}

/* ---------------------------------------------------------------- file browser */

function renderBreadcrumb() {
  const el = $("#breadcrumb");
  el.innerHTML = "";
  const parts = state.path.split("/").filter(Boolean);
  const root = document.createElement("button");
  root.className = "crumb" + (parts.length ? "" : " current");
  root.textContent = "/";
  root.dataset.path = "/";
  el.appendChild(root);

  let acc = "";
  parts.forEach((p, i) => {
    acc += "/" + p;
    const sep = document.createElement("span");
    sep.className = "crumb-sep";
    sep.textContent = "›";
    el.appendChild(sep);

    const b = document.createElement("button");
    b.className = "crumb" + (i === parts.length - 1 ? " current" : "");
    b.textContent = p;
    b.dataset.path = acc;
    el.appendChild(b);
  });
}

function sortEntries() {
  const { sortKey, sortDir } = state;
  return [...state.entries].sort((a, b) => {
    if (sortKey === "name") return a.name.localeCompare(b.name) * sortDir;
    return (a.size - b.size) * sortDir;
  });
}

function renderBrowser() {
  const body = $("#browser-body");
  const entries = sortEntries();
  const max = Math.max(1, ...entries.map(e => e.size));

  if (!entries.length) {
    body.innerHTML = `<tr><td colspan="3" class="muted empty">empty folder</td></tr>`;
    return;
  }

  body.innerHTML = entries.map(e => {
    const pct = Math.max(0.5, (e.size / max) * 100);
    const badge = e.is_dir ? `<span class="badge dir">dir</span>` : `<span class="badge">file</span>`;
    const chev = e.is_dir ? `<span class="chev">▸</span>` : `<span class="chev">·</span>`;
    return `<tr data-path="${escapeHtml(e.path)}" data-dir="${e.is_dir}">
      <td>
        <div class="name-cell">${chev}${badge}<span class="name-text" title="${escapeHtml(e.name)}">${escapeHtml(e.name)}</span></div>
      </td>
      <td class="col-size mono">${fmtBytes(e.size)}</td>
      <td><div class="size-bar"><i style="width:${pct.toFixed(1)}%"></i></div></td>
    </tr>`;
  }).join("");
}

async function loadPath(path) {
  state.path = path;
  state.entries = [];
  renderBreadcrumb();
  $("#file-detail").classList.add("hidden");
  $("#browser-meta").textContent = "scanning…";
  $("#browser-body").innerHTML =
    `<tr><td colspan="3" class="muted empty"><span class="spinner"></span>scanning ${escapeHtml(path)}…</td></tr>`;

  try {
    const data = await fetchJSON(`/api/scan?path=${encodeURIComponent(path)}`);
    if (data.type === "file") {
      showFileDetail(data.path, data.size);
      return;
    }
    state.entries = data.entries;
    state.total = data.total;
    $("#browser-meta").textContent =
      `${data.entries.length} items · ${fmtBytes(data.total)}${data.cached ? " · cached" : ""}`;
    renderBrowser();
  } catch (err) {
    $("#browser-meta").textContent = "error";
    $("#browser-body").innerHTML =
      `<tr><td colspan="3" class="muted empty">could not scan: ${escapeHtml(err.message)}</td></tr>`;
  }
}

function showFileDetail(path, size) {
  const el = $("#file-detail");
  el.innerHTML = `<span>file</span><strong class="mono">${escapeHtml(path)}</strong><span class="mono">${fmtBytes(size)}</span>`;
  el.classList.remove("hidden");
}

function initBrowser() {
  $("#breadcrumb").addEventListener("click", ev => {
    const b = ev.target.closest(".crumb");
    if (b && !b.classList.contains("current")) loadPath(b.dataset.path);
  });

  $("#browser-body").addEventListener("click", ev => {
    const tr = ev.target.closest("tr[data-path]");
    if (!tr) return;
    const path = tr.dataset.path;
    if (tr.dataset.dir === "true") {
      loadPath(path);
    } else {
      document.querySelectorAll("#browser-body tr.selected").forEach(r => r.classList.remove("selected"));
      tr.classList.add("selected");
      fetchJSON(`/api/scan?path=${encodeURIComponent(path)}`)
        .then(d => showFileDetail(d.path, d.size))
        .catch(() => {});
    }
  });

  document.querySelectorAll("th.sortable").forEach(th => {
    th.addEventListener("click", () => {
      const key = th.dataset.sort;
      if (state.sortKey === key) state.sortDir *= -1;
      else { state.sortKey = key; state.sortDir = key === "name" ? 1 : -1; }
      document.querySelectorAll("th.sortable").forEach(t => t.classList.remove("sorted"));
      th.classList.add("sorted");
      renderBrowser();
    });
  });
}

/* ---------------------------------------------------------------- largest files */

const largest = { files: [], timer: null };

function renderLargest(data) {
  largest.files = data.files || [];
  $("#largest-refresh").disabled = data.status === "scanning";
  const statusEl = $("#largest-status");
  if (data.status === "scanning") {
    statusEl.innerHTML = `<span class="spinner"></span>scanning disk${data.generated_at ? ` · cached from ${data.generated_at}` : ""}…`;
  } else {
    statusEl.textContent = data.generated_at ? `scanned ${data.generated_at} · ${data.root}` : "–";
  }

  const body = $("#largest-body");
  if (!largest.files.length) {
    body.innerHTML = `<tr><td colspan="4" class="muted empty">${
      data.status === "scanning" ? "scanning disk… this can take a minute" : "no files found"
    }</td></tr>`;
    return;
  }

  const max = Math.max(1, ...largest.files.map(f => f.size));
  body.innerHTML = largest.files.map((f, i) => {
    const pct = Math.max(0.5, (f.size / max) * 100);
    return `<tr data-path="${escapeHtml(f.path)}">
      <td class="col-rank mono muted">${i + 1}</td>
      <td class="col-size mono">${fmtBytes(f.size)}</td>
      <td><span class="path-text mono" title="${escapeHtml(f.path)}">${escapeHtml(f.path)}</span></td>
      <td><div class="size-bar"><i style="width:${pct.toFixed(1)}%"></i></div></td>
    </tr>`;
  }).join("");
}

async function loadLargest(force = false) {
  const limit = $("#largest-limit").value;
  try {
    const data = await fetchJSON(`/api/largest?limit=${limit}${force ? "&refresh=1" : ""}`);
    renderLargest(data);
    clearTimeout(largest.timer);
    if (data.status === "scanning") {
      largest.timer = setTimeout(() => loadLargest(false), 2000);
    }
  } catch (err) {
    $("#largest-status").textContent = "error: " + err.message;
  }
}

function switchTab(name) {
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.dataset.tab === name));
  $("#view-browser").classList.toggle("hidden", name !== "browser");
  $("#view-largest").classList.toggle("hidden", name !== "largest");
  // Always reload: cached results are instant and deleted files are filtered.
  if (name === "largest") loadLargest();
}

function initTabs() {
  document.querySelectorAll(".tab").forEach(t =>
    t.addEventListener("click", () => switchTab(t.dataset.tab)));
  $("#largest-limit").addEventListener("change", () => loadLargest());
  $("#largest-refresh").addEventListener("click", () => loadLargest(true));
  $("#largest-body").addEventListener("click", ev => {
    const tr = ev.target.closest("tr[data-path]");
    if (!tr) return;
    const dir = tr.dataset.path.replace(/\/[^/]*$/, "") || "/";
    switchTab("browser");
    loadPath(dir);
  });
}

/* ---------------------------------------------------------------- boot */

async function loadCurrent() {
  try {
    const c = await fetchJSON("/api/current");
    state.current = c;
    renderStats(c);
    if (!state.path) loadPath(c.home);
  } catch { /* server not reachable */ }
}

async function loadHistory() {
  try {
    const h = await fetchJSON("/api/history");
    state.history = h.rows;
    renderChart();
    renderHeatmap();
  } catch { /* ignore */ }
}

function boot() {
  initTheme();
  initBrowser();
  initTabs();
  $("#chart").addEventListener("mousemove", onChartMove);
  $("#chart").addEventListener("mouseleave", () => $("#chart-tip").classList.add("hidden"));
  loadCurrent();
  loadHistory();
  setInterval(loadCurrent, 30000);
  setInterval(loadHistory, 5 * 60000);
}

document.addEventListener("DOMContentLoaded", boot);
