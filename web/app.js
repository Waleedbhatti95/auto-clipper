"use strict";

const $ = (id) => document.getElementById(id);
const ACTIVE = ["loading", "queued", "processing"];
const SWATCHES = [null, "#FFE500", "#2BFF6E", "#00D1FF", "#FF4FD8", "#FF5A36", "#FFFFFF"];
const SAMPLE = ["this", "is", "actually", "insane", "bro"];
const SAMPLE_ROMAN = ["yaar", "ye", "to", "kamaal", "hai"];
const SAMPLE_URDU = ["یار", "یہ", "تو", "کمال", "ہے"];
const SAMPLE_HINDI = ["यार", "ये", "तो", "कमाल", "है"];

const S = {
  cfg: null,
  jobId: null,
  job: null,
  opts: null,
  img: null,
  timer: null,
  clipsKey: "",
};

/* ------------------------------------------------------------------ utils */
async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch (_) { /* empty */ }
  if (!res.ok) throw new Error((data && data.detail) || `Request failed (${res.status})`);
  return data;
}
const clone = (o) => JSON.parse(JSON.stringify(o));
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const even = (v) => Math.max(2, Math.round(v / 2) * 2);
function fmtTime(s) {
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = s % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(ss).padStart(2, "0");
}
function esc(t) {
  return String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function show(el, on) { (typeof el === "string" ? $(el) : el).hidden = !on; }

/* ---------------------------------------------------------------- routing */
async function route() {
  clearTimeout(S.timer);
  const m = location.hash.match(/^#\/p\/([\w-]+)/);
  if (m) {
    show("home", false); show("project", true);
    openProject(m[1]);
  } else {
    S.jobId = null; S.job = null;
    show("project", false); show("home", true);
    loadRecent();
  }
}
window.addEventListener("hashchange", route);

/* ------------------------------------------------------------------- home */
async function loadRecent() {
  try {
    const jobs = await api("/api/jobs");
    show("recentWrap", jobs.length > 0);
    $("recent").innerHTML = jobs.slice(0, 12).map((j) => {
      const st = j.status === "done" ? `<span class="pill ok">${j.clip_count} clips</span>`
        : ACTIVE.includes(j.status) ? `<span class="pill run">Working</span>`
        : (j.status === "error" || j.status === "failed") ? `<span class="pill bad">Error</span>`
        : `<span class="pill">Ready</span>`;
      const dur = j.info ? fmtTime(j.info.duration) : "";
      const thumb = j.preview ? `<img src="${esc(j.preview)}" alt="">` : `<span class="ph"></span>`;
      return `<a class="recent-item" href="#/p/${esc(j.id)}">${thumb}
        <span class="t"><b>${esc(j.title)}</b><span class="muted small">${dur} ${st}</span></span>
        <button class="del" data-del="${esc(j.id)}" title="Delete">×</button></a>`;
    }).join("");
  } catch (_) { show("recentWrap", false); }
}

$("recent").addEventListener("click", async (e) => {
  const id = e.target.dataset && e.target.dataset.del;
  if (!id) return;
  e.preventDefault();
  const btn = e.target;
  if (btn.dataset.confirm !== "1") {        // two-step delete: first click arms it
    btn.dataset.confirm = "1"; btn.textContent = "Delete?"; btn.style.fontSize = "12px";
    setTimeout(() => { btn.dataset.confirm = ""; btn.textContent = "×"; btn.style.fontSize = ""; }, 2500);
    return;
  }
  try { await api(`/api/jobs/${id}`, { method: "DELETE" }); } catch (err) { alertSource(err.message); }
  loadRecent();
});

function alertSource(msg) { $("sourceError").textContent = msg; show("sourceError", !!msg); }

$("sourceForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const url = $("urlInput").value.trim();
  if (!url) { alertSource("Paste a link, or drop a video file below."); return; }
  alertSource("");
  $("loadBtn").disabled = true;
  try {
    const fd = new FormData();
    fd.append("url", url);
    const { id } = await api("/api/jobs", { method: "POST", body: fd });
    $("urlInput").value = "";
    location.hash = `#/p/${id}`;
  } catch (err) { alertSource(err.message); }
  $("loadBtn").disabled = false;
});

$("fileInput").addEventListener("change", (e) => { if (e.target.files[0]) upload(e.target.files[0]); });
const drop = $("drop");
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => { const f = e.dataTransfer.files[0]; if (f) upload(f); });

