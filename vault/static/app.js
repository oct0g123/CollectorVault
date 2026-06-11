/* Vault SPA — vanilla JS, hash-routed. Talks to the /api JSON endpoints. */

const app = document.getElementById("app");
let META = null; // enum lists for dropdowns, loaded once

// --------------------------------------------------------------------------
// Small utilities
// --------------------------------------------------------------------------
const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, props = {}, ...kids) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "html") node.innerHTML = v;
    else if (k.startsWith("on") && typeof v === "function")
      node.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined) node.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid == null) continue;
    node.append(kid.nodeType ? kid : document.createTextNode(kid));
  }
  return node;
};

const money = (s) => {
  if (s === null || s === undefined || s === "") return "—";
  const n = parseFloat(s);
  return "$" + n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
};
const gainOf = (item) => {
  if (item.current_value == null || item.acquired_price == null) return null;
  return parseFloat(item.current_value) - parseFloat(item.acquired_price);
};
const gainClass = (g) => (g == null ? "gain-zero" : g > 0 ? "gain-pos" : g < 0 ? "gain-neg" : "gain-zero");
const signedMoney = (g) => (g == null ? "—" : (g >= 0 ? "+" : "−") + money(Math.abs(g).toFixed(2)));

function toast(msg, isErr = false) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.className = "toast" + (isErr ? " err" : "");
  setTimeout(() => (t.className = "toast hidden"), 2800);
}

// --------------------------------------------------------------------------
// API
// --------------------------------------------------------------------------
async function api(path, opts = {}) {
  const res = await fetch("/api" + path, opts);
  if (res.status === 204) return null;
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ? JSON.stringify(body.detail) : res.statusText);
  return body;
}
const apiJSON = (path, method, data) =>
  api(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });

// --------------------------------------------------------------------------
// Router
// --------------------------------------------------------------------------
const routes = [
  [/^#\/dashboard$/, () => viewDashboard()],
  [/^#\/browse$/, () => viewBrowse()],
  [/^#\/add$/, () => viewForm(null)],
  [/^#\/edit\/(\d+)$/, (m) => viewForm(parseInt(m[1]))],
  [/^#\/item\/(\d+)$/, (m) => viewDetail(parseInt(m[1]))],
];

let activeCharts = []; // destroyed on each navigation to avoid leaks

async function router() {
  activeCharts.forEach((c) => { try { c.destroy(); } catch (e) {} });
  activeCharts = [];
  const hash = location.hash || "#/dashboard";
  for (const a of document.querySelectorAll(".nav a[data-nav]")) a.classList.remove("active");
  for (const [re, handler] of routes) {
    const m = hash.match(re);
    if (m) {
      try { await handler(m); } catch (e) { renderError(e); }
      return;
    }
  }
  location.hash = "#/dashboard";
}

function renderError(e) {
  app.replaceChildren(el("div", { class: "empty" }, "Something went wrong: " + e.message));
}

// --------------------------------------------------------------------------
// Dashboard view
// --------------------------------------------------------------------------
const CAT_COLORS = {
  sports_card: "#58a6ff", lego: "#e3b341", train: "#56d364", other: "#8b949e",
};
const ACCENT = "#2dd4bf";

function chartsAvailable() { return typeof window.Chart !== "undefined"; }

function makeChart(canvas, config) {
  if (!chartsAvailable()) return null;
  const c = new Chart(canvas, config);
  activeCharts.push(c);
  return c;
}

async function viewDashboard() {
  document.querySelector('.nav a[data-nav="dashboard"]')?.classList.add("active");
  const d = await api("/dashboard");

  if (d.total_count === 0) {
    app.replaceChildren(
      el("div", { class: "page-head" }, el("h1", {}, "Dashboard")),
      el("div", { class: "empty" }, "Nothing here yet. ",
        el("a", { class: "btn-link", href: "#/add" }, "Add your first item"), "."));
    return;
  }

  const gain = parseFloat(d.total_gain);
  const gpct = d.total_gain_pct != null ? ` (${(d.total_gain_pct * 100).toFixed(1)}%)` : "";

  const stat = (label, value, cls = "") =>
    el("div", { class: "stat" },
      el("div", { class: "stat-label" }, label),
      el("div", { class: "stat-value num " + cls }, value));

  const statRow = el("div", { class: "stat-row" },
    stat("Collection value", money(d.total_value)),
    stat("Cost basis", money(d.total_cost)),
    stat("Unrealized gain", signedMoney(gain) + gpct, gainClass(gain)),
    stat("Items", String(d.total_count)));

  // Charts row
  const donutCanvas = el("canvas");
  const lineCanvas = el("canvas");
  const chartsRow = el("div", { class: "dash-charts" },
    el("div", { class: "panel" }, el("h2", {}, "Value by category"),
      el("div", { class: "chart-box" }, donutCanvas)),
    el("div", { class: "panel" }, el("h2", {}, "Value over time"),
      el("div", { class: "chart-box" }, lineCanvas)));

  // Movers
  const moverList = (title, items, emptyMsg) =>
    el("div", { class: "panel" }, el("h2", {}, title),
      items.length
        ? el("ul", { class: "mover-list" }, ...items.map(moverRow))
        : el("p", { class: "subtle" }, emptyMsg));
  const moversRow = el("div", { class: "dash-charts" },
    moverList("Top gainers", d.top_gainers, "No gains yet."),
    moverList("Top losers", d.top_losers, "No losses — nice."));

  // Recent
  const recent = el("div", { class: "section" },
    el("h2", {}, "Recently added"),
    el("div", { class: "grid" }, ...d.recent.map(miniCard)));

  app.replaceChildren(
    el("div", { class: "page-head" },
      el("h1", {}, "Dashboard"),
      el("div", { class: "actions" },
        el("button", { class: "btn", onclick: exportCSV }, "Export CSV"),
        el("button", { class: "btn", onclick: exportPDF }, "Insurance PDF"))),
    statRow,
    chartsRow,
    moversRow,
    recent,
    d.unvalued_count
      ? el("p", { class: "subtle", style: "margin-top:18px" },
          `${d.unvalued_count} item(s) have no valuation yet and contribute $0 to current value.`)
      : null);

  // Draw charts (after nodes are in the DOM)
  const cats = Object.entries(d.by_category);
  makeChart(donutCanvas, {
    type: "doughnut",
    data: {
      labels: cats.map(([k]) => k.replace(/_/g, " ")),
      datasets: [{
        data: cats.map(([, v]) => parseFloat(v.value)),
        backgroundColor: cats.map(([k]) => CAT_COLORS[k] || "#8b949e"),
        borderColor: "#161b22", borderWidth: 2,
      }],
    },
    options: {
      plugins: { legend: { labels: { color: "#9aa7b4" } },
        tooltip: { callbacks: { label: (ctx) => ` ${ctx.label}: ${money(ctx.parsed)}` } } },
      cutout: "62%",
    },
  });

  const vot = d.value_over_time;
  makeChart(lineCanvas, {
    type: "line",
    data: {
      labels: vot.map((p) => p.date),
      datasets: [
        { label: "Value", data: vot.map((p) => parseFloat(p.value)), borderColor: ACCENT,
          backgroundColor: "rgba(45,212,191,.12)", fill: true, tension: .25, pointRadius: 0, stepped: true },
        { label: "Cost basis", data: vot.map((p) => parseFloat(p.cost)), borderColor: "#6b7682",
          borderDash: [5, 4], fill: false, tension: 0, pointRadius: 0, stepped: true },
      ],
    },
    options: {
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { labels: { color: "#9aa7b4" } },
        tooltip: { callbacks: { label: (ctx) => ` ${ctx.dataset.label}: ${money(ctx.parsed.y)}` } } },
      scales: {
        x: { ticks: { color: "#6b7682", maxRotation: 0, autoSkip: true, maxTicksLimit: 8 }, grid: { color: "#222932" } },
        y: { ticks: { color: "#6b7682", callback: (v) => "$" + v.toLocaleString() }, grid: { color: "#222932" } },
      },
    },
  });

  if (!chartsAvailable()) {
    for (const box of document.querySelectorAll(".chart-box"))
      box.replaceChildren(el("p", { class: "subtle" }, "Charts need an internet connection (Chart.js CDN) — figures above are unaffected."));
  }
}

function moverRow(b) {
  const g = b.gain != null ? parseFloat(b.gain) : null;
  const pct = b.gain_pct != null ? ` · ${(b.gain_pct * 100).toFixed(0)}%` : "";
  return el("li", { onclick: () => (location.hash = `#/item/${b.id}`) },
    el("span", { class: "mover-thumb" },
      b.thumb_path ? el("img", { src: "/" + b.thumb_path, alt: "" }) : el("span", { class: "noimg" }, "▤")),
    el("span", { class: "mover-name" }, b.name),
    el("span", { class: `num ${gainClass(g)}` }, signedMoney(g) + pct));
}

function miniCard(b) {
  const g = b.gain != null ? parseFloat(b.gain) : null;
  return el("a", { class: "card", href: `#/item/${b.id}` },
    el("div", { class: "card-thumb" },
      b.thumb_path ? el("img", { src: "/" + b.thumb_path, alt: "", loading: "lazy" }) : el("span", { class: "noimg" }, "▤")),
    el("div", { class: "card-body" },
      el("div", { class: "card-name" }, b.name),
      el("div", { class: "card-meta" },
        el("span", { class: "card-value num" }, money(b.current_value)),
        el("span", { class: `num ${gainClass(g)}`, style: "font-size:13px" }, signedMoney(g)))));
}

function download(url, label) {
  const a = document.createElement("a");
  a.href = url;
  a.download = "";
  document.body.appendChild(a);
  a.click();
  a.remove();
  toast(`Downloading ${label}…`);
}
const exportCSV = () => download("/api/export/csv", "CSV");
const exportPDF = () => download("/api/export/insurance-pdf", "insurance PDF");

// --------------------------------------------------------------------------
// Browse view
// --------------------------------------------------------------------------
const browseState = { category: "", status: "", tag: "", q: "", sort: "created" };

async function viewBrowse() {
  document.querySelector('.nav a[data-nav="browse"]')?.classList.add("active");
  const tags = await api("/tags");

  const select = (key, label, options) =>
    el("select", { onchange: (e) => { browseState[key] = e.target.value; refreshGrid(); } },
      el("option", { value: "" }, label),
      ...options.map((o) =>
        el("option", { value: o, ...(browseState[key] === o ? { selected: "" } : {}) },
          o.replace(/_/g, " "))));

  const filters = el("div", { class: "filters" },
    el("input", { type: "search", placeholder: "Search name or notes…", value: browseState.q,
      oninput: debounce((e) => { browseState.q = e.target.value; refreshGrid(); }, 250) }),
    select("category", "All categories", META.categories),
    select("status", "All statuses", META.statuses),
    select("tag", "All tags", tags.map((t) => t.name)),
    el("select", { onchange: (e) => { browseState.sort = e.target.value; refreshGrid(); } },
      ...[["created", "Newest"], ["value", "Value"], ["gain", "Gain"],
          ["acquired", "Acquired"], ["name", "Name"]].map(([v, l]) =>
        el("option", { value: v, ...(browseState.sort === v ? { selected: "" } : {}) }, l))));

  app.replaceChildren(
    el("div", { class: "page-head" },
      el("h1", {}, "Collection"),
      el("button", { class: "btn", onclick: exportCSV }, "Export CSV")),
    filters,
    el("div", { id: "grid", class: "grid" }, el("div", { class: "loading" }, "Loading…")));

  refreshGrid();
}

async function refreshGrid() {
  const grid = document.getElementById("grid");
  if (!grid) return;
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(browseState)) if (v) params.set(k, v);
  const items = await api("/items?" + params.toString());
  if (!items.length) {
    grid.replaceChildren(el("div", { class: "empty" }, "No items match. Try adding one."));
    return;
  }
  grid.replaceChildren(...items.map(itemCard));
}

function itemCard(item) {
  const primary = item.photos.find((p) => p.is_primary) || item.photos[0];
  const g = gainOf(item);
  return el("a", { class: "card", href: `#/item/${item.id}` },
    el("div", { class: "card-thumb" },
      primary
        ? el("img", { src: "/" + (primary.thumb_path || primary.file_path), alt: "", loading: "lazy" })
        : el("span", { class: "noimg" }, "▤")),
    el("div", { class: "card-body" },
      el("div", { class: "card-name" }, item.name),
      el("div", {},
        el("span", { class: `badge cat cat-${item.category}` }, item.category.replace(/_/g, " ")),
        item.status !== "owned" ? el("span", { class: `badge status-${item.status}`, style: "margin-left:6px" }, item.status) : null),
      el("div", { class: "card-meta" },
        el("span", { class: "card-value num" }, money(item.current_value)),
        el("span", { class: `num ${gainClass(g)}`, style: "font-size:13px" }, signedMoney(g)))));
}

// --------------------------------------------------------------------------
// Detail view
// --------------------------------------------------------------------------
async function viewDetail(id) {
  const item = await api(`/items/${id}`);
  const g = gainOf(item);
  const gpct = (g != null && item.acquired_price && parseFloat(item.acquired_price) !== 0)
    ? ` (${(g / parseFloat(item.acquired_price) * 100).toFixed(1)}%)` : "";

  // ---- Gallery ----
  let selected = item.photos.find((p) => p.is_primary) || item.photos[0];
  const mainImg = el("div", { class: "gallery-main" });
  const renderMain = () => {
    mainImg.replaceChildren(selected
      ? el("img", { src: "/" + selected.file_path, alt: item.name, onclick: () => openLightbox("/" + selected.file_path) })
      : el("span", { class: "noimg" }, "▤"));
  };
  renderMain();

  const thumbStrip = el("div", { class: "thumbs" });
  const renderThumbs = () => {
    thumbStrip.replaceChildren(...item.photos.map((p) => {
      const t = el("div", { class: "thumb" + (selected && p.id === selected.id ? " sel" : "") },
        el("img", { src: "/" + (p.thumb_path || p.file_path), alt: "",
          onclick: () => { selected = p; renderMain(); renderThumbs(); } }),
        p.is_primary ? el("span", { class: "star" }, "★") : null);
      return t;
    }));
  };
  renderThumbs();

  const dropzone = makeDropzone(async (files) => {
    await uploadPhotos(id, files);
    location.reload(); // simplest reliable refresh of gallery state
  });

  const photoActions = el("div", { class: "actions", style: "margin-top:10px" },
    selected && !selected.is_primary
      ? el("button", { class: "btn", onclick: async () => { await api(`/photos/${selected.id}/primary`, { method: "POST" }); toast("Primary photo set"); location.reload(); } }, "Set as primary")
      : null,
    selected
      ? el("button", { class: "btn btn-danger", onclick: async () => { if (confirm("Delete this photo?")) { await api(`/photos/${selected.id}`, { method: "DELETE" }); toast("Photo deleted"); location.reload(); } } }, "Delete photo")
      : null);

  // ---- Metadata ----
  const rows = [];
  const row = (k, v) => { if (v != null && v !== "") rows.push(el("div", { class: "meta-row" }, el("span", { class: "k" }, k), el("span", { class: "v num" }, String(v)))); };
  row("Category", item.category.replace(/_/g, " "));
  row("Status", item.status);
  row("Quantity", item.quantity);
  row("Location", item.location);
  row("Acquired", item.acquired_date);
  row("Paid", money(item.acquired_price));
  row("From", item.acquired_from);
  if (item.status === "sold") { row("Sold", item.sold_date); row("Sold price", money(item.sold_price)); }
  detailFieldsFor(item).forEach(([k, v]) => row(k, v));

  const sampleNote = lowConfidenceNote(item);

  // Valuation history chart (drawn after mount) + manual entry form.
  const valCanvas = el("canvas");
  const showValChart = item.valuations.length >= 2;
  const valSection = el("div", { class: "section" },
    el("h2", {}, "Valuation history"),
    sampleNote,
    showValChart ? el("div", { class: "chart-box sm" }, valCanvas) : null,
    item.valuations.length
      ? el("ul", { class: "val-list" }, ...[...item.valuations].reverse().map(valRow))
      : el("p", { class: "subtle" }, "No valuations yet."),
    valuationForm(item.id),
    el("div", { class: "actions", style: "margin-top:6px" },
      el("button", { class: "btn", onclick: (e) => refreshValue(item.id, e.target) }, "↻ Refresh value (eBay)"),
      el("a", { class: "btn", href: item.ebay_sold_url, target: "_blank", rel: "noopener" },
        "Check eBay sold comps ↗")));

  app.replaceChildren(
    el("div", { class: "page-head" },
      el("div", {}, el("a", { class: "btn-link", href: "#/browse" }, "← Back"), el("h1", { style: "margin-top:6px" }, item.name)),
      el("div", { class: "actions" },
        el("a", { class: "btn", href: `#/edit/${item.id}` }, "Edit"),
        el("button", { class: "btn btn-danger", onclick: () => deleteItem(item) }, "Delete"))),
    el("div", { class: "detail" },
      el("div", {}, mainImg, thumbStrip, photoActions, dropzone),
      el("div", {},
        el("div", { class: "big-value num" }, money(item.current_value)),
        el("div", { class: `num ${gainClass(g)}`, style: "margin-bottom:18px" }, signedMoney(g) + gpct + " since acquisition"),
        ...rows,
        item.tags.length ? el("div", { style: "margin-top:14px;display:flex;gap:6px;flex-wrap:wrap" }, ...item.tags.map((t) => el("span", { class: "chip" }, t.name))) : null,
        item.description ? el("p", { class: "subtle", style: "margin-top:14px" }, item.description) : null,
        valSection)));

  // Draw the per-item valuation history line once it's in the DOM.
  if (showValChart) {
    const pts = [...item.valuations].sort((a, b) => new Date(a.recorded_at) - new Date(b.recorded_at));
    makeChart(valCanvas, {
      type: "line",
      data: {
        labels: pts.map((v) => new Date(v.recorded_at).toLocaleDateString()),
        datasets: [{
          label: "Value", data: pts.map((v) => parseFloat(v.value)),
          borderColor: ACCENT, backgroundColor: "rgba(45,212,191,.12)", fill: true,
          tension: .25, pointRadius: 2,
        }],
      },
      options: {
        plugins: { legend: { display: false },
          tooltip: { callbacks: { label: (ctx) => " " + money(ctx.parsed.y) } } },
        scales: {
          x: { ticks: { color: "#6b7682", maxTicksLimit: 6 }, grid: { color: "#222932" } },
          y: { ticks: { color: "#6b7682", callback: (v) => "$" + v.toLocaleString() }, grid: { color: "#222932" } },
        },
      },
    });
  }
}

async function refreshValue(itemId, btn) {
  if (btn) { btn.disabled = true; btn.textContent = "Fetching…"; }
  try {
    await api(`/items/${itemId}/revalue?provider=ebay`, { method: "POST" });
    toast("Value refreshed from eBay");
    viewDetail(itemId);
  } catch (e) {
    // Strip JSON quoting from FastAPI detail strings for a cleaner message.
    toast(e.message.replace(/^"|"$/g, ""), true);
    if (btn) { btn.disabled = false; btn.textContent = "↻ Refresh value (eBay)"; }
  }
}

function valuationForm(itemId) {
  const value = el("input", { type: "text", inputmode: "decimal", placeholder: "Value", required: "" });
  const low = el("input", { type: "text", inputmode: "decimal", placeholder: "Low (opt)" });
  const high = el("input", { type: "text", inputmode: "decimal", placeholder: "High (opt)" });
  const notes = el("input", { type: "text", placeholder: "Notes (opt)" });
  return el("form", { class: "val-form", onsubmit: async (e) => {
      e.preventDefault();
      const v = value.value.trim();
      if (!v) { toast("Enter a value", true); return; }
      try {
        await apiJSON(`/items/${itemId}/valuations`, "POST", {
          value: v,
          low: low.value.trim() || null,
          high: high.value.trim() || null,
          notes: notes.value.trim() || null,
        });
        toast("Valuation added");
        viewDetail(itemId);
      } catch (err) { toast("Failed: " + err.message, true); }
    } },
    value, low, high, notes,
    el("button", { class: "btn btn-primary", type: "submit" }, "Add valuation"));
}

function valRow(v) {
  const range = v.low && v.high ? ` (${money(v.low)}–${money(v.high)})` : "";
  const n = v.sample_size != null ? ` · n=${v.sample_size}` : "";
  const date = new Date(v.recorded_at).toLocaleDateString();
  return el("li", {},
    el("span", {}, el("span", { class: "num" }, money(v.value)),
      el("span", { class: "subtle" }, range),
      el("span", { class: "chip", style: "margin-left:8px" }, v.source.replace(/_/g, " "))),
    el("span", { class: "subtle num" }, date + n));
}

function lowConfidenceNote(item) {
  const latest = item.valuations[item.valuations.length - 1];
  if (latest && latest.sample_size != null && latest.sample_size < 5)
    return el("p", { class: "lowconf", style: "font-size:13px" },
      `⚠ Low confidence: latest estimate based on only ${latest.sample_size} comp(s).`);
  return null;
}

function detailFieldsFor(item) {
  const out = [];
  const d = item.card_details || item.lego_details || item.train_details;
  if (!d) return out;
  if (item.card_details) {
    const c = item.card_details;
    out.push(["Player", c.player], ["Year", c.year], ["Set", c.brand], ["Card #", c.card_number],
      ["Parallel", c.parallel], ["Serial", c.serial_numbered]);
    if (c.graded) out.push(["Grade", [c.grading_company, c.grade].filter(Boolean).join(" ")], ["Cert #", c.cert_number]);
  } else if (item.lego_details) {
    const l = item.lego_details;
    out.push(["Set #", l.set_number], ["Theme", l.theme], ["Pieces", l.piece_count],
      ["Minifigs", l.minifig_count], ["Condition", l.condition], ["Retired", l.retired ? "yes" : null]);
  } else if (item.train_details) {
    const t = item.train_details;
    out.push(["Scale", t.scale], ["Road name", t.road_name], ["Type", t.item_type],
      ["Manufacturer", t.manufacturer], ["Product #", t.product_number],
      ["DCC", t.dcc_equipped == null ? null : t.dcc_equipped ? "yes" : "no"], ["Condition", t.condition]);
  }
  return out.filter(([, v]) => v != null && v !== "");
}

async function deleteItem(item) {
  if (!confirm(`Delete "${item.name}"? This also removes its photos and cannot be undone.`)) return;
  await api(`/items/${item.id}`, { method: "DELETE" });
  toast("Item deleted");
  location.hash = "#/browse";
}

// --------------------------------------------------------------------------
// Add / edit form
// --------------------------------------------------------------------------
async function viewForm(id) {
  const editing = id != null;
  const item = editing ? await api(`/items/${id}`) : null;
  document.querySelector('.nav a[data-nav="add"]')?.classList.toggle("active", !editing);

  let category = item ? item.category : "sports_card";

  const f = {}; // name -> input element
  const input = (name, props = {}) => (f[name] = el("input", { name, ...props }));
  const field = (label, node, hint) =>
    el("div", { class: "field" }, el("label", {}, label), node, hint ? el("div", { class: "hint" }, hint) : null);

  // ---- Common fields ----
  const nameInput = input("name", { value: item?.name || "", required: "" });
  const catSelect = el("select", { name: "category", disabled: editing ? "" : null,
    onchange: (e) => { category = e.target.value; renderDetailCard(); } },
    ...META.categories.map((c) => el("option", { value: c, ...(category === c ? { selected: "" } : {}) }, c.replace(/_/g, " "))));
  const statusSelect = el("select", { name: "status" },
    ...META.statuses.map((s) => el("option", { value: s, ...((item?.status || "owned") === s ? { selected: "" } : {}) }, s)));

  const commonCard = el("div", { class: "form-card" },
    el("h2", {}, editing ? "Item" : "New item"),
    field("Name", nameInput),
    el("div", { class: "form-grid" },
      field("Category", catSelect),
      field("Status", statusSelect),
      field("Quantity", input("quantity", { type: "number", min: "1", value: item?.quantity ?? 1 })),
      field("Location", input("location", { value: item?.location || "" })),
      field("Acquired price", input("acquired_price", { type: "text", inputmode: "decimal", value: item?.acquired_price || "" })),
      field("Acquired from", input("acquired_from", { value: item?.acquired_from || "" })),
      field("Acquired date", input("acquired_date", { type: "date", value: item?.acquired_date || "" })),
      field("Tags", input("tags", { value: (item?.tags || []).map((t) => t.name).join(", "), placeholder: "comma, separated" }))),
    field("Description", el("textarea", { name: "description" }, item?.description || "")),
    field("Valuation search query", input("search_query", { value: item?.search_query || "" }),
      "Used by valuation providers. Leave blank to auto-generate from the fields above."));

  // Sold fields shown only when status = sold
  const soldCard = el("div", { class: "form-card" }, el("h2", {}, "Sale"),
    el("div", { class: "form-grid" },
      field("Sold date", input("sold_date", { type: "date", value: item?.sold_date || "" })),
      field("Sold price", input("sold_price", { type: "text", inputmode: "decimal", value: item?.sold_price || "" }))));
  const syncSold = () => soldCard.classList.toggle("hidden", statusSelect.value !== "sold");
  statusSelect.addEventListener("change", syncSold);

  // ---- Detail card (category-specific) ----
  const detailHost = el("div");
  function renderDetailCard() { detailHost.replaceChildren(buildDetailCard(category, item, f)); }
  renderDetailCard();

  const formEl = el("form", { onsubmit: (e) => { e.preventDefault(); submitForm(id, category, f); } },
    commonCard, soldCard, detailHost,
    el("div", { class: "actions" },
      el("button", { class: "btn btn-primary", type: "submit" }, editing ? "Save changes" : "Add item"),
      el("a", { class: "btn", href: editing ? `#/item/${id}` : "#/browse" }, "Cancel")));

  app.replaceChildren(
    el("div", { class: "page-head" }, el("h1", {}, editing ? "Edit item" : "Add item")),
    formEl);
  syncSold();
}

function buildDetailCard(category, item, f) {
  const input = (name, props = {}) => (f[name] = el("input", { name, ...props }));
  const sel = (name, value, options, blank) => (f[name] = el("select", { name },
    blank ? el("option", { value: "" }, blank) : null,
    ...options.map((o) => el("option", { value: o, ...(value === o ? { selected: "" } : {}) }, o.replace(/_/g, " ")))));
  const check = (name, checked) => (f[name] = el("input", { type: "checkbox", name, ...(checked ? { checked: "" } : {}) }));
  const field = (label, node) => el("div", { class: "field" }, el("label", {}, label), node);
  const checkRow = (label, node) => el("div", { class: "field checkbox-row" }, node, el("label", { style: "margin:0" }, label));
  const card = el("div", { class: "form-card" });

  if (category === "sports_card") {
    const d = item?.card_details || {};
    card.append(el("h2", {}, "Card details"),
      el("div", { class: "form-grid" },
        field("Player", input("player", { value: d.player || "" })),
        field("Year", input("year", { value: d.year || "" })),
        field("Brand / set", input("brand", { value: d.brand || "" })),
        field("Card number", input("card_number", { value: d.card_number || "" })),
        field("Parallel / insert", input("parallel", { value: d.parallel || "" })),
        field("Serial (e.g. /99)", input("serial_numbered", { value: d.serial_numbered || "" })),
        field("Grading company", sel("grading_company", d.grading_company || "", META.grading_companies, "—")),
        field("Grade", input("grade", { value: d.grade || "" })),
        field("Cert number", input("cert_number", { value: d.cert_number || "" }))),
      checkRow("Graded", check("graded", d.graded)));
  } else if (category === "lego") {
    const d = item?.lego_details || {};
    card.append(el("h2", {}, "Lego details"),
      el("div", { class: "form-grid" },
        field("Set number", input("set_number", { value: d.set_number || "" })),
        field("Theme", input("theme", { value: d.theme || "" })),
        field("Piece count", input("piece_count", { type: "number", value: d.piece_count ?? "" })),
        field("Minifig count", input("minifig_count", { type: "number", value: d.minifig_count ?? "" })),
        field("Condition", sel("condition", d.condition || "", META.lego_conditions, "—")),
        field("Retirement date", input("retirement_date", { type: "date", value: d.retirement_date || "" }))),
      el("div", { style: "display:flex;gap:24px" },
        checkRow("Has box", check("has_box", d.has_box)),
        checkRow("Has instructions", check("has_instructions", d.has_instructions)),
        checkRow("Retired", check("retired", d.retired))));
  } else if (category === "train") {
    const d = item?.train_details || {};
    card.append(el("h2", {}, "Train details"),
      el("div", { class: "form-grid" },
        field("Scale", input("scale", { value: d.scale || "N" })),
        field("Road name", input("road_name", { value: d.road_name || "" })),
        field("Item type", sel("item_type", d.item_type || "", META.train_item_types, "—")),
        field("Manufacturer", input("manufacturer", { value: d.manufacturer || "" })),
        field("Product number", input("product_number", { value: d.product_number || "" })),
        field("Condition", input("condition", { value: d.condition || "" }))),
      checkRow("DCC equipped", check("dcc_equipped", d.dcc_equipped)));
  } else {
    return el("div"); // "other" has no detail block
  }
  return card;
}

const DETAIL_KEYS = {
  sports_card: ["player", "year", "brand", "card_number", "parallel", "serial_numbered", "grading_company", "grade", "cert_number", "graded"],
  lego: ["set_number", "theme", "piece_count", "minifig_count", "condition", "retirement_date", "has_box", "has_instructions", "retired"],
  train: ["scale", "road_name", "item_type", "manufacturer", "product_number", "condition", "dcc_equipped"],
};
const BOOL_KEYS = new Set(["graded", "has_box", "has_instructions", "retired", "dcc_equipped"]);
const NUM_KEYS = new Set(["piece_count", "minifig_count", "quantity"]);

function readField(f, key) {
  const node = f[key];
  if (!node) return undefined;
  if (node.type === "checkbox") return node.checked;
  const v = node.value.trim();
  return v === "" ? null : v;
}

async function submitForm(id, category, f) {
  const editing = id != null;
  const body = {
    name: f.name.value.trim(),
    status: f.status.value,
    location: readField(f, "location"),
    quantity: parseInt(f.quantity.value) || 1,
    acquired_price: readField(f, "acquired_price"),
    acquired_from: readField(f, "acquired_from"),
    acquired_date: readField(f, "acquired_date"),
    description: readField(f, "description"),
    search_query: readField(f, "search_query"),
    tags: f.tags.value.split(",").map((t) => t.trim()).filter(Boolean),
  };
  if (!editing) body.category = category;
  if (body.status === "sold") {
    body.sold_date = readField(f, "sold_date");
    body.sold_price = readField(f, "sold_price");
  }
  // Detail block
  const detailKey = { sports_card: "card_details", lego: "lego_details", train: "train_details" }[category];
  if (detailKey) {
    const d = {};
    for (const k of DETAIL_KEYS[category]) {
      let v = readField(f, k);
      if (BOOL_KEYS.has(k)) v = !!(f[k] && f[k].checked);
      else if (NUM_KEYS.has(k) && v != null) v = parseInt(v);
      d[k] = v;
    }
    body[detailKey] = d;
  }

  if (!body.name) { toast("Name is required", true); return; }

  try {
    const saved = editing
      ? await apiJSON(`/items/${id}`, "PATCH", body)
      : await apiJSON("/items", "POST", body);
    toast(editing ? "Saved" : "Item added");
    location.hash = `#/item/${saved.id}`;
  } catch (e) {
    toast("Save failed: " + e.message, true);
  }
}

// --------------------------------------------------------------------------
// Photo upload
// --------------------------------------------------------------------------
function makeDropzone(onFiles) {
  const fileInput = el("input", { type: "file", accept: "image/*", multiple: "", style: "display:none",
    onchange: (e) => { if (e.target.files.length) onFiles(e.target.files); } });
  const zone = el("div", { class: "dropzone", onclick: () => fileInput.click() },
    "Drag photos here, or click to upload", fileInput);
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("drag"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("drag"));
  zone.addEventListener("drop", (e) => {
    e.preventDefault(); zone.classList.remove("drag");
    if (e.dataTransfer.files.length) onFiles(e.dataTransfer.files);
  });
  return zone;
}

async function uploadPhotos(itemId, files) {
  const fd = new FormData();
  for (const file of files) fd.append("files", file);
  toast(`Uploading ${files.length} photo(s)…`);
  try {
    await api(`/items/${itemId}/photos`, { method: "POST", body: fd });
    toast("Photos uploaded");
  } catch (e) {
    toast("Upload failed: " + e.message, true);
  }
}

// --------------------------------------------------------------------------
// Lightbox
// --------------------------------------------------------------------------
function openLightbox(src) {
  const lb = document.getElementById("lightbox");
  document.getElementById("lightbox-img").src = src;
  lb.classList.remove("hidden");
}
document.getElementById("lightbox").addEventListener("click", (e) => {
  if (e.target.id !== "lightbox-img") document.getElementById("lightbox").classList.add("hidden");
});

function debounce(fn, ms) {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

// --------------------------------------------------------------------------
// Boot
// --------------------------------------------------------------------------
async function boot() {
  try {
    META = await api("/meta");
  } catch (e) {
    renderError(e);
    return;
  }
  window.addEventListener("hashchange", router);
  router();
}
boot();