function upload(file) {
  alertSource("");
  show("uploadBox", true); show("drop", false);
  const fd = new FormData();
  fd.append("file", file, file.name);
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/jobs");
  xhr.upload.onprogress = (e) => {
    if (!e.lengthComputable) return;
    const p = e.loaded / e.total;
    $("uploadBar").style.width = (p * 100).toFixed(1) + "%";
    $("uploadText").textContent = p < 1 ? `Uploading ${file.name}… ${(p * 100).toFixed(0)}%` : "Saving…";
  };
  xhr.onload = () => {
    show("uploadBox", false); show("drop", true); $("fileInput").value = "";
    let data = {};
    try { data = JSON.parse(xhr.responseText); } catch (_) { /* ignore */ }
    if (xhr.status >= 200 && xhr.status < 300) location.hash = `#/p/${data.id}`;
    else alertSource(data.detail || "Upload failed.");
  };
  xhr.onerror = () => { show("uploadBox", false); show("drop", true); alertSource("Upload failed - is the server running?"); };
  xhr.send(fd);
}

/* ---------------------------------------------------------------- project */
async function openProject(id) {
  if (S.jobId !== id) {
    S.jobId = id; S.job = null; S.opts = null; S.img = null; S.clipsKey = "";
    $("projTitle").textContent = "Loading…"; $("projMeta").textContent = "";
    show("editor", false); show("results", false); show("loadingCard", false);
  }
  await refresh();
}

async function refresh() {
  const id = S.jobId;
  if (!id) return;
  let job;
  try { job = await api(`/api/jobs/${id}`); }
  catch (err) {
    if (S.jobId !== id) return;
    $("projTitle").textContent = "Project not found";
    $("projMeta").textContent = err.message;
    return;
  }
  if (S.jobId !== id) return;
  S.job = job;
  renderProject();
  if (ACTIVE.includes(job.status)) S.timer = setTimeout(refresh, 1000);
}

function srcDims() {
  const i = S.job.info;
  return i.crop ? [i.crop.w, i.crop.h] : [i.width, i.height];
}

function renderProject() {
  const job = S.job;
  $("projTitle").textContent = job.title || "Untitled";
  document.title = `${job.title} · Clipper`;
  if (job.info) {
    const [w, h] = srcDims();
    $("projMeta").textContent = `${fmtTime(job.info.duration)} · ${w}×${h}` +
      (job.info.crop ? " · black bars removed" : "") + (job.source_url ? " · " + job.source_url : "");
  }

  // Still loading the source (download / upload processing)
  if (!job.info) {
    show("editor", false); show("results", false); show("loadingCard", true);
    $("loadBar").style.width = (job.progress * 100).toFixed(1) + "%";
    $("loadText").textContent = job.message || "Working…";
    const failed = job.status === "error";
    $("loadError").textContent = failed ? job.error : "";
    show("loadError", failed);
    if (failed) $("loadText").textContent = "Couldn't load this video.";
    return;
  }

  show("loadingCard", false); show("editor", true);
  if (!S.opts) initEditor();

  const busy = ACTIVE.includes(job.status);
  show("genBtn", !busy); show("progress", busy);
  $("genBar").style.width = (job.progress * 100).toFixed(1) + "%";
  $("genText").textContent = job.message || "";
  const failed = job.status === "failed" || job.status === "error";
  $("genError").textContent = failed ? job.error : "";
  show("genError", failed);
  $("genBtn").textContent = (job.clips || []).length ? "Regenerate clips" : "Generate clips";

  renderClips();
}

/* ----------------------------------------------------------------- editor */
function initEditor() {
  const d = S.cfg.defaults;
  const o = clone(S.job.options || d);
  o.captions = Object.assign(clone(d.captions), o.captions || {});
  if (!o.cam_box) o.cam_box = clone(d.cam_box);
  S.opts = o;

  const img = new Image();
  img.onload = () => { S.img = img; drawAll(); };
  img.src = S.job.preview;
  $("frameImg").src = S.job.preview;
  syncControls();
}

function setOpt(fn) { fn(S.opts); syncControls(); }

function segBind(id, getter, setter) {
  $(id).addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b || !S.opts) return;
    setOpt((o) => setter(o, b.dataset.v ?? b.dataset.layout));
  });
  return () => {
    const v = String(getter(S.opts) ?? "");
    $(id).querySelectorAll("button").forEach((b) => b.classList.toggle("on", String(b.dataset.v ?? b.dataset.layout) === v));
  };
}

const syncers = [
  segBind("layouts", (o) => o.layout, (o, v) => { o.layout = v; }),
  segBind("camPos", (o) => o.cam_position, (o, v) => { o.cam_position = v; }),
  segBind("splitRatio", (o) => String(o.split_ratio), (o, v) => { o.split_ratio = parseFloat(v); }),
  segBind("capPos", (o) => o.captions.position, (o, v) => { o.captions.position = v; }),
  segBind("capSize", (o) => o.captions.size, (o, v) => { o.captions.size = v; }),
  segBind("capScript", (o) => o.captions.script || "roman", (o, v) => { o.captions.script = v; }),
  segBind("capWords", (o) => o.captions.words ?? "", (o, v) => { o.captions.words = v ? parseInt(v, 10) : null; }),
  segBind("clipLen", (o) => String(Math.round(o.clip_length)), (o, v) => { o.clip_length = parseFloat(v); }),
];

function styleOf(key) { return S.cfg.styles.find((s) => s.key === key) || S.cfg.styles[0]; }

function syncControls() {
  const o = S.opts;
  if (!o) return;
  syncers.forEach((f) => f());
  show("splitOpts", o.layout === "split");
  $("capOn").checked = o.captions.enabled;
  show("scriptField", ["", "ur", "hi"].includes(o.language || ""));
  show("capOpts", o.captions.enabled);
  const st = styleOf(o.captions.style);
  $("capUpper").checked = o.captions.uppercase ?? st.upper;
  $("numClips").textContent = o.num_clips;
  $("language").value = o.language || "";
  $("model").value = ["base", "small", "medium"].includes(o.model) ? o.model : "small";
  document.querySelectorAll(".style-tile").forEach((t) => t.classList.toggle("on", t.dataset.key === o.captions.style));
  document.querySelectorAll("#swatches button").forEach((b) => b.classList.toggle("on", (b.dataset.c || null) === (o.captions.highlight || null)));
  const auto = $("swatches").querySelector("button");
  if (auto) auto.style.background = st.highlight;
  drawAll();
}

$("capOn").addEventListener("change", (e) => setOpt((o) => { o.captions.enabled = e.target.checked; }));
$("capUpper").addEventListener("change", (e) => setOpt((o) => { o.captions.uppercase = e.target.checked; }));
$("numMinus").addEventListener("click", () => setOpt((o) => { o.num_clips = clamp(o.num_clips - 1, 1, 10); }));
$("numPlus").addEventListener("click", () => setOpt((o) => { o.num_clips = clamp(o.num_clips + 1, 1, 10); }));
$("language").addEventListener("change", (e) => setOpt((o) => { o.language = e.target.value; }));
$("model").addEventListener("change", (e) => setOpt((o) => { o.model = e.target.value; }));
$("styles").addEventListener("click", (e) => {
  const t = e.target.closest(".style-tile");
  if (t) setOpt((o) => { o.captions.style = t.dataset.key; o.captions.uppercase = null; o.captions.words = null; });
});
$("swatches").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b) setOpt((o) => { o.captions.highlight = b.dataset.c || null; });
});

$("genBtn").addEventListener("click", async () => {
  $("genBtn").disabled = true;
  try {
    await api(`/api/jobs/${S.jobId}/generate`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(S.opts),
    });
    clearTimeout(S.timer);
    await refresh();
  } catch (err) {
    $("genError").textContent = err.message; show("genError", true);
  }
  $("genBtn").disabled = false;
});

/* --------------------------------------------------------------- geometry */
function outDims(layout) {
  const [w, h] = srcDims();
  if (layout === "original") return h > 1080 ? [even(w * 1080 / h), 1080] : [even(w), even(h)];
  return [1080, 1920];
}
function splitHeights(r) { const top = even(1920 * clamp(r, 0.25, 0.6)); return [top, 1920 - top]; }
function column(sw, sh, aspect, focus) {
  const cw = Math.min(sw, sh * aspect), ch = cw / aspect;
  return { x: (sw - cw) * clamp(focus, 0, 1), y: (sh - ch) / 2, w: cw, h: ch };
}
function fitBox(b, sw, sh, aspect) {
  const cx = (b.x + b.w / 2) * sw, cy = (b.y + b.h / 2) * sh;
  let w = Math.max(16, b.w * sw), h = Math.max(16, b.h * sh);
  if (w / h > aspect) h = w / aspect; else w = h * aspect;
  if (w > sw) { w = sw; h = sw / aspect; }
  if (h > sh) { h = sh; w = sh * aspect; }
  return { x: clamp(cx - w / 2, 0, sw - w), y: clamp(cy - h / 2, 0, sh - h), w, h };
}
function gameAspect(o) {
  if (o.layout === "crop") return 1080 / 1920;
  if (o.layout === "split") return 1080 / splitHeights(o.split_ratio)[1];
  return null;
}

/* ------------------------------------------------------- frame overlays */
function drawAll() { if (S.opts && S.job && S.job.info) { drawOverlays(); drawOutput(); } }

function drawOverlays() {
  const o = S.opts, [sw, sh] = srcDims();
  const ga = gameAspect(o);
  const gw = $("gameWin"), cb = $("camBox");
  show(gw, !!ga);
  if (ga) {
    const c = column(sw, sh, ga, o.focus_x);
    Object.assign(gw.style, { left: (c.x / sw * 100) + "%", width: (c.w / sw * 100) + "%", top: (c.y / sh * 100) + "%", bottom: "auto", height: (c.h / sh * 100) + "%" });
  }
  show(cb, o.layout === "split");
  const b = o.cam_box;
  Object.assign(cb.style, { left: b.x * 100 + "%", top: b.y * 100 + "%", width: b.w * 100 + "%", height: b.h * 100 + "%" });
  $("frameHint").textContent = o.layout === "split" ? "Drag the orange box over the streamer’s camera"
    : o.layout === "crop" ? "Drag the window to choose what stays in frame" : "";
}

let drag = null;
$("frame").addEventListener("pointerdown", (e) => {
  if (!S.opts) return;
  const rect = $("frame").getBoundingClientRect();
  const handle = e.target.dataset && e.target.dataset.h;
  if (e.target.closest("#camBox")) {
    drag = { kind: handle || "move", rect, x0: e.clientX, y0: e.clientY, box: clone(S.opts.cam_box) };
  } else if (e.target.closest("#gameWin")) {
    drag = { kind: "game", rect, x0: e.clientX, focus: S.opts.focus_x };
  } else if (S.opts.layout === "split") {
    // Click-drag on empty area draws a new streamer box.
    const x = (e.clientX - rect.left) / rect.width, y = (e.clientY - rect.top) / rect.height;
    S.opts.cam_box = { x, y, w: 0.01, h: 0.01 };
    drag = { kind: "se", rect, x0: e.clientX, y0: e.clientY, box: clone(S.opts.cam_box) };
  } else if (gameAspect(S.opts)) {
    const [sw, sh] = srcDims(), c = column(sw, sh, gameAspect(S.opts), 0);
    const free = 1 - c.w / sw;
    if (free > 0) S.opts.focus_x = clamp(((e.clientX - rect.left) / rect.width - c.w / sw / 2) / free, 0, 1);
    drag = { kind: "game", rect, x0: e.clientX, focus: S.opts.focus_x };
    drawAll();
  } else return;
  $("frame").setPointerCapture(e.pointerId);
  e.preventDefault();
});
$("frame").addEventListener("pointermove", (e) => {
  if (!drag) return;
  const dx = (e.clientX - drag.x0) / drag.rect.width, dy = (e.clientY - (drag.y0 || 0)) / drag.rect.height;
  const o = S.opts;
  if (drag.kind === "game") {
    const [sw, sh] = srcDims(), c = column(sw, sh, gameAspect(o), 0);
    const free = 1 - c.w / sw;
    if (free > 0) o.focus_x = clamp(drag.focus + dx / free, 0, 1);
  } else {
    const b0 = drag.box, MIN = 0.04;
    let { x, y, w, h } = b0;
    if (drag.kind === "move") {
      x = clamp(b0.x + dx, 0, 1 - b0.w); y = clamp(b0.y + dy, 0, 1 - b0.h);
    } else {
      let x1 = b0.x + b0.w, y1 = b0.y + b0.h;
      if (drag.kind.includes("w")) x = clamp(b0.x + dx, 0, x1 - MIN);
      if (drag.kind.includes("e")) x1 = clamp(x1 + dx, b0.x + MIN, 1);
      if (drag.kind.includes("n")) y = clamp(b0.y + dy, 0, y1 - MIN);
      if (drag.kind.includes("s")) y1 = clamp(y1 + dy, b0.y + MIN, 1);
      w = x1 - x; h = y1 - y;
    }
    o.cam_box = { x, y, w, h };
  }
  drawAll();
});
["pointerup", "pointercancel"].forEach((t) => $("frame").addEventListener(t, () => {
  if (drag && S.opts.cam_box.w < 0.04) S.opts.cam_box = Object.assign(S.opts.cam_box, { w: 0.25, h: 0.28 });
  drag = null; drawAll();
}));

/* --------------------------------------------------------- output preview */
function drawOutput() {
  const o = S.opts, img = S.img, cv = $("outCanvas");
  const [ow, oh] = outDims(o.layout);
  const landscape = ow > oh;
  $("phone").parentElement.style.width = landscape ? "320px" : "";
  const W = landscape ? 640 : 420, H = Math.round(W * oh / ow);
  cv.width = W; cv.height = H;
  const ctx = cv.getContext("2d");
  ctx.fillStyle = "#000"; ctx.fillRect(0, 0, W, H);
  if (!img) return;
  const [sw, sh] = srcDims();
  const k = img.naturalWidth / sw;
  const blit = (r, dx, dy, dw, dh) => ctx.drawImage(img, r.x * k, r.y * k, r.w * k, r.h * k, dx, dy, dw, dh);

  let anchor = null;
  if (o.layout === "original") {
    ctx.drawImage(img, 0, 0, W, H);
  } else if (o.layout === "crop") {
    blit(column(sw, sh, ow / oh, o.focus_x), 0, 0, W, H);
  } else if (o.layout === "blur") {
    ctx.filter = "blur(12px) brightness(0.85)";
    blit(column(sw, sh, W / H, 0.5), -20, -20, W + 40, H + 40);
    ctx.filter = "none";
    const fh = W * sh / sw;
    ctx.drawImage(img, 0, (H - fh) / 2, W, fh);
  } else if (o.layout === "split") {
    const [top, bot] = splitHeights(o.split_ratio);
    const camH = H * top / 1920, gameH = H - camH;
    const camFirst = o.cam_position !== "bottom";
    const cam = fitBox(o.cam_box, sw, sh, 1080 / top);
    const game = column(sw, sh, 1080 / bot, o.focus_x);
    if (camFirst) { blit(cam, 0, 0, W, camH); blit(game, 0, camH, W, gameH); anchor = camH / H; }
    else { blit(game, 0, 0, W, gameH); blit(cam, 0, gameH, W, camH); anchor = gameH / H; }
  }
  drawCaption(W, H, landscape, anchor);
}

const FONT_CSS = {
  "Arial Black": ["'Arial Black', 'Arial Bold', Arial, sans-serif", 900],
  "Impact": ["Impact, 'Haettenschweiler', 'Arial Narrow Bold', sans-serif", 400],
  "Arial": ["Arial, Helvetica, sans-serif", 700],
  "Segoe UI Semibold": ["'Segoe UI', system-ui, sans-serif", 700],
  "Noto Nastaliq Urdu": ["'Noto Nastaliq Urdu', 'Segoe UI', sans-serif", 700],
};

function captionHTML(st, opts, words, active, scale) {
  const upper = opts.uppercase ?? st.upper;
  const hl = opts.highlight || st.highlight;
  return words.map((w, i) => {
    const t = esc(upper ? w.toUpperCase() : w);
    const on = i === active && st.animation !== "fade";
    const kar = st.animation === "karaoke" && i < active;
    const color = on || kar ? hl : st.color;
    const grow = on && st.animation === "pop" ? "transform:scale(1.12);" : "";
    return `<span class="w" style="color:${color};${grow}">${t}</span>`;
  }).join(" ");
}

function textStyle(st, px, sizeOpt) {
  const [family, weight] = FONT_CSS[st.font] || ["sans-serif", 700];
  const s = px * ({ s: 0.8, m: 1, l: 1.22 }[sizeOpt] || 1);
  const ow = Math.max(0.5, st.outline_w * s / st.size);
  let shadow = st.shadow ? `${st.shadow * s / st.size * 0.6}px ${st.shadow * s / st.size * 0.6}px 0 rgba(0,0,0,.6)` : "none";
  if (st.glow) shadow = `0 0 ${s * 0.12}px ${st.outline}, 0 0 ${s * 0.3}px ${st.outline}`;
  const stroke = st.box ? "" : `-webkit-text-stroke:${ow * 2}px ${st.outline};paint-order:stroke fill;`;
  return `font-family:${family};font-weight:${weight};font-size:${s}px;${stroke}text-shadow:${shadow};`;
}

function drawCaption(_W, _H, landscape, anchor) {
  const o = S.opts, cap = o.captions, el = $("capPreview");
  show(el, cap.enabled);
  if (!cap.enabled) return;
  const st = styleOf(cap.style);
  // Same maths as captions.build_ass: size is defined for a 1920px-tall canvas.
  const cssH = $("outCanvas").getBoundingClientRect().height || 1;
  const fontPx = st.size * (cssH / 1920) * (landscape ? 1.25 : 1);
  // Sample text follows the chosen language / script.
  const lang = o.language || "";
  const southAsian = ["ur", "hi"].includes(lang);
  const native = southAsian && cap.script === "native";
  const sample = native ? (lang === "ur" ? SAMPLE_URDU : SAMPLE_HINDI) : southAsian ? SAMPLE_ROMAN : SAMPLE;
  const urduScript = native && lang === "ur";
  const n = Math.min(st.animation === "word" ? 1 : (cap.words || st.words), sample.length);
  const words = st.animation === "word" ? [sample[3]] : sample.slice(0, n);
  const active = Math.min(1, words.length - 1);
  let pos = cap.position;
  if (pos === "auto") pos = anchor !== null ? "anchor" : "bottom";
  const center = pos === "top" ? 0.12 + 0.04 : pos === "middle" ? 0.5 : pos === "anchor" ? anchor : (landscape ? 0.86 : 0.74);
  el.style.top = (center * 100) + "%";
  const box = st.box ? `background:#000;padding:.08em .3em;box-decoration-break:clone;-webkit-box-decoration-break:clone;border-radius:3px;` : "";
  let style = textStyle(st, fontPx, cap.size);
  if (urduScript) style = textStyle({ ...st, font: "Noto Nastaliq Urdu" }, fontPx * 0.95, cap.size) + "direction:rtl;line-height:1.9;";
  el.innerHTML = `<span style="${style}${box}">${captionHTML(st, cap, words, active)}</span>`;
}

function buildStyleTiles() {
  $("styles").innerHTML = S.cfg.styles.map((st) => {
    const words = st.animation === "word" ? ["wow"] : ["so", "good"];
    const demo = captionHTML(st, {}, words, words.length - 1);
    return `<button type="button" class="style-tile" data-key="${st.key}">
      <span class="demo" style="${textStyle(st, 17 * (st.size / 90), "m")}">${demo}</span>
      <span class="nm">${esc(st.label)}</span></button>`;
  }).join("");
  $("swatches").innerHTML = SWATCHES.map((c) =>
    `<button type="button" data-c="${c || ""}" title="${c ? c : "Style default"}" style="background:${c || "#ccc"}"></button>`).join("");
}

/* ---------------------------------------------------------------- results */
function renderClips() {
  const clips = S.job.clips || [];
  const key = clips.map((c) => c.url).join("|");
  show("results", clips.length > 0);
  if (key === S.clipsKey) return;
  S.clipsKey = key;
  const lang = S.job.language ? ` · language: ${S.job.language}` : "";
  $("resMeta").textContent = `${clips.length} clip${clips.length === 1 ? "" : "s"}${lang}`;
  $("clips").innerHTML = clips.map((c) => {
    const name = c.url.split("/").pop().split("?")[0];
    const land = c.width > c.height ? " land" : "";
    return `<article class="clip${land}">
      <video src="${esc(c.url)}" poster="${esc(c.thumb)}" controls preload="metadata" playsinline></video>
      <div class="body">
        <div class="row"><span class="score">${c.score}<i><b style="width:${c.score}%"></b></i></span>
          <span class="muted small">${fmtTime(c.start)}–${fmtTime(c.end)} · ${Math.round(c.duration)}s</span></div>
        <h4>${esc(c.title)}</h4>
        <div class="tags">${c.reasons.map((r) => `<span class="pill">${esc(r)}</span>`).join("")}</div>
        ${c.text ? `<p class="text">${esc(c.text)}</p>` : ""}
        <a class="btn" href="/download/${esc(S.jobId)}/${esc(name)}">Download</a>
      </div></article>`;
  }).join("");
}

/* ------------------------------------------------------------------- boot */
window.addEventListener("resize", () => drawAll());

(async function boot() {
  try {
    S.cfg = await api("/api/config");
  } catch (err) {
    document.body.innerHTML = `<p style="padding:40px">Can't reach the Clipper server. Start it with <code>python server.py</code>.</p>`;
    return;
  }
  $("language").innerHTML = S.cfg.languages.map((l) => `<option value="${l.code}">${esc(l.name)}</option>`).join("");
  buildStyleTiles();
  $("topNote").textContent = "Runs locally on your PC";
  if (!S.cfg.ffmpeg_ok) {
    const b = document.createElement("div");
    b.className = "banner";
    b.textContent = S.cfg.ffmpeg_help;
    document.querySelector(".top").after(b);
  }
  route();
})();
