"use strict";
/* Moby — interface. Tout le texte venant de Python ou d'Internet passe par textContent (jamais innerHTML). */
(function () {
const LOGO = /*LOGO*/{};
let API = null, BOOT = null, ST = null, PAGE = "home", VIEW = null, LAST_DROP = 0;
const BROKEN = "Installé, mais un fichier a disparu juste après : souvent l'antivirus (Windows Sécurité) qui l'a mis en quarantaine. Autorise-le dans Windows Sécurité → Protection contre les virus → Historique de protection, puis réinstalle.";
const SAVED = {};   // réglages d'écran gardés entre deux visites de page

/* ---------------------------------------------------------------- outils DOM */
function el(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v === true) n.setAttribute(k, "");
    else n.setAttribute(k, String(v));
  }
  for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false)
    n.appendChild(typeof k === "string" || typeof k === "number" ? document.createTextNode(String(k)) : k);
  return n;
}
const NS = "http://www.w3.org/2000/svg";
function svgEl(tag, attrs) { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, v); return n; }
const ICONS = {
  bookmark: "M6 3h12v18l-6-4.5L6 21z",
  pen: "M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4",
  home: "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10",
  tasks: "M10 6h10M10 12h10M10 18h10M4 6l1.2 1.2L7.5 5M4 12l1.2 1.2 2.3-2.2M4 18l1.2 1.2 2.3-2.2",
  download: "M12 3v13M6 11l6 6 6-6M4 21h16",
  convert: "M4 8h14l-3.5-3.5M20 16H6l3.5 3.5",
  video: "M3 6h12v12H3zM15 10l6-3.5v11L15 14",
  audio: "M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM20 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z",
  image: "M3 5h18v14H3zM3 16l5-5 4 4 3-3 6 6M16 9.5a1.5 1.5 0 1 0-.01 0",
  pdf: "M6 2h9l5 5v15H6zM14 2v6h6M9 13h7M9 17h7",
  files: "M3 6h6l2 2h10v11H3z",
  "3d": "M12 2l9 5v10l-9 5-9-5V7zM12 12l9-5M12 12v10M12 12L3 7",
  utils: "M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z",
  library: "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5M3 17l9 5 9-5",
  settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-5-5",
  paste: "M9 3h6v3H9zM7 4.5H5V21h14V4.5h-2",
  pause: "M8 5v14M16 5v14",
  resume: "M7 4l13 8-13 8z",
  stop: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
  cancel: "M6 6l12 12M18 6L6 18",
  retry: "M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7",
  open: "M7 4l13 8-13 8z",
  folder: "M3 6h6l2 2h10v11H3z",
  external: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
  check: "M5 12l5 5 9-10",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
  plus: "M12 5v14M5 12h14",
  clear: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  spark: "M12 3l2 5 5 2-5 2-2 5-2-5-5-2 5-2z",
  play: "M7 4l13 8-13 8z",
  clock: "M12 3a9 9 0 1 0 .01 0M12 7v5l3 2",
  mic: "M12 15a3.5 3.5 0 0 0 3.5-3.5v-5a3.5 3.5 0 0 0-7 0v5A3.5 3.5 0 0 0 12 15zM5 11.5a7 7 0 0 0 14 0M12 18.5V22M8.5 22h7",
  speaker: "M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15.5 9a4 4 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11",
  mute: "M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM16 9.5l5 5M21 9.5l-5 5",
  stopsq: "M6 6h12v12H6z",
  link: "M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1",
  back: "M15 5l-7 7 7 7",
  up: "M6 15l6-6 6 6",
  down: "M6 9l6 6 6-6",
  minus: "M5 12h14",
  moon: "M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z",
  copy: "M9 9h11v11H9zM5 15H4V4h11v1",
  info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5.5M12 7.6v.2",
  chip: "M7 7h10v10H7zM10 2v3M14 2v3M10 19v3M14 19v3M2 10h3M2 14h3M19 10h3M19 14h3",
  wave: "M3 12h2M7 8v8M11 4v16M15 7v10M19 10v4M21 12h0",
  save: "M5 3h11l3 3v15H5zM8 3v6h8V3M8 21v-7h8v7",
  undo: "M9 14L4 9l5-5M4 9h10.5a5.5 5.5 0 0 1 0 11H11",
  lock: "M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4",
  unlock: "M6 11h12v10H6zM8 11V7a4 4 0 0 1 7.6-1.7",
};
function icon(name, size, stroke) {
  const s = svgEl("svg", {viewBox: "0 0 24 24", width: size || 18, height: size || 18, fill: "none",
    stroke: stroke || "currentColor", "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true"});
  s.appendChild(svgEl("path", {d: ICONS[name] || ICONS.plus}));
  return s;
}
function logo(size, fg) {
  // le « m » de Moby en forme de cachalot, dessiné sur la tuile violette de son conteneur
  const s = svgEl("svg", {viewBox: "0 0 100 100", width: size, height: size, "aria-hidden": "true"});
  const g = svgEl("g", {transform: LOGO.transform || "", fill: "none", stroke: fg, "stroke-width": LOGO.width || 14,
    "stroke-linecap": "round", "stroke-linejoin": "round"});
  for (const d of LOGO.paths || []) g.appendChild(svgEl("path", {d}));
  s.appendChild(g);
  return s;
}
function btn(label, opts, onclick) {
  opts = opts || {};
  const b = el("button", {class: "btn " + (opts.cls || ""), type: "button", title: opts.title, onclick, disabled: opts.disabled});
  if (opts.icon) b.appendChild(icon(opts.icon, opts.size || 17));
  if (label) b.appendChild(document.createTextNode(label));
  return b;
}
function seg(options, value, onchange, opts) {
  const box = el("div", {class: "seg", role: "radiogroup"});
  const set = (v) => { for (const b of box.children) b.classList.toggle("on", b.dataset.v === String(v)); };
  for (const [v, label] of options) {
    const b = el("button", {type: "button", text: label, role: "radio"});
    b.dataset.v = String(v);
    b.addEventListener("click", () => { set(v); onchange(v); });
    box.appendChild(b);
  }
  set(value);
  box.setValue = set;
  box.setDisabled = (vals) => { for (const b of box.children) b.disabled = vals.includes(b.dataset.v); };
  if (opts && opts.cls) box.classList.add(opts.cls);
  return box;
}
function select(options, value, onchange) {
  const s = el("select", {class: "select"});
  for (const [v, label] of options) { const o = el("option", {value: v, text: label}); if (String(v) === String(value)) o.selected = true; s.appendChild(o); }
  s.addEventListener("change", () => onchange(s.value));
  return s;
}
function toggle(label, checked, onchange) {
  const input = el("input", {type: "checkbox"});
  input.checked = !!checked;
  input.addEventListener("change", () => onchange(input.checked));
  const t = el("label", {class: "toggle"}, input, el("span", {class: "sw"}), el("span", {text: label}));
  t.input = input;
  return t;
}
function field(label, ...kids) { return el("div", {class: "field"}, el("div", {class: "label", text: label}), ...kids); }
function toast(text, bad) {
  const t = el("div", {class: "toast" + (bad ? " bad" : ""), text});
  document.getElementById("toasts").appendChild(t);
  setTimeout(() => t.remove(), bad ? 9000 : 4200);
}
let BUSY_T = null;
function busy(text) {
  let b = document.getElementById("busy");
  if (!b) { b = el("div", {id: "busy", role: "status"}); document.body.appendChild(b); }
  b.textContent = ""; b.append(el("span", {class: "spin", "aria-hidden": "true"}), el("span", {text}));
  b.classList.add("on");
  clearTimeout(BUSY_T); BUSY_T = setTimeout(busyDone, 20000);
}
function busyDone() { clearTimeout(BUSY_T); const b = document.getElementById("busy"); if (b) b.classList.remove("on"); }
async function call(name, ...args) {
  try { return await API[name](...args); }
  catch (e) { console.error(name, e); toast("Petit souci : " + (e && e.message ? e.message : name), true); return null; }
}
/* Une couleur par famille d'outils : on se repère d'un coup d'œil. [couleur, survol, fond doux, texte, icône sur fond sombre] */
const FAM = {
  download: ["#6a45f5", "#5733e6", "#efeaff", "#4b2bd6", "#a58bff"],
  convert:  ["#2563eb", "#1d4fd8", "#e5eeff", "#1e47c2", "#7aa5ff"],
  video:    ["#e5407f", "#cf2f6d", "#ffe7f0", "#b8215a", "#ff8db8"],
  audio:    ["#f2702a", "#db5f1c", "#fff0e5", "#b04a10", "#ffab7a"],
  image:    ["#0ea5bf", "#0b8ea5", "#dff6fa", "#0a6f82", "#6fdcef"],
  pdf:      ["#e5484d", "#cc3a3f", "#ffe8e9", "#b02a2f", "#ff9a9d"],
  text:     ["#d9468f", "#c0357b", "#ffe6f2", "#a22663", "#ff94c6"],
  files:    ["#1fa971", "#178f5f", "#dff5ea", "#11704a", "#6fe0ad"],
  "3d":     ["#c98a0a", "#b07806", "#fff3d6", "#865a00", "#f5c451"],
  utils:    ["#64748b", "#556274", "#eef1f5", "#3e4a5c", "#b4c0d2"],
  library:  ["#6a45f5", "#5733e6", "#efeaff", "#4b2bd6", "#a58bff"],
};
function famColor(id) { return (FAM[id] || FAM.download)[0]; }
function isDark() { return document.documentElement.dataset.theme === "dark"; }
function setAccent(id) {
  const f = FAM[id] || FAM.download, r = document.documentElement.style, d = isDark();
  r.setProperty("--accent", f[0]); r.setProperty("--accent-h", f[1]);
  r.setProperty("--accent-soft", d ? f[0] + "2e" : f[2]); r.setProperty("--accent-ink", d ? f[4] : f[3]);
}
function famSoft(id) { const f = FAM[id] || FAM.download; return isDark() ? f[0] + "2e" : f[2]; }
function famInk(id) { const f = FAM[id] || FAM.download; return isDark() ? f[4] : f[3]; }
const PAGE_FAM = {download: "download", convert: "convert", upscale: "video"};
function famIcon(id) { return ({download: "download", convert: "convert", video: "spark", audio: "audio", image: "image",
  pdf: "pdf", text: "pen", files: "files", "3d": "3d", utils: "utils", library: "library"})[id] || "plus"; }
const NAV_FAM = {download: "download", "fam:convert": "convert", "fam:video": "video", "fam:audio": "audio", "fam:image": "image",
  "fam:pdf": "pdf", "fam:text": "text", "fam:files": "files", "fam:3d": "3d", "fam:utils": "utils"};

/* ---------------------------------------------------------------- navigation */
const NAV = [
  ["home", "Accueil", "home"], ["tasks", "Tâches", "tasks"],
  ["-", "OUTILS"],
  ["download", "Télécharger", "download"], ["fam:convert", "Convertir", "convert"], ["fam:video", "Vidéo", "video"],
  ["fam:audio", "Audio", "audio"], ["fam:image", "Image", "image"], ["fam:pdf", "Documents et PDF", "pdf"],
  ["fam:text", "Texte", "pen"], ["fam:files", "Fichiers", "files"], ["fam:3d", "3D", "3d"], ["fam:utils", "Utilitaires", "utils"],
  ["-", ""],
  ["library", "Bibliothèque", "library"], ["settings", "Paramètres", "settings"],
];
function renderSide() {
  const side = document.getElementById("side");
  side.textContent = "";
  const mark = el("div", {class: "mark"}); mark.appendChild(logo(42, "#ffffff"));
  side.appendChild(el("div", {class: "brand"}, mark, el("div", null, el("b", {text: BOOT.app}), el("span", {text: "Ta boîte à outils"}))));
  for (const [id, label, ic] of NAV) {
    if (id === "-") { side.appendChild(el("div", {class: "side-label", text: label})); continue; }
    const b = el("button", {class: "nav", type: "button"});
    b.dataset.page = id;
    const dot = el("span", {class: "dot"}); dot.appendChild(icon(ic, 18, NAV_FAM[id] ? FAM[NAV_FAM[id]][4] : null));
    b.append(dot, el("span", {text: label}));
    if (id === "tasks") b.appendChild(el("span", {class: "badge hidden", id: "taskBadge"}));
    b.addEventListener("click", () => go(id));
    side.appendChild(b);
  }
  side.appendChild(el("div", {class: "side-card"}, el("b", {id: "sideStatus", text: "Démarrage…"}),
    el("span", {id: "sideEnv", text: ""}), el("span", {text: "Version " + BOOT.version})));
}
function go(page, sub) {
  let arg = sub;
  if (page === "tool:erase") page = "erase";
  else if (page.startsWith("tool:")) { arg = page.slice(5); page = "tool"; }
  else if (page.startsWith("fam:")) { arg = page.slice(4); page = "fam"; }
  else if (page.startsWith("text:")) { arg = page.slice(5); page = "text"; }
  PAGE = page;
  const PFAM = {erase: "image", editor: "video", record: "video", capture: "utils", picker: "utils", watch: "utils", recipes: "utils", vault: "utils", voice: "audio", voices: "audio", dictation: "audio", studio: "audio", text: "text"};
  const fam = page === "tool" ? (TOOL[arg] || {}).family : page === "fam" ? arg : PFAM[page] || PAGE_FAM[page];
  setAccent(fam || "download");
  const navKey = page === "fam" ? "fam:" + arg : (page === "tool" || PFAM[page]) ? "fam:" + fam : page === "upscale" ? "fam:video" : page === "convert" ? "fam:convert" : page;
  for (const b of document.querySelectorAll(".nav")) b.classList.toggle("on", b.dataset.page === navKey);
  if (VIEW && VIEW.leave) VIEW.leave();
  stopSound();
  const root = document.getElementById("page");
  root.textContent = "";
  VIEW = PAGES[page] ? PAGES[page](root, arg) : PAGES.home(root);
  document.getElementById("main").scrollTop = 0;
  if (ST && VIEW && VIEW.update) VIEW.update(ST);
}

/* ---------------------------------------------------------------- tâches (ligne réutilisable) */
const STATE_PILL = {running: ["run", "En cours"], queued: ["wait", "En attente"], paused: ["pause", "En pause"],
  stopped: ["pause", "Mis de côté"], done: ["ok", "Terminé"], error: ["bad", "Échec"], cancelled: ["wait", "Annulé"]};
const ACT_LABEL = {pause: ["Pause", "pause"], resume: ["Reprendre", "resume"], stop: ["Reprendre plus tard", "stop"],
  cancel: ["Annuler", "cancel"], retry: ["Réessayer", "retry"], open: ["Ouvrir", "open"], folder: ["Dossier", "folder"],
  clear: ["Retirer", "clear"], see: ["Voir le résultat", "eye"], partial: ["Voir ce qui est fait", "eye"]};
function taskRow(t) {
  const row = el("div", {class: "task"});
  const F = FAM[t.family] || FAM.download;
  row.style.cssText = `--accent:${F[0]};--accent-soft:${famSoft(t.family)};--accent-ink:${famInk(t.family)}`;
  const ic = el("div", {class: "ticon", style: "background:" + famColor(t.family)}); ic.appendChild(icon(famIcon(t.family), 20));
  const title = el("div", {class: "title"}), pct = el("div", {class: "pct"});
  const pop = el("div", {class: "pop", role: "tooltip"});
  const resB = el("span", {class: "resinfo hidden", tabindex: "0", "aria-label": "Ressources utilisées"}, icon("chip", 15), pop);
  const bar = el("div", {class: "bar"}, el("i"));
  const meta = el("div", {class: "meta"});
  const acts = el("div", {class: "acts"});
  row.append(ic, el("div", {class: "body"}, el("div", {class: "top"}, title, el("div", {class: "row", style: "gap:8px;flex:none;flex-wrap:nowrap"}, resB, pct)), bar, meta), acts);
  row.update = (t) => {
    row.t = t;
    title.textContent = t.title; title.title = t.title;
    const live = t.state === "running" || t.state === "paused" || t.state === "stopped" || t.state === "queued";
    pct.textContent = live ? Math.round(t.progress) + " %" : "";
    bar.classList.toggle("hidden", !live);
    bar.classList.toggle("paused", t.state !== "running");
    bar.firstChild.style.width = Math.max(0, Math.min(100, t.progress)) + "%";
    resB.classList.toggle("hidden", !t.res);
    if (t.res) {
      pop.textContent = "";
      pop.appendChild(el("div", {class: "pop-t", text: "Ressources en temps réel"}));
      const rows = [["Processeur", t.res.cpu], ["Mémoire (RAM)", t.res.ram], ["Disque", t.res.disk]];
      if (t.res.gpu) rows.push(["Carte graphique", t.res.gpu], ["Mémoire vidéo", t.res.vram], ["Température", t.res.temp]);
      for (const [k, v] of rows) pop.appendChild(el("div", {class: "pop-r"}, el("span", {text: k}), el("b", {text: v})));
      if (t.res.gpu_name) pop.appendChild(el("div", {class: "pop-f", text: t.res.gpu_name}));
      const m = ST && ST.machine;
      if (m && m.cpu) pop.appendChild(el("div", {class: "pop-f", text: `Tout le PC : processeur ${m.cpu} · RAM ${m.ram}`}));
    }
    meta.textContent = "";
    const [cls, lab] = STATE_PILL[t.state] || ["wait", t.state];
    meta.appendChild(el("span", {class: "pill " + cls, text: lab}));
    const bits = [];
    if (t.state === "running" && t.eta) bits.push(["Reste ", t.eta]);
    if (t.speed) bits.push(["", t.speed]);
    for (const [a, b] of bits) meta.appendChild(el("span", null, a, el("b", {text: b})));
    const info = t.state === "error" ? (t.error || t.status) : (t.status || t.sub);
    if (info) meta.appendChild(el("span", {text: info}));
    const key = t.actions.join(",");
    if (acts.dataset.k !== key) {
      acts.dataset.k = key; acts.textContent = "";
      for (const a of t.actions) {
        const [l, ic2] = ACT_LABEL[a] || [a, "plus"];
        const b = btn(a === "stop" || a === "resume" || a === "retry" || a === "open" || a === "see" || a === "partial" ? l : "", {cls: "sm" + (a === "cancel" ? " danger" : ""), icon: ic2, title: l},
          async () => {
            if (a === "see" || (t.tool && PAGE !== "tool" && (a === "open" || a === "folder") && false)) { SAVED["tool_" + t.tool] = Object.assign(SAVED["tool_" + t.tool] || {files: [], opts: {}}, {job: t.job, shown: null}); go("tool:" + t.tool); return; }
            const ask = row.t && row.t.confirm && row.t.confirm[a];
            if (ask && !confirmBox(ask)) return;
            b.disabled = true; await call("task_action", t.id, a); b.disabled = false; poll();
          });
        if (!b.textContent) b.classList.add("iconbtn");
        acts.appendChild(b);
      }
    }
  };
  row.update(t);
  return row;
}
function taskList(filter, emptyText, limit) {
  const box = el("div", {class: "tasks"});
  const rows = new Map();
  const empty = el("div", {class: "empty", text: emptyText || "Rien en cours."});
  box.appendChild(empty);
  box.update = (st) => {
    let items = st.tasks.filter(filter || (() => true));
    if (limit) items = items.slice(0, limit);
    const seen = new Set();
    items.forEach((t, i) => {
      seen.add(t.id);
      let r = rows.get(t.id);
      if (!r) { r = taskRow(t); rows.set(t.id, r); } else r.update(t);
      if (box.children[i] !== r) box.insertBefore(r, box.children[i] || null);
    });
    for (const [id, r] of rows) if (!seen.has(id)) { r.remove(); rows.delete(id); }
    empty.classList.toggle("hidden", items.length > 0);
    if (!items.length && empty.parentNode !== box) box.appendChild(empty);
  };
  return box;
}
function statsBlock() {
  const a = el("b", {text: "0"}), b = el("b", {text: "0"}), c = el("b", {text: "0 Mo/s"});
  const box = el("div", {class: "stats"},
    el("div", {class: "stat"}, el("span", {text: "En cours"}), a),
    el("div", {class: "stat"}, el("span", {text: "En attente ou en pause"}), b),
    el("div", {class: "stat dark"}, el("span", {text: "Vitesse totale"}), c));
  const speedCard = c.parentNode;
  box.update = (st) => {
    const busy = st.stats.running + st.stats.waiting + st.stats.paused > 0;
    box.classList.toggle("hidden", !busy);
    a.textContent = st.stats.running; b.textContent = st.stats.waiting + st.stats.paused; c.textContent = st.stats.speed;
    const dl = st.tasks.some((t) => t.family === "download" && t.state === "running");
    speedCard.classList.toggle("hidden", !dl);
    box.style.gridTemplateColumns = dl ? "" : "repeat(2,minmax(0,1fr))";
  };
  return box;
}

/* ---------------------------------------------------------------- pages */
const PAGES = {};

PAGES.home = (root) => {
  const q = el("input", {placeholder: "Rechercher un outil…", "aria-label": "Rechercher un outil"});
  const sbox = el("label", {class: "search-tools"}, icon("search", 18), q);
  root.appendChild(el("div", {class: "head"},
    el("div", null, el("h1", {text: "Tous les outils"}), el("p", {class: "sub", text: "Glisse un fichier n'importe où sur la fenêtre : Moby te propose quoi en faire."})), sbox));
  const tasks = taskList((t) => !["done", "cancelled", "error"].includes(t.state), "", 4);
  const tasksInfo = el("span", {class: "muted", style: "font-size:13px"});
  const tasksBox = el("section", {class: "col hidden", style: "gap:12px"},
    el("div", {class: "row", style: "align-items:baseline"}, el("h2", {text: "Tâches en cours"}), tasksInfo, el("div", {class: "spacer"}),
      btn("Tout voir", {cls: "sm"}, () => go("tasks"))), el("div", {class: "card tight"}, tasks));
  root.appendChild(tasksBox);
  const cards = [];
  for (const f of BOOT.catalog) {
    const dot = el("div", {class: "dot", style: "background:" + famColor(f.id)}); dot.appendChild(icon(famIcon(f.id), 17));
    const tools = el("div", {class: "tools"});
    for (const t of f.tools) {
      const b = el("button", {class: "tool" + (t.page ? "" : " soon"), type: "button", style: "--fc:" + famSoft(f.id) + ";--fi:" + famInk(f.id)},
        el("b", null, t.name, t.page ? null : el("i", {class: "soon-tag", text: "Bientôt"})), el("span", {text: t.desc}));
      b.dataset.q = (f.name + " " + t.name + " " + t.desc).toLowerCase();
      if (t.page) b.addEventListener("click", () => go(t.page === "search" || t.page === "history" ? "download" : t.page, t.page));
      else b.addEventListener("click", () => toast(t.name + " arrive très bientôt."));
      if (t.page && t.page.startsWith("tool:") && TOOL[t.page.slice(5)]) b.dataset.q += " " + TOOL[t.page.slice(5)].desc.toLowerCase();
      tools.appendChild(b);
    }
    const ready = f.tools.filter((t) => t.page).length;
    const h2 = el("h2", {text: f.name, class: "linkish"}); h2.addEventListener("click", () => go("fam:" + f.id));
    const card = el("section", {class: "card fam", id: "fam-" + f.id}, el("div", {class: "fam-head"}, dot, h2,
      el("span", {class: "muted", style: "font-size:13px", text: `${f.tools.length} outil${f.tools.length > 1 ? "s" : ""}` + (ready && ready < f.tools.length ? ` · ${ready} prêt${ready > 1 ? "s" : ""}` : "")})), tools);
    card.weight = 70 + Math.ceil(f.tools.length / 2) * 64;
    cards.push(card);
  }
  const masonry = el("div", {class: "masonry"});
  root.appendChild(masonry);
  // Colonnes équilibrées (comme sur la maquette) : chaque carte va dans la colonne la moins haute, sans trou.
  function layout() {
    const n = masonry.clientWidth > 1180 ? 3 : 2;
    const visible = cards.filter((c) => !c.classList.contains("hidden"));
    if (masonry.dataset.n === String(n) && masonry.dataset.v === visible.map((c) => c.id).join()) return;
    masonry.dataset.n = n; masonry.dataset.v = visible.map((c) => c.id).join();
    masonry.textContent = "";
    const cols = Array.from({length: n}, () => { const c = el("div", {class: "mcol"}); c.h = 0; masonry.appendChild(c); return c; });
    for (const card of visible) {
      const tgt = cols.reduce((a, b) => (b.h < a.h ? b : a));
      tgt.appendChild(card); tgt.h += card.weight;
    }
  }
  layout();
  const ro = new ResizeObserver(layout); ro.observe(masonry);
  q.addEventListener("input", () => {
    const v = q.value.trim().toLowerCase();
    for (const c of cards) {
      let any = false;
      for (const b of c.querySelectorAll(".tool")) { const ok = !v || b.dataset.q.includes(v); b.classList.toggle("hidden", !ok); any = any || ok; }
      c.classList.toggle("hidden", !any);
    }
    layout();
  });
  return {update: (st) => {
    tasks.update(st);
    const live = st.tasks.filter((t) => !["done", "cancelled", "error"].includes(t.state));
    tasksBox.classList.toggle("hidden", !live.length);
    const run = live.filter((t) => t.state === "running").length, kept = live.filter((t) => ["paused", "stopped"].includes(t.state)).length;
    tasksInfo.textContent = [run ? `${run} en cours` : "", kept ? `${kept} en pause ou mise${kept > 1 ? "s" : ""} de côté` : "",
      st.stats.speed !== "0 Mo/s" && run ? st.stats.speed : ""].filter(Boolean).join(" · ");
  }};
};

PAGES.tasks = (root) => {
  root.appendChild(el("div", {class: "head"}, el("div", null, el("h1", {text: "Tâches"}),
    el("p", {class: "sub", text: "Mets en pause, reprends plus tard (même un autre jour) ou annule. Ce qui tourne à la fermeture est gardé."})),
    btn("Retirer les terminées", {icon: "clear"}, async () => { await call("tasks_clear"); poll(); })));
  const stats = statsBlock();
  const afterInfo = el("span", {class: "muted small"});
  const afterSeg = seg([["none", "Ne rien faire"], ["sleep", "Mettre en veille"], ["shutdown", "Éteindre le PC"]], (ST && ST.after.mode) || "none",
    async (v) => { await call("after_set", v); poll(); });
  root.appendChild(el("div", {class: "card row", style: "gap:14px"}, el("b", {text: "Quand tout est fini"}), afterSeg, afterInfo, el("div", {class: "spacer"}),
    btn("Annuler", {cls: "sm hidden", icon: "cancel"}, async () => { await call("after_set", "none"); afterSeg.setValue("none"); poll(); })));
  const live = taskList((t) => !["done", "error", "cancelled"].includes(t.state), "Rien en cours.");
  const done = taskList((t) => ["done", "error", "cancelled"].includes(t.state), "Rien de terminé pour l'instant.");
  root.append(stats, el("div", {class: "card"}, el("h2", {text: "En cours et en attente", style: "margin-bottom:12px"}), live),
    el("div", {class: "card"}, el("h2", {text: "Terminées", style: "margin-bottom:12px"}), done));
  return {update: (st) => {
    stats.update(st); live.update(st); done.update(st);
    const a = st.after; afterSeg.setValue(a.mode);
    afterInfo.textContent = a.mode === "none" ? "" : a.count >= 0 ? `${a.mode === "shutdown" ? "Arrêt" : "Mise en veille"} dans ${a.count} s…` : a.armed ? "En attente de la fin des tâches." : "S'active dès qu'une tâche tourne.";
    afterSeg.parentNode.lastChild.classList.toggle("hidden", !(a.count >= 0));
  }};
};

/* ---- Télécharger */
PAGES.download = (root, sub) => {
  const tab = sub === "search" || sub === "history" ? sub : (SAVED.dlTab || "links");
  SAVED.dlTab = tab;
  root.appendChild(el("div", {class: "head"}, el("div", null, el("h1", {text: "Télécharger"}),
    el("p", {class: "sub", text: "Colle un ou plusieurs liens : YouTube, Instagram, TikTok, X, Vimeo, SoundCloud…"}))));
  const tabs = el("div", {class: "tabs"});
  const body = el("div", {class: "col", style: "gap:22px"});
  let inner = null;
  for (const [id, label] of [["links", "Liens"], ["search", "Rechercher"], ["history", "Historique"]]) {
    const b = el("button", {type: "button", text: label, class: id === tab ? "on" : ""});
    b.addEventListener("click", () => { SAVED.dlTab = id; for (const x of tabs.children) x.classList.toggle("on", x === b); show(id); });
    tabs.appendChild(b);
  }
  root.append(tabs, body);
  function show(id) { body.textContent = ""; inner = ({links: dlLinks, search: dlSearch, history: dlHistory})[id](body); if (ST && inner.update) inner.update(ST); }
  show(tab);
  return {update: (st) => inner && inner.update && inner.update(st)};
};

function dlOptions(onChange, dark) {
  const s = BOOT.settings;
  const o = {kind: s.last_kind || "video", afmt: s.last_audio_fmt || "MP3", vfmt: s.last_video_fmt || "MP4",
    quality: s.last_quality || "max", compat: s.compat_editing !== false};
  const fmtBox = el("div");
  const qual = select(Object.entries(BOOT.qualities), o.quality, (v) => { o.quality = v; });
  const compat = toggle("Compatible montage (H.264 + AAC)", o.compat, (v) => { o.compat = v; });
  const qualField = field("Qualité", qual);
  function drawFmt() {
    fmtBox.textContent = "";
    const list = o.kind === "audio" ? BOOT.audio_formats : BOOT.video_formats;
    const cur = o.kind === "audio" ? o.afmt : o.vfmt;
    fmtBox.appendChild(seg(list.map((f) => [f, f]), list.includes(cur) ? cur : list[0], (v) => { if (o.kind === "audio") o.afmt = v; else o.vfmt = v; refresh(); }));
    refresh();
  }
  function refresh() {
    qualField.classList.toggle("hidden", o.kind === "audio");
    compat.classList.toggle("hidden", o.kind === "audio");
    compat.input.disabled = o.vfmt === "WebM";
    if (onChange) onChange(o);
  }
  const kind = seg(Object.entries(BOOT.kinds), o.kind, (v) => { o.kind = v; drawFmt(); });
  drawFmt();
  const row = el("div", {class: "row", style: "gap:22px;align-items:flex-end"}, field("Type", kind), field("Format", fmtBox), qualField,
    el("div", {style: "padding-bottom:10px"}, compat));
  o.row = row;
  o.fmt = () => (o.kind === "audio" ? o.afmt : o.vfmt);
  return o;
}

function dlLinks(body) {
  const input = el("input", {class: "input grow", placeholder: "https://…  (tu peux en coller plusieurs, un par ligne ou séparés par des espaces)", "aria-label": "Liens"});
  const info = el("div", {class: "info"});
  const o = dlOptions();
  const add = async () => {
    const n = await call("download_add", input.value, o.kind, o.fmt(), o.quality, o.compat);
    if (n) { input.value = ""; info.textContent = n > 1 ? `${n} téléchargements ajoutés.` : "Téléchargement ajouté."; poll(); }
    else info.textContent = "Aucun lien valide (il doit commencer par http).";
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });
  const paste = btn("Coller", {cls: "light", icon: "paste"}, async () => { const t = await call("clipboard_paste"); if (t) { input.value = t.trim(); input.focus(); } });
  const analyze = btn("Analyser", {cls: "light", icon: "eye"}, async () => {
    const u = input.value.trim().split(/\s+/)[0];
    info.textContent = "Analyse…";
    const r = await call("download_analyze", u);
    if (!r) return;
    info.textContent = r.ok ? [r.title, r.uploader, r.duration, r.max ? "jusqu'en " + r.max : "", r.site].filter(Boolean).join("  ·  ") : r.text;
  });
  const go1 = btn("Télécharger", {cls: "dark", icon: "download"}, add);
  body.appendChild(el("div", {class: "hero"}, el("div", {class: "row"}, input, paste, analyze, go1), o.row, info));
  const head = el("div", {class: "row", style: "margin-bottom:12px"}, el("h2", {text: "Téléchargements"}), el("div", {class: "spacer"}),
    btn("Ouvrir le dossier", {cls: "sm", icon: "folder"}, () => call("open_download_dir")),
    btn("Retirer les terminés", {cls: "sm", icon: "clear"}, async () => { await call("download_clear"); poll(); }));
  const stats = statsBlock();
  const list = taskList((t) => t.family === "download", "Les téléchargements apparaîtront ici, avec le temps restant.");
  body.append(stats, el("div", {class: "card"}, head, list));
  setTimeout(() => input.focus(), 50);
  return {update: (st) => { stats.update(st); list.update(st); }};
}

function dlSearch(body) {
  const S = SAVED.search || (SAVED.search = {mode: "videos", items: [], title: "", ctx: null, sel: new Set(), q: "", stack: []});
  const input = el("input", {class: "input grow", placeholder: "Une recherche, ou le lien d'une chaîne / playlist", value: S.q});
  const mode = seg([["videos", "Vidéos"], ["channels", "Chaînes"]], S.mode, (v) => { S.mode = v; });
  const title = el("h2"), backB = btn("", {cls: "sm iconbtn", icon: "back", title: "Retour"}, () => { const p = S.stack.pop(); if (p) { Object.assign(S, p); draw(); } });
  const tabsBox = el("div", {class: "row"});
  const grid = el("div", {class: "results"});
  const more = btn("Charger la suite", {cls: "sm"}, async () => {
    more.disabled = true;
    const r = await call("open_list", S.ctx.url, S.ctx.kind === "channel" ? "playlist" : S.ctx.kind, S.ctx.tab, S.ctx.next);
    more.disabled = false;
    if (r) { S.items = S.items.concat(r.items); S.ctx.next = r.ctx.next; S.ctx.more = r.ctx.more; draw(); }
  });
  const o = dlOptions();
  const count = el("b");
  const dock = el("div", {class: "dockbar"}, count, el("div", {class: "spacer"}),
    btn("Tout sélectionner", {cls: "sm"}, () => { for (const it of S.items) if (it.kind === "video") S.sel.add(it.url); draw(); }),
    btn("Aucun", {cls: "sm"}, () => { S.sel.clear(); draw(); }),
    btn("Télécharger la sélection", {cls: "primary", icon: "download"}, async () => {
      const ents = S.items.filter((it) => S.sel.has(it.url));
      const n = await call("search_download", ents, o.kind, o.fmt(), o.quality);
      if (n) { toast(`${n} téléchargement${n > 1 ? "s" : ""} ajouté${n > 1 ? "s" : ""}.`); S.sel.clear(); draw(); poll(); }
    }));
  const status = el("p", {class: "muted"});
  async function run(fn, ...args) {
    status.textContent = "Recherche…"; grid.textContent = "";
    const r = await call(fn, ...args);
    status.textContent = "";
    if (!r) return;
    S.items = r.items; S.title = r.title; S.ctx = r.ctx; S.sel = new Set();
    if (S.ctx) S.ctx.tab = args[2] || "videos";
    if (!r.items.length) status.textContent = "Aucun résultat.";
    draw();
  }
  const searchNow = () => { S.q = input.value.trim(); if (!S.q) return; S.stack = []; run("search", S.q, S.mode); };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") searchNow(); });
  body.appendChild(el("div", {class: "hero"}, el("div", {class: "row"}, input, mode, btn("Rechercher", {cls: "dark", icon: "search"}, searchNow)), o.row));
  body.append(el("div", {class: "row"}, backB, title, el("div", {class: "spacer"}), tabsBox), status, grid, more, dock);
  function openEntry(it) {
    S.stack.push({items: S.items, title: S.title, ctx: S.ctx, sel: S.sel});
    run("open_list", it.url, it.kind, "videos", 1);
  }
  function draw() {
    title.textContent = S.title || "";
    backB.classList.toggle("hidden", !S.stack.length);
    tabsBox.textContent = "";
    if (S.ctx && S.ctx.kind === "channel") {
      tabsBox.appendChild(seg([["videos", "Vidéos"], ["shorts", "Shorts"], ["streams", "Directs"], ["playlists", "Playlists"]], S.ctx.tab || "videos", (v) => {
        const keep = S.stack.slice(); const url = S.ctx.web; run("open_list", url.replace(/\/(videos|shorts|streams|playlists)\/?$/, ""), "channel", v, 1).then(() => { S.stack = keep; draw(); });
      }));
      tabsBox.appendChild(btn("Sur le web", {cls: "sm", icon: "external"}, () => call("open_web", S.ctx.web)));
    }
    grid.textContent = "";
    const want = [];
    for (const it of S.items) {
      const img = el("img", {alt: ""});
      const th = el("div", {class: "thumb"});
      if (THUMBS[it.thumb]) img.src = THUMBS[it.thumb]; else if (it.thumb) want.push(it.thumb);
      img.dataset.u = it.thumb || "";
      th.appendChild(img);
      const card = el("div", {class: "res" + (S.sel.has(it.url) ? " sel" : "") + (it.kind === "channel" ? " round" : ""), tabindex: "0"}, th,
        el("div", {class: "info"}, el("b", {text: it.title}), el("span", {text: [it.channel, it.meta].filter(Boolean).join(" · ")})));
      if (it.kind === "video") { const c = el("div", {class: "check"}); c.appendChild(icon("check", 14)); card.appendChild(c); }
      else card.appendChild(el("div", {class: "kindtag", text: it.kind === "channel" ? "Chaîne" : "Playlist"}));
      card.addEventListener("click", () => {
        if (it.kind !== "video") return openEntry(it);
        if (S.sel.has(it.url)) S.sel.delete(it.url); else S.sel.add(it.url);
        card.classList.toggle("sel", S.sel.has(it.url)); count.textContent = selText();
      });
      grid.appendChild(card);
    }
    more.classList.toggle("hidden", !(S.ctx && S.ctx.more));
    count.textContent = selText();
    dock.classList.toggle("hidden", !S.items.some((i) => i.kind === "video"));
    if (want.length) loadThumbs(want, grid);
  }
  const selText = () => `${S.sel.size} sélectionnée${S.sel.size > 1 ? "s" : ""}`;
  draw();
  return {};
}
const THUMBS = {};
async function loadThumbs(urls, scope) {
  for (let i = 0; i < urls.length; i += 12) {
    const got = await call("thumbs", urls.slice(i, i + 12));
    if (!got) return;
    Object.assign(THUMBS, got);
    for (const img of scope.querySelectorAll("img[data-u]")) if (!img.src && THUMBS[img.dataset.u]) img.src = THUMBS[img.dataset.u];
  }
}

function dlHistory(body) {
  const H = {q: "", flt: "all", sel: new Set(), items: []};
  const q = el("input", {class: "input grow", placeholder: "Chercher dans l'historique"});
  const flt = seg([["all", "Tout"], ["video", "Vidéos"], ["audio", "Audio"], ["film", "Films"], ["errors", "Échecs"]], "all", (v) => { H.flt = v; load(); });
  const list = el("div", {class: "list"});
  const total = el("span", {class: "muted small"});
  const act = (a) => async () => { if (!H.sel.size) return toast("Sélectionne d'abord une ligne."); await call("history_action", [...H.sel], a); if (a === "remove") load(); if (a === "redownload") { toast("Ajouté aux téléchargements."); poll(); } if (a === "copy") toast("Liens copiés."); };
  body.append(el("div", {class: "card col"}, el("div", {class: "row"}, q, flt),
    el("div", {class: "row"}, btn("Ouvrir", {cls: "sm", icon: "open"}, act("open")), btn("Dossier", {cls: "sm", icon: "folder"}, act("folder")),
      btn("Retélécharger", {cls: "sm", icon: "retry"}, act("redownload")), btn("Copier les liens", {cls: "sm", icon: "copy"}, act("copy")),
      btn("Retirer", {cls: "sm", icon: "trash"}, act("remove")), el("div", {class: "spacer"}), total,
      btn("Tout effacer", {cls: "sm danger"}, async () => { if (confirmBox("Effacer tout l'historique ? Les fichiers restent sur le disque.")) { await call("history_clear"); load(); } })),
    list));
  let t = null;
  q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { H.q = q.value; load(); }, 200); });
  async function load() {
    const r = await call("history_list", H.q, H.flt);
    if (!r) return;
    H.items = r.items; H.sel.clear();
    total.textContent = `${r.items.length} sur ${r.total}`;
    list.textContent = "";
    if (!r.items.length) list.appendChild(el("div", {class: "empty", text: "Rien ici pour l'instant."}));
    for (const e of r.items) {
      const fam = e.kind === "Audio" ? "audio" : "download";
      const b = el("div", {class: "badge", style: "background:" + (e.status === "Échec" ? "#c22a49" : famColor(fam))}); b.appendChild(icon(e.status === "Échec" ? "cancel" : famIcon(fam), 17));
      const row = el("div", {class: "li", tabindex: "0"}, b,
        el("div", {class: "grow"}, el("b", {text: e.title || e.url}), el("span", {text: [e.date, e.kind, e.fmt, e.size, e.status === "Échec" ? e.error : (e.exists ? "" : "fichier introuvable")].filter(Boolean).join("  ·  ")})));
      row.addEventListener("click", (ev) => {
        if (!ev.ctrlKey && !ev.metaKey) { H.sel.clear(); for (const x of list.children) x.classList.remove("sel"); }
        if (H.sel.has(e.id)) H.sel.delete(e.id); else H.sel.add(e.id);
        row.classList.toggle("sel", H.sel.has(e.id));
      });
      row.addEventListener("dblclick", () => { if (e.exists) call("history_action", [e.id], "open"); });
      list.appendChild(row);
    }
  }
  load();
  let rev = -1;
  return {update: (st) => { if (rev !== -1 && st.history_rev !== rev) load(); rev = st.history_rev; }};
}
function confirmBox(text) { return window.confirm(text); }

/* ---- Convertir */
PAGES.convert = (root) => {
  const s = BOOT.settings;
  const o = {fmt: s.conv_fmt || "mp4", quality: s.conv_quality || "Maximale", size: s.conv_size || "Taille d'origine", pdf_one: s.conv_pdf_one !== false};
  root.appendChild(el("div", {class: "head"}, el("div", null, el("h1", {text: "Convertir"}),
    el("p", {class: "sub", text: "Vidéo, audio, image, PDF : glisse tes fichiers sur la fenêtre, choisis le format, c'est parti."}))));
  const big = el("div", {class: "big"}); big.appendChild(icon("plus", 28));
  const drop = el("div", {class: "drop", tabindex: "0"}, big, el("div", null, el("h2", {text: "Glisse tes fichiers ici"}),
    el("p", {class: "muted", style: "margin:4px 0 0", text: "ou clique pour les choisir. Tu peux mélanger vidéos, sons et images."})));
  drop.addEventListener("click", async () => { const n = await call("convert_pick"); if (n) poll(); });
  const dirPick = btn("Ajouter un dossier entier", {cls: "sm ghost", icon: "folder", title: "Tous les fichiers du dossier et de ses sous-dossiers"},
    async () => { const n = await call("convert_pick_dir"); if (n) { toast(`${n} fichier${n > 1 ? "s" : ""} ajouté${n > 1 ? "s" : ""}.`); poll(); } else if (n === 0) toast("Aucun fichier à convertir dans ce dossier.", true); });
  const list = el("div", {class: "list"});
  const sum = el("span", {class: "muted small"});
  const clear = btn("Vider", {cls: "sm", icon: "trash"}, async () => { await call("convert_clear"); poll(); });
  const tiles = el("div", {class: "col", style: "gap:16px"});
  const tileMap = {};
  for (const [g, keys] of BOOT.conv_groups) {
    const color = {Vidéo: "#6a45f5", Audio: "#ff5c7a", Image: "#3fc1d6"}[g] || "#6a45f5";
    const box = el("div", {class: "ftiles"});
    for (const k of keys) {
      const f = BOOT.conv_formats[k];
      const t = el("button", {class: "ftile", type: "button"}, el("b", {text: f.ext.replace(".", "").toUpperCase()}), el("span", {text: f.label.replace(/^[A-Za-z0-9]+\s*·\s*/, "").replace(/^(MP3|OPUS|JPG|BMP|WebP)$/i, "")}));
      t.addEventListener("click", () => { o.fmt = k; mark(); remember(); });
      tileMap[k] = t; box.appendChild(t);
    }
    tiles.appendChild(el("div", {class: "col", style: "gap:8px"}, el("div", {class: "gtitle"}, el("i", {style: "background:" + color}), g), box));
  }
  const remember = () => { call("convert_remember", o); Object.assign(BOOT.settings, {conv_fmt: o.fmt, conv_quality: o.quality, conv_size: o.size, conv_pdf_one: o.pdf_one}); };
  const mark = () => { for (const [k, t] of Object.entries(tileMap)) t.classList.toggle("on", k === o.fmt); pdfT.classList.toggle("hidden", o.fmt !== "pdf"); };
  const pdfT = toggle("Un seul PDF avec toutes les images", o.pdf_one, (v) => { o.pdf_one = v; remember(); });
  const qual = seg(BOOT.conv_quality.map((q) => [q, q]), o.quality, (v) => { o.quality = v; remember(); });
  const size = select(BOOT.conv_sizes.map((x) => [x, x]), o.size, (v) => { o.size = v; remember(); });
  const dirTxt = el("span", {class: "muted small", text: s.conv_dir || "À côté de chaque fichier d'origine"});
  const dirRow = el("div", {class: "row"}, dirTxt, el("div", {class: "spacer"}),
    btn("Choisir", {cls: "sm", icon: "folder"}, async () => { const d = await call("convert_choose_dir"); BOOT.settings.conv_dir = d; dirTxt.textContent = d || "À côté de chaque fichier d'origine"; }),
    btn("", {cls: "sm iconbtn", icon: "cancel", title: "À côté des originaux"}, async () => { await call("convert_reset_dir"); BOOT.settings.conv_dir = ""; dirTxt.textContent = "À côté de chaque fichier d'origine"; }));
  const startB = btn("Convertir", {cls: "primary", icon: "convert"}, async () => {
    const r = await call("convert_start", {fmt: o.fmt, quality: o.quality, size: o.size, pdf_one: o.pdf_one});
    if (r && !r.ok) toast(r.text, true); poll();
  });
  const openB = btn("Voir les fichiers", {cls: "", icon: "folder"}, () => call("convert_open"));
  const prog = el("div", {class: "tasks"});
  const left = el("div", {class: "col", style: "gap:18px"}, el("div", {class: "col", style: "gap:8px"}, drop, el("div", {class: "row"}, dirPick, el("span", {class: "muted small", text: "sous-dossiers compris"}))),
    el("div", {class: "card"}, el("div", {class: "row", style: "margin-bottom:8px"}, el("h2", {text: "Fichiers"}), sum, el("div", {class: "spacer"}), clear), list));
  const convPresets = presetBar("convert", () => Object.assign({}, o), (p, n) => {
    Object.assign(BOOT.settings, {conv_fmt: p.fmt || o.fmt, conv_quality: p.quality || o.quality, conv_size: p.size || o.size,
      conv_pdf_one: p.pdf_one !== undefined ? p.pdf_one : o.pdf_one});
    SAVED.convPreset = n; go("convert"); toast(`Préréglage « ${n} » appliqué.`);
  });
  if (SAVED.convPreset) { convPresets.select(SAVED.convPreset); SAVED.convPreset = ""; }
  const right = el("div", {class: "card col", style: "gap:18px;align-self:start"},
    el("div", {class: "row", style: "gap:10px;flex-wrap:wrap"}, el("h2", {text: "Convertir en"}), el("div", {class: "spacer"}), convPresets), tiles, pdfT,
    field("Qualité", qual), field("Taille", size), field("Enregistrer dans", dirRow), prog, el("div", {class: "row"}, startB, openB));
  root.appendChild(el("div", {class: "grid2", style: "grid-template-columns:minmax(0,1.1fr) minmax(0,1fr)"}, left, right));
  mark();
  const rows = [];
  let lastKey = "";
  return {update: (st) => {
    const c = st.convert;
    const key = c.items.map((i) => i.name + i.state + i.status + Math.round(i.progress) + (i.info || "")).join("|") + c.running;
    sum.textContent = c.items.length ? `${c.items.length} fichier${c.items.length > 1 ? "s" : ""}` : "";
    clear.disabled = c.running;
    startB.disabled = c.running || !c.items.length;
    openB.classList.toggle("hidden", !c.items.some((i) => i.out));
    for (const [k, t] of Object.entries(tileMap)) {
      const fam = BOOT.conv_formats[k].family;
      const ok = !c.items.length || c.items.some((i) => i.family === fam || (i.family === "video" && fam === "audio") ||
        (i.family === "video" && k === "gif") || (i.family === "image" && k === "pdf") || (i.family === "pdf" && fam === "image"));
      t.disabled = !ok; t.style.opacity = ok ? "" : ".38";
    }
    const task = st.tasks.find((t) => t.id === "conv");
    prog.textContent = ""; if (task && task.state !== "done") prog.appendChild(taskRow(task));
    if (key === lastKey) return;
    lastKey = key; list.textContent = "";
    if (!c.items.length) list.appendChild(el("div", {class: "empty", text: "Aucun fichier pour l'instant."}));
    c.items.forEach((it, i) => {
      const fam = it.family === "pdf" ? "pdf" : it.family;
      const b = el("div", {class: "badge", style: "background:" + famColor(fam === "video" ? "video" : fam)}); b.appendChild(icon(fam === "video" ? "video" : famIcon(fam), 17));
      const pill = it.state === "done" ? el("span", {class: "pill ok", text: "Terminé"}) : it.state === "error" ? el("span", {class: "pill bad", text: "Échec"}) :
        it.state === "running" ? el("span", {class: "pill run", text: Math.round(it.progress) + " %"}) : it.state === "skipped" ? el("span", {class: "pill wait", text: "Ignoré"}) : null;
      const rm = c.running ? null : btn("", {cls: "sm iconbtn ghost", icon: "cancel", title: "Retirer"}, async () => { await call("convert_remove", [i]); poll(); });
      const show = it.out ? btn("", {cls: "sm iconbtn ghost", icon: "folder", title: "Afficher"}, () => call("convert_open", i)) : null;
      list.appendChild(el("div", {class: "li"}, b, el("div", {class: "grow"}, el("b", {text: it.name}), el("span", {text: [it.info || it.size, it.status].filter(Boolean).join("  ·  ")})), pill, show, rm));
    });
    void rows;
  }, drop: async (paths) => { const n = await call("convert_add_paths", paths); if (n) toast(`${n} fichier${n > 1 ? "s" : ""} ajouté${n > 1 ? "s" : ""}.`); else toast("Ces fichiers ne peuvent pas être convertis.", true); poll(); }};
};

/* ---- Upscaling */
/* ---- préréglages : enregistrer les réglages d'un outil sous un nom, les rappeler en un clic */
function presetBar(scope, getOpts, apply) {
  const box = el("div", {class: "row preset", style: "gap:6px;flex-wrap:wrap;justify-content:flex-end"});
  let list = [];
  const sel = el("select", {class: "select sm", title: "Préréglages", "aria-label": "Préréglages"});
  const del = btn("", {cls: "sm iconbtn ghost", icon: "trash", title: "Supprimer ce préréglage"}, async () => {
    const name = sel.value;
    if (!name || !confirmBox(`Supprimer le préréglage « ${name} » ?`)) return;
    list = await call("preset_delete", scope, name) || []; draw("");
  });
  const name = el("input", {class: "input sm", placeholder: "Nom du préréglage", maxlength: "60", style: "width:190px"});
  const ok = btn("OK", {cls: "sm primary"}, async () => {
    const n = name.value.trim();
    if (!n) return name.focus();
    const r = await call("preset_save", scope, n, getOpts());
    if (!r) return toast("Impossible d'enregistrer ce préréglage.", true);
    list = r; draw(n); toast(`Préréglage « ${n} » enregistré.`);
  });
  const no = btn("", {cls: "sm iconbtn ghost", icon: "cancel", title: "Annuler"}, () => draw(sel.value));
  const save = btn("Enregistrer", {cls: "sm", icon: "bookmark", title: "Enregistrer les réglages actuels comme préréglage"}, () => {
    box.textContent = ""; name.value = sel.value || ""; box.append(name, ok, no); name.focus(); name.select();
  });
  name.addEventListener("keydown", (e) => { if (e.key === "Enter") ok.click(); if (e.key === "Escape") no.click(); });
  sel.addEventListener("change", () => {
    del.classList.toggle("hidden", !sel.value);
    const p = list.find((x) => x.name === sel.value);
    if (p) apply(p.opts, p.name);
  });
  function draw(current) {
    box.textContent = ""; sel.textContent = "";
    sel.appendChild(el("option", {value: "", text: list.length ? "Préréglages…" : "Aucun préréglage"}));
    for (const p of list) { const o = el("option", {value: p.name, text: p.name}); if (p.name === current) o.selected = true; sel.appendChild(o); }
    sel.disabled = !list.length;
    del.classList.toggle("hidden", !current);
    box.append(sel, del, save);
  }
  draw("");
  call("preset_list", scope).then((r) => { list = r || []; draw(box.dataset.cur || ""); });
  box.select = (n) => { box.dataset.cur = n; draw(n); };
  return box;
}

// infos courtes des fichiers ajoutés (taille, définition, durée…), demandées une fois au moteur
const FINFO = {};
let finfoWait = null;
function needInfo(paths, redraw) {
  const miss = paths.filter((p) => !(p in FINFO));
  if (!miss.length || finfoWait) return;
  finfoWait = call("file_info", miss).then((r) => {
    for (const p of miss) FINFO[p] = (r && r[p]) || "";
    finfoWait = null; redraw();
  }, () => { finfoWait = null; });
}

function resLabel(w, h) {
  const s = Math.min(w, h);
  const name = [[4320, "8K"], [3000, "6K"], [2700, "5K"], [2160, "4K"], [1440, "1440p"], [1080, "1080p"], [720, "720p"]].find(([l]) => s >= l);
  return `${w} × ${h} (${name ? name[1] : s + "p"})`;
}

PAGES.upscale = (root) => {
  root.appendChild(el("div", {class: "head"}, el("div", null, el("h1", {text: "Upscaling IA"}),
    el("p", {class: "sub", text: "Agrandis une vidéo avec l'IA. Regarde d'abord l'aperçu sur 3 images, règle la finition, puis lance."}))));
  const U = SAVED.up || (SAVED.up = {path: "", name: ""});
  const vidList = el("div", {class: "list", style: "max-height:330px;overflow-y:auto"});
  const chosen = el("div", {class: "muted small"});
  const pick = btn("Choisir une vidéo…", {cls: "sm", icon: "folder"}, async () => { const r = await call("upscale_pick"); if (r) { U.path = r.path; U.name = r.name; drawVids(); } });
  let vids = [];
  function drawVids() {
    vidList.textContent = "";
    chosen.textContent = U.path ? "Vidéo : " + U.name + (U.info ? " · " + U.info : "") : "Choisis une vidéo dans la liste ou sur ton ordinateur.";
    if (U.path) chosen.appendChild(btn("Retirer", {cls: "sm ghost", icon: "cancel"}, () => { U.path = ""; U.name = ""; U.info = ""; drawVids(); }));
    const all = vids.slice();
    if (U.path && !all.some((v) => v.path === U.path)) all.unshift({path: U.path, name: U.name, size: ""});
    if (!all.length) vidList.appendChild(el("div", {class: "empty", text: "Aucune vidéo téléchargée pour l'instant."}));
    for (const v of all) {
      const b = el("div", {class: "badge", style: "background:" + famColor("video")}); b.appendChild(icon("video", 17));
      const row = el("div", {class: "li" + (v.path === U.path ? " sel" : ""), tabindex: "0"}, b, el("div", {class: "grow"}, el("b", {text: v.name}), el("span", {text: v.size})));
      row.addEventListener("click", () => { U.path = v.path; U.name = v.name; drawVids(); });
      vidList.appendChild(row);
    }
    setTimeout(drawRes);
  }
  call("upscale_videos").then((r) => { vids = r || []; drawVids(); });

  // définition de départ → définition finale, pour savoir ce que donne × 2, × 3 ou × 4
  const resTxt = el("p", {class: "small", style: "margin:0"});
  let probe = null, probed = "";
  async function drawRes() {
    if (U.path !== probed) {
      probed = U.path; probe = null; U.info = ""; resTxt.textContent = U.path ? "Lecture de la définition…" : "";
      if (U.path) {
        const p = U.path, r = await call("upscale_probe", p); if (p !== U.path) return; probe = r;
        U.info = r && r.info ? r.info : ""; chosen.textContent = "Vidéo : " + U.name + (U.info ? " · " + U.info : "");
      }
    }
    resTxt.textContent = "";
    if (!probe || !S.factor) return;
    const f = S.factor, W = Math.floor(probe.w * f / 2) * 2, H = Math.floor(probe.h * f / 2) * 2;
    resTxt.append(el("span", {class: "muted", text: "Départ "}), el("b", {text: resLabel(probe.w, probe.h)}),
      el("span", {class: "muted", text: "  →  Final "}), el("b", {text: resLabel(W, H)}));
  }
  drawVids();

  const S = {};
  const info = el("p", {class: "muted small", style: "margin:0"});
  const extra = el("p", {class: "small", style: "margin:0;color:#9a5b00"});
  const needB = btn("Installer", {cls: "sm primary hidden", icon: "download"}, async () => { if (needB.dataset.w) { await call("library_install", needB.dataset.w); go("library"); } });
  const modelBox = el("div"), modelBBox = el("div");
  const extraRow = el("div", {class: "row hidden"}, extra, needB);
  const modelsFor = (mode) => BOOT.models.filter((m) => m.kind === mode);
  const label = (m) => `${m.label}${m.reco ? " (conseillé)" : ""} · ${BOOT.speed_labels[m.speed]}`;
  function drawModels() {
    const list = modelsFor(S.mode);
    const cur = S.mode === "anime" ? S.model_anime : S.model_real;
    const key = list.some((m) => m.key === cur) ? cur : list[0].key;
    S.model = key;
    modelBox.textContent = ""; modelBBox.textContent = "";
    modelBox.appendChild(select(list.map((m) => [m.key, label(m)]), key, (v) => { S.model = v; if (S.mode === "anime") S.model_anime = v; else S.model_real = v; modelInfo(); }));
    const curB = S.mode === "anime" ? S.model_b_anime : S.model_b_real;
    S.model_b = list.some((m) => m.key === curB) ? curB : "";
    modelBBox.appendChild(select([["", "Aucun"]].concat(list.filter((m) => m.engine === "esrgan").map((m) => [m.key, m.label])), S.model_b, (v) => { S.model_b = v; }));
    modelInfo();
  }
  async function modelInfo() {
    const r = await call("upscale_model_info", S.mode, S.model);
    if (!r) return;
    info.textContent = r.desc; extra.textContent = r.extra;
    extraRow.classList.toggle("hidden", !r.extra && !r.need);
    needB.classList.toggle("hidden", !r.need); needB.dataset.w = r.need || "";
    S.fx_default = r.fx_default;
  }
  const modeSeg = el("div"), factorSeg = el("div"), qualSel = el("div"), cleanSel = el("div");
  call("upscale_settings").then((r) => {
    if (!r) return;
    Object.assign(S, r);
    modeSeg.appendChild(seg(Object.entries(BOOT.up_modes).map(([k, v]) => [k, v.split(" (")[0]]), S.mode, (v) => { S.mode = v; drawModels(); }));
    factorSeg.appendChild(seg([[2, "× 2"], [3, "× 3"], [4, "× 4"]], S.factor, (v) => { S.factor = Number(v); drawRes(); }));
    qualSel.appendChild(select(Object.entries(BOOT.out_quality), S.quality, (v) => { S.quality = v; }));
    cleanSel.appendChild(select(BOOT.cleanup.map((c) => [c, c]), S.clean, (v) => { S.clean = v; }));
    drawModels();
    drawRes();
  });
  const opts = () => ({mode: S.mode, model: S.model, model_b: S.model_b, factor: S.factor, clean: S.clean, quality: S.quality, fx: S.fx});
  const upPresets = presetBar("up", opts, async (o, n) => { await call("upscale_use_preset", o); SAVED.upPreset = n; go("upscale"); toast(`Préréglage « ${n} » appliqué.`); });
  if (SAVED.upPreset) { upPresets.select(SAVED.upPreset); SAVED.upPreset = ""; }
  const prevB = btn("Aperçu sur 3 images", {cls: "", icon: "eye"}, async () => {
    if (!U.path) return toast("Choisis d'abord une vidéo.", true);
    const ok = await call("upscale_preview", U.path, opts()); if (!ok) toast("Un traitement est déjà en cours.", true); poll();
  });
  const startB = btn("Lancer l'upscaling", {cls: "primary", icon: "spark"}, async () => {
    if (!U.path) return toast("Choisis d'abord une vidéo.", true);
    const ok = await call("upscale_start", U.path, opts()); if (!ok) toast("Un traitement est déjà en cours.", true); poll();
  });
  const fxTxt = el("p", {class: "muted small", style: "margin:0"});
  const prog = el("div", {class: "tasks"});
  root.appendChild(el("div", {class: "grid2", style: "grid-template-columns:minmax(0,1fr) minmax(0,1.15fr)"},
    el("div", {class: "card col", style: "align-self:start"}, el("div", {class: "row"}, el("h2", {text: "Vidéo"}), el("div", {class: "spacer"}), pick), chosen, vidList),
    el("div", {class: "card col", style: "gap:16px"}, el("div", {class: "row", style: "gap:10px;flex-wrap:wrap"}, el("h2", {text: "Réglages"}), el("div", {class: "spacer"}), upPresets),
      field("Type d'image", modeSeg), field("Modèle", modelBox), info, extraRow,
      el("div", {class: "row", style: "gap:18px;align-items:flex-start"}, field("Agrandir", factorSeg), el("div", {class: "grow"}, field("Nettoyage avant IA", cleanSel))), resTxt,
      field("Modèle B (mélange, facultatif)", modelBBox), field("Fichier de sortie", qualSel), fxTxt,
      prog, el("div", {class: "row"}, prevB, startB))));
  return {update: (st) => {
    const busy = st.upscale.running;
    prevB.disabled = startB.disabled = busy;
    prog.textContent = "";
    for (const t of st.tasks.filter((t) => t.id === "up" || t.id.startsWith("upk:"))) prog.appendChild(taskRow(t));
    if (st.upscale.preview_ready) openPreview(U, S);
    if (S.fx && !fxTxt.dataset.k) { fxTxt.dataset.k = "1"; call("fx_text", S.fx, !!S.model_b).then((t) => { fxTxt.textContent = t ? "Finition : " + t : ""; }); }
  }, drop: (paths) => {
    const v = paths.find((p) => /\.(mp4|mkv|mov|webm|avi|m4v|ts|flv|wmv)$/i.test(p));
    if (v) { U.path = v; U.name = v.split(/[\\/]/).pop(); drawVids(); } else toast("Dépose une vidéo.", true);
  }};
};

/* ---- Aperçu : avant / après, finition en direct */
async function openPreview(U, S) {
  const meta = await call("preview_meta");
  if (!meta) return;
  const ov = document.getElementById("overlay");
  ov.textContent = ""; ov.hidden = false;
  const P = {k: 0, zoom: 0, cx: 0.5, cy: 0.5, fx: Object.assign({}, meta.opts.fx)};
  const imgA = el("img", {alt: "Avant"}), imgB = el("img", {alt: "Après"});
  const vA = el("div", {class: "pv-view"}, imgA, el("span", {class: "cap", text: `Avant · ${meta.w}×${meta.h}`}));
  const vB = el("div", {class: "pv-view"}, imgB, el("span", {class: "cap", text: `Après · ${meta.W}×${meta.H} · ${meta.model}`}));
  const note = el("p", {class: "muted small", style: "margin:0"});
  const warn = [];
  if (meta.ai_failed) warn.push("L'IA n'a pas pu tourner : l'aperçu montre un agrandissement simple.");
  if (meta.b_failed) warn.push("Le modèle B n'a pas pu tourner.");
  note.textContent = warn.join(" ") || `Environ ${meta.per_frame} s par image, ${meta.frames} images au total. Glisse pour te déplacer, molette pour zoomer.`;
  const frames = seg(meta.time_labels.map((t, i) => [i, t]), 0, (v) => { P.k = Number(v); render(); });
  const zoom = seg([[0, "Entier"], [1, "100 %"], [2, "200 %"]], 0, (v) => { P.zoom = Number(v); render(); });
  const side = el("div", {class: "pv-side"});
  const close = () => { ov.hidden = true; ov.textContent = ""; };
  side.appendChild(el("div", {class: "row"}, el("h2", {text: "Finition"}), el("div", {class: "spacer"}), btn("", {cls: "sm iconbtn", icon: "cancel", title: "Fermer"}, close)));
  side.appendChild(el("p", {class: "muted small", style: "margin:0", text: "Les réglages s'appliquent en direct. Ils seront utilisés pour la vidéo entière."}));
  const sliders = {};
  for (const [g, keys] of BOOT.fx_groups) {
    side.appendChild(el("div", {class: "label", text: g}));
    for (const k of keys) {
      const spec = BOOT.fx_specs.find((x) => x.key === k);
      const out = el("output", {text: String(P.fx[k])});
      const r = el("input", {type: "range", min: spec.min, max: spec.max, value: P.fx[k], title: spec.help});
      r.addEventListener("input", () => { P.fx[k] = Number(r.value); out.textContent = r.value; schedule(); });
      const box = el("div", {class: "slider" + (k === "mixb" && !meta.has_b ? " off" : "")}, el("label", {text: spec.label, title: spec.help}), out, r);
      if (k === "mixb" && !meta.has_b) r.disabled = true;
      sliders[k] = [r, out];
      side.appendChild(box);
    }
  }
  const reset = btn("Valeurs conseillées", {cls: "sm", icon: "retry"}, () => {
    const d = S.fx_default || {};
    for (const [k, [r, out]] of Object.entries(sliders)) if (k in d) { P.fx[k] = d[k]; r.value = d[k]; out.textContent = d[k]; }
    render();
  });
  const launch = btn("Lancer sur toute la vidéo", {cls: "primary", icon: "spark"}, async () => {
    S.fx = Object.assign({}, P.fx);
    const o = Object.assign({}, meta.opts, {fx: S.fx});
    const ok = await call("upscale_start", meta.path, o);
    if (ok) { close(); toast("Upscaling lancé. Tu peux le suivre dans Tâches."); poll(); }
  });
  const keep = btn("Garder ces réglages", {cls: ""}, () => { S.fx = Object.assign({}, P.fx); close(); toast("Réglages gardés."); });
  side.append(el("div", {class: "spacer"}), el("div", {class: "col"}, reset, keep, launch));
  const main = el("div", {class: "pv-main"}, el("div", {class: "row"}, el("h2", {text: "Aperçu"}), frames, zoom, el("div", {class: "spacer"})), note, el("div", {class: "pv-views"}, vA, vB));
  ov.appendChild(el("div", {class: "pv"}, main, side));
  ov.onkeydown = (e) => { if (e.key === "Escape") close(); };
  let busy = false, again = false, timer = null;
  function schedule() { clearTimeout(timer); timer = setTimeout(render, 120); }
  async function render() {
    if (busy) { again = true; return; }
    busy = true;
    const box = vB.getBoundingClientRect();
    const r = await call("preview_view", P.k, P.zoom, P.cx, P.cy, Math.round(box.width * devicePixelRatio), Math.round(box.height * devicePixelRatio), P.fx);
    busy = false;
    if (r && r.before) { imgA.src = r.before; imgB.src = r.after; for (const im of [imgA, imgB]) im.style.width = P.zoom ? (im.naturalWidth / devicePixelRatio) + "px" : ""; }
    else if (r && r.error) note.textContent = "Aperçu impossible : " + r.error;
    if (again) { again = false; render(); }
  }
  for (const v of [vA, vB]) {
    let drag = null;
    v.addEventListener("mousedown", (e) => { if (!P.zoom) return; drag = [e.clientX, e.clientY, P.cx, P.cy]; v.style.cursor = "grabbing"; });
    window.addEventListener("mouseup", () => { drag = null; v.style.cursor = ""; });
    v.addEventListener("mousemove", (e) => {
      if (!drag) return;
      const s = P.zoom === 2 ? 2 : 1, b = v.getBoundingClientRect();
      P.cx = Math.min(1, Math.max(0, drag[2] - (e.clientX - drag[0]) / (b.width * 4 * s / 2)));
      P.cy = Math.min(1, Math.max(0, drag[3] - (e.clientY - drag[1]) / (b.height * 4 * s / 2)));
      schedule();
    });
    v.addEventListener("wheel", (e) => {
      e.preventDefault();
      const b = v.getBoundingClientRect();
      if (P.zoom === 0) { P.cx = (e.clientX - b.left) / b.width; P.cy = (e.clientY - b.top) / b.height; }
      P.zoom = Math.max(0, Math.min(2, P.zoom + (e.deltaY < 0 ? 1 : -1)));
      zoom.setValue(P.zoom); render();
    }, {passive: false});
  }
  setTimeout(render, 60);
}

/* ---- Bibliothèque */
PAGES.library = (root) => {
  root.appendChild(el("div", {class: "head"}, el("div", null, el("h1", {text: "Bibliothèque"}),
    el("p", {class: "sub", text: "Les moteurs et modèles d'IA. Installe seulement ce dont tu as besoin : l'appli reste légère."}))));
  const engines = el("div", {class: "grid2"});
  const models = el("div", {class: "list"});
  const sel = new Set();
  const dl = btn("Télécharger la sélection", {cls: "primary sm", icon: "download"}, async () => { if (await call("library_download", [...sel])) { sel.clear(); poll(); } else toast("Rien à télécharger (déjà installé ou installation en cours)."); });
  const del = btn("Supprimer la sélection", {cls: "sm danger", icon: "trash"}, async () => { if (!confirmBox("Supprimer ces modèles du disque ?")) return; if (await call("library_delete", [...sel])) { sel.clear(); load(); } });
  const prog = el("div", {class: "tasks"});
  const aiBox = el("div", {class: "col", style: "gap:18px"});
  root.append(engines, prog, aiBox, el("div", {class: "card"}, el("div", {class: "row", style: "margin-bottom:10px"}, el("h2", {text: "Modèles Real-ESRGAN (upscaling vidéo)"}), el("div", {class: "spacer"}), del, dl), models));
  let aiKey = "";
  async function loadAI() {
    const list = await call("ia_state");
    if (!list) return;
    aiBox.textContent = "";
    const groups = {};
    for (const a of list) (groups[a.group] = groups[a.group] || []).push(a);
    const card = el("div", {class: "card col", style: "gap:6px"}, el("div", {class: "row"}, el("h2", {text: "Modèles des outils d'IA"}),
      el("span", {class: "muted small", text: "Chaque outil propose aussi d'installer ce qui lui manque."})));
    for (const [g, items] of Object.entries(groups)) {
      card.appendChild(el("div", {class: "label", style: "margin-top:10px", text: g}));
      for (const a of items) {
        const ia = ST && ST.ia || {queue: []};
        const busy = ia.current === a.key, waiting = (ia.queue || []).includes(a.key);
        const act = a.installed ? btn("Supprimer", {cls: "sm danger", icon: "trash"}, async () => { if (confirmBox(`Supprimer « ${a.label} » ? Tu pourras le réinstaller.`)) { await call("ia_remove", a.key); loadAI(); } })
          : busy ? el("span", {class: "pill run", text: `${Math.round(ia.progress)} % · ${ia.speed || ""}`})
          : waiting ? el("span", {class: "pill wait", text: "En attente"})
          : btn("Installer", {cls: "sm primary", icon: "download"}, async () => { await call("ia_install", [a.key]); poll(); setTimeout(loadAI, 300); });
        card.appendChild(el("div", {class: "li"}, el("div", {class: "grow"}, el("b", {text: a.label}), el("span", {text: a.broken ? BROKEN : [a.desc, a.installed ? a.disk : a.size].filter(Boolean).join("  ·  ")})),
          el("span", {class: "pill " + (a.installed ? "ok" : "wait"), text: a.installed ? "Installé" : a.size}), act));
      }
    }
    aiBox.appendChild(card);
  }
  loadAI();
  function engineCard(id, name, desc, installed, sizeNote) {
    const status = el("span", {class: "pill " + (installed ? "ok" : "wait"), text: installed ? "Installé" : "Pas installé"});
    const sz = el("span", {class: "muted small"});
    if (installed) call("library_engine_size", id).then((t) => { sz.textContent = t || ""; });
    const act = installed ? btn("Supprimer", {cls: "sm danger", icon: "trash"}, async () => { if (confirmBox(`Supprimer ${name} ? Tu pourras le réinstaller plus tard.`)) { await call("library_remove_engine", id); setTimeout(load, 600); } })
      : btn("Installer", {cls: "sm primary", icon: "download"}, async () => { if (await call("library_install", id)) poll(); });
    const ic = el("div", {class: "ticon", style: "background:#6a45f5"}); ic.appendChild(icon(id === "seedvr2" ? "spark" : "video", 20));
    return el("div", {class: "card col"}, el("div", {class: "row"}, ic, el("div", {class: "grow"}, el("h2", {text: name}), el("span", {class: "muted small", text: sizeNote})), status),
      el("p", {class: "muted", style: "margin:0", text: desc}), el("div", {class: "row"}, sz, el("div", {class: "spacer"}), act));
  }
  async function load() {
    const r = await call("library_state");
    if (!r) return;
    engines.textContent = "";
    engines.append(engineCard("esrgan", "Real-ESRGAN", "Le moteur rapide des modèles d'upscaling (Nomos, UltraSharp…). Fonctionne sur toutes les cartes graphiques.", r.esrgan, "≈ 45 Mo"),
      engineCard("seedvr2", "SeedVR2", "Le modèle le plus fin, très lent. Tourne dans l'appli, sans ComfyUI à côté. Carte NVIDIA récente conseillée.", r.seedvr2, "≈ 7 Go"));
    models.textContent = "";
    for (const m of r.models) {
      const cb = el("input", {type: "checkbox", "aria-label": m.label});
      cb.checked = sel.has(m.key);
      cb.addEventListener("change", () => { if (cb.checked) sel.add(m.key); else sel.delete(m.key); });
      models.appendChild(el("label", {class: "li"}, cb, el("div", {class: "grow"}, el("b", {text: m.label + (m.reco ? " · conseillé" : "")}),
        el("span", {text: [m.kind === "anime" ? "Animation" : "Réaliste", m.speed, m.size, m.desc].join("  ·  ")})),
        el("span", {class: "pill " + (m.installed ? "ok" : "wait"), text: m.installed ? "Installé" : "À télécharger"})));
    }
  }
  load();
  let wasRunning = false;
  return {update: (st) => {
    prog.textContent = "";
    const t = st.tasks.find((x) => x.id === "inst");
    if (t) prog.appendChild(el("div", {class: "card"}, taskRow(t)));
    const ti = st.tasks.find((x) => x.id === "ia");
    if (ti) prog.appendChild(el("div", {class: "card"}, taskRow(ti)));
    const k = st.ia.current + st.ia.queue.join() + Math.round(st.ia.progress / 4);
    if (k !== aiKey) { aiKey = k; loadAI(); }
    if (wasRunning && !st.installer.running) { load(); if (st.installer.error) toast(st.installer.error, true); }
    wasRunning = !!st.installer.running;
    dl.disabled = del.disabled = !!st.installer.running;
  }};
};

/* ---- où ranger les gros modèles d'IA */
function placeCard() {
  const dir = el("span", {class: "grow", style: "font-weight:600;word-break:break-all"}), size = el("span", {class: "muted"}), msg = el("p", {class: "small", style: "margin:0;font-weight:600"}), bar = el("div", {class: "bar hidden"}, el("i"));
  const act = async (a) => { const r = await call("models_place", a); if (r && r.text) toast(r.text, true); if (r) draw(r); };
  const ch = btn("Changer de disque…", {cls: "sm", icon: "folder"}, () => act("choose")), re = btn("Revenir au dossier d'origine", {cls: "sm"}, () => act("reset")), ca = btn("Annuler", {cls: "sm danger", icon: "cancel"}, () => act("cancel"));
  const box = el("div", {class: "card col", style: "gap:14px"}, el("div", {class: "row"}, el("h2", {text: "Dossier des modèles d'IA"}), el("div", {class: "spacer"}), size),
    el("p", {class: "muted", style: "margin:0", text: "Les modèles pèsent plusieurs gigaoctets. Si ton disque principal est plein, range-les sur un autre : Moby copie tout, vérifie chaque fichier, puis libère l'ancien emplacement."}),
    el("div", {class: "row"}, dir, ch, re, ca), bar, msg);
  function draw(m) {
    dir.textContent = m.dir; if (m.size) size.textContent = m.size;
    ch.classList.toggle("hidden", m.running || m.done); re.classList.toggle("hidden", m.running || m.done || m.default); ca.classList.toggle("hidden", !m.running);
    bar.classList.toggle("hidden", !m.running); bar.firstChild.style.width = m.progress + "%";
    msg.textContent = m.error || (m.lost ? `Le disque choisi n'est pas branché (${m.lost}). Branche-le puis relance Moby.` : m.status); msg.style.color = m.error || m.lost ? "var(--bad)" : "var(--accent-ink)";
  }
  box.update = draw;
  call("models_place").then((m) => m && draw(m));
  return box;
}

/* ---- Paramètres */
PAGES.settings = (root) => {
  root.appendChild(el("div", {class: "head"}, el("div", null, el("h1", {text: "Paramètres"}), el("p", {class: "sub", text: "Dossiers, navigateur, mises à jour."}))));
  const s = Object.assign({}, BOOT.settings);
  const save = async (patch) => { const r = await call("settings_set", patch); if (r) { BOOT.settings = r; Object.assign(s, r); } };
  const dir = el("span", {class: "grow", text: s.download_dir, style: "font-weight:600;word-break:break-all"});
  const env = el("div", {class: "col small"});
  const log = el("div", {class: "list", style: "max-height:260px;overflow-y:auto"});
  const last = el("span", {class: "muted small"});
  const appUpd = el("span", {style: "font-weight:600"});
  root.append(
    el("div", {class: "card col", style: "gap:16px"}, el("h2", {text: "Téléchargements"}),
      field("Dossier", el("div", {class: "row"}, dir, btn("Changer", {cls: "sm", icon: "folder"}, async () => { const d = await call("settings_choose_dir"); if (d) { dir.textContent = d; BOOT.settings.download_dir = d; } }),
        btn("Ouvrir", {cls: "sm", icon: "external"}, () => call("open_download_dir")))),
      el("div", {class: "row", style: "gap:22px;align-items:flex-end"},
        field("Cookies du navigateur (vidéos privées ou réservées)", select(BOOT.browsers.map((b) => [b.toLowerCase(), b]), s.browser, (v) => save({browser: v}))),
        field("Téléchargements en même temps", seg([[1, "1"], [2, "2"], [3, "3"], [4, "4"], [5, "5"]], s.max_parallel, (v) => save({max_parallel: Number(v)})))),
      toggle("Ouvrir le dossier à la fin d'un téléchargement", s.open_folder, (v) => save({open_folder: v})),
      toggle("Accepter les playlists entières quand je colle un lien", s.allow_playlist, (v) => save({allow_playlist: v}))),
    placeCard(),
    el("div", {class: "card col", style: "gap:16px"}, el("h2", {text: "Apparence"}),
      field("Thème", seg([["auto", "Comme Windows / macOS"], ["light", "Clair"], ["dark", "Sombre"]], BOOT.theme || "auto",
        async (v) => { BOOT.theme = await call("set_theme", v) || v; applyTheme(); go("settings"); }))),
    el("div", {class: "card col", style: "gap:16px"}, el("div", {class: "row"}, el("h2", {text: "Mises à jour (yt-dlp et FFmpeg)"}), el("div", {class: "spacer"}), last),
      toggle("Mettre à jour automatiquement", s.auto_update, (v) => save({auto_update: v})),
      el("div", {class: "row", style: "gap:22px"},
        field("Vérifier", select(BOOT.intervals.map(([l, h]) => [h, l]), s.update_interval_h, (v) => save({update_interval_h: Number(v)}))),
        field("Installer", select(BOOT.delays.map(([l, h]) => [h, l]), s.update_delay_h, (v) => save({update_delay_h: Number(v)})))),
      el("div", {class: "row"}, btn("Vérifier maintenant", {cls: "primary sm", icon: "retry"}, () => { call("updates_check"); toast("Vérification lancée."); }),
        btn("Revenir à la version précédente", {cls: "sm"}, async () => { const r = await call("updates_rollback"); if (r) toast(r.text, !r.ok); }),
        btn("Dossier des composants", {cls: "sm", icon: "folder"}, () => call("open_dependencies"))),
      env, el("div", {class: "label", text: "Journal"}), log),
    el("div", {class: "card row"}, el("div", {class: "grow col", style: "gap:4px"}, el("h2", {text: BOOT.app + " " + BOOT.version}),
      appUpd,
      el("span", {class: "muted small", text: "Moby vérifie s'il existe une nouvelle version à chaque démarrage, puis toutes les 3 heures. Tout se passe sur ton ordinateur : l'interface n'a aucun accès à Internet, seul le moteur télécharge ce que tu lui demandes."})),
      btn("Rechercher une nouvelle version", {cls: "sm", icon: "retry"}, () => { SAVED.hideUpdate = false; call("app_update_check"); })));
  async function loadLog() {
    const r = await call("updates_log");
    log.textContent = "";
    if (!r || !r.length) log.appendChild(el("div", {class: "empty", text: "Aucune mise à jour pour l'instant."}));
    for (const e of r || []) log.appendChild(el("div", {class: "li"}, el("div", {class: "grow"}, el("b", {text: `${e.comp} — ${e.action}`}), el("span", {text: [e.date, e.detail].filter(Boolean).join("  ·  ")}))));
  }
  loadLog();
  let rev = -1;
  const place = root.children[2];
  return {update: (st) => {
    if (place.update && st.models) place.update(st.models);
    env.textContent = "";
    const e = st.env;
    for (const [k, v] of [["yt-dlp", e.ytdlp || "absent"], ["FFmpeg", e.ffmpeg || "absent"], ["Node.js", e.node ? "présent" : "absent (facultatif)"],
      ["Real-ESRGAN", e.esrgan ? "installé" : "pas installé"], ["SeedVR2", e.seedvr2 ? "installé" : "pas installé"]])
      env.appendChild(el("span", null, el("b", {text: k + " : "}), v));
    const u = st.app_update;
    appUpd.textContent = ({checking: "Recherche d'une nouvelle version…", uptodate: "Tu as la dernière version.",
      available: `Version ${u.latest} disponible.`, downloading: `Téléchargement de la version ${u.latest}…`,
      ready: `Version ${u.latest} prête : redémarre pour l'installer.`, error: u.error,
      store: `Version ${u.current} — les mises à jour arrivent par le Microsoft Store.`})[u.state] || "";
    last.textContent = BOOT.settings.last_update_check ? "Dernière vérification : " + BOOT.settings.last_update_check : "";
    if (rev !== -1 && rev !== st.update_rev) loadLog();
    rev = st.update_rev;
  }};
};


/* ---------------------------------------------------------------- pages d'outils (construites depuis leur description) */
const TOOL = {};
function famName(id) { const f = BOOT.catalog.find((x) => x.id === id); return f ? f.name : ""; }

PAGES.fam = (root, fid) => {
  const f = BOOT.catalog.find((x) => x.id === fid);
  if (!f) return PAGES.home(root);
  const dot = el("div", {class: "ticon", style: "background:" + famColor(f.id)}); dot.appendChild(icon(famIcon(f.id), 22));
  root.appendChild(el("div", {class: "head"}, el("div", {class: "row", style: "gap:14px"}, dot,
    el("div", null, el("h1", {text: f.name}), el("p", {class: "sub", text: `${f.tools.length} outils · tout se passe sur ton ordinateur`})))));
  const grid = el("div", {class: "famgrid"});
  for (const t of f.tools) {
    const spec = t.page && t.page.startsWith("tool:") ? TOOL[t.page.slice(5)] : null;
    const b = el("button", {class: "bigtool" + (t.page ? "" : " soon"), type: "button", style: `--fc:${famSoft(f.id)};--fi:${famInk(f.id)}`},
      el("b", null, t.name, t.page ? null : el("i", {class: "soon-tag", text: "Bientôt"})),
      el("span", {text: spec ? spec.desc : t.desc}));
    b.addEventListener("click", () => t.page ? go(t.page === "search" || t.page === "history" ? "download" : t.page, t.page) : toast(t.name + " arrive très bientôt."));
    grid.appendChild(b);
  }
  root.appendChild(grid);
  return {};
};

function fieldVisible(f, o) {
  if (!f.show) return true;
  return Object.entries(f.show).every(([k, v]) => v === "*" ? !!o[k] : Array.isArray(v) ? v.includes(String(o[k])) : String(o[k]) === String(v));
}

PAGES.tool = (root, tid) => {
  const t = TOOL[tid];
  if (!t) return PAGES.home(root);
  // derniers réglages utilisés (gardés par le moteur d'un lancement de Moby à l'autre)
  const S = SAVED["tool_" + tid] || (SAVED["tool_" + tid] = {files: [], opts: Object.assign({}, (BOOT.tool_last || {})[tid] || {}), job: null, sel: 0});
  for (const f of t.fields) if (!(f.key in S.opts)) S.opts[f.key] = f.default;
  let rememberT = null;
  const remember = () => { clearTimeout(rememberT); rememberT = setTimeout(() => { call("tool_remember", tid, S.opts); if (BOOT.tool_last) BOOT.tool_last[tid] = Object.assign({}, S.opts); }, 800); };
  const dot = el("div", {class: "ticon", style: "background:" + famColor(t.family)}); dot.appendChild(icon(famIcon(t.family), 22));
  const back = btn(t.recipe ? "Recettes" : famName(t.family), {cls: "sm ghost", icon: "back"}, () => go(t.recipe ? "recipes" : "fam:" + t.family));
  root.appendChild(el("div", {class: "head"}, el("div", {class: "row", style: "gap:14px"}, dot,
    el("div", null, el("h1", {text: t.name}), el("p", {class: "sub", text: t.desc}))), back));

  // ---- fichiers
  const list = el("div", {class: "list"});
  const info = el("div", {class: "col", style: "gap:8px"});
  const countTxt = el("span", {class: "muted small"});
  const isFolder = t.kind === "folder", optional = t.kind === "optional";
  const bigI = el("div", {class: "big"}); bigI.appendChild(icon(isFolder ? "folder" : "plus", 28));
  const drop = el("div", {class: "drop", tabindex: "0"}, bigI, el("div", null,
    el("h2", {text: isFolder ? "Choisis un dossier" : (t.multi ? "Glisse tes fichiers ici" : "Glisse ton fichier ici")}),
    el("p", {class: "muted", style: "margin:4px 0 0", text: isFolder ? "ou dépose-le sur la fenêtre." : `ou clique pour choisir · ${t.accept_label}` + (t.multi ? " · un dossier marche aussi" : "")})));
  drop.addEventListener("click", async () => {
    if (drop.dataset.open) return;
    drop.dataset.open = "1"; drop.classList.add("wait");
    try { const p = await call("tool_pick", tid); if (p && p.length) addFiles(p); }
    finally { delete drop.dataset.open; drop.classList.remove("wait"); }
  });
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); drop.click(); } });
  const clearB = btn("Vider", {cls: "sm", icon: "trash"}, () => { S.files = []; drawFiles(); });
  const filesCard = el("div", {class: "card"}, el("div", {class: "row", style: "margin-bottom:8px"},
    el("h2", {text: isFolder ? "Dossier" : "Fichiers"}), countTxt, el("div", {class: "spacer"}), clearB), list);
  const recC = tid === "voice_convert" ? recorder((r) => { addFiles([r.path]); toast("Prise ajoutée."); }) : null;
  const dirPick = t.multi && !isFolder && !["archive", "coffre", "code_protect"].includes(tid) ? btn("Ajouter un dossier entier", {cls: "sm ghost", icon: "folder", title: "Tous les fichiers utiles du dossier et de ses sous-dossiers"}, async () => {
    const p = await call("tool_pick_dir", tid);
    if (p && p.length) { addFiles(p); toast(`${p.length} fichier${p.length > 1 ? "s" : ""} ajouté${p.length > 1 ? "s" : ""}.`); }
    else if (p) toast(`Rien pour cet outil dans ce dossier (il prend : ${t.accept_label}).`, true);
  }) : null;
  const leftCol = el("div", {class: "col", style: "gap:18px"}, dirPick ? el("div", {class: "col", style: "gap:8px"}, drop, el("div", {class: "row"}, dirPick, el("span", {class: "muted small", text: "sous-dossiers compris"}))) : drop, recC ? el("div", {class: "card col"}, el("h2", {text: "Ou enregistre-toi"}), recC) : null, filesCard, info);

  function addFiles(paths) {
    if (!t.multi || isFolder) S.files = [];
    for (const p of paths) if (!S.files.includes(p)) S.files.push(p);
    if (!t.multi) S.files = S.files.slice(-1);
    drawFiles(); inspect(); preview(); if (t.fields.some((f) => f.type === "tracks")) drawFields();
  }
  const ordered = !t.per_file;
  function drawFiles() {
    if (!isFolder) needInfo(S.files, drawFiles);
    list.textContent = "";
    countTxt.textContent = S.files.length > 1 ? `${S.files.length} fichiers` : "";
    clearB.classList.toggle("hidden", !S.files.length);
    if (!S.files.length) list.appendChild(el("div", {class: "empty", text: isFolder ? "Aucun dossier choisi." : "Aucun fichier pour l'instant."}));
    S.files.forEach((p, i) => {
      const name = p.split(/[\\/]/).pop();
      const b = el("div", {class: "badge", style: "background:" + famColor(t.family)}); b.appendChild(icon(isFolder ? "folder" : famIcon(t.family), 16));
      const tools = el("div", {class: "row", style: "gap:2px;flex:none"});
      if (ordered && S.files.length > 1) {
        tools.append(btn("", {cls: "sm iconbtn ghost", icon: "up", title: "Monter", disabled: i === 0}, () => { S.files.splice(i - 1, 0, S.files.splice(i, 1)[0]); drawFiles(); preview(); }),
          btn("", {cls: "sm iconbtn ghost", icon: "down", title: "Descendre", disabled: i === S.files.length - 1}, () => { S.files.splice(i + 1, 0, S.files.splice(i, 1)[0]); drawFiles(); preview(); }));
      }
      const drop1 = () => { S.files.splice(S.files.indexOf(p), 1); drawFiles(); inspect(); preview(); if (t.fields.some((f) => f.type === "tracks")) drawFields(); };
      if (/^Prise de voix [\d\- .]+\.wav$/.test(name)) tools.appendChild(btn("", {cls: "sm iconbtn ghost", icon: "trash", title: "Supprimer cette prise"}, async () => {
        if (!confirmBox("Supprimer cette prise de voix ? Le fichier est effacé.")) return;
        await call("rec_delete", p); toast("Prise supprimée."); drop1();
      }));
      tools.appendChild(btn("", {cls: "sm iconbtn ghost", icon: "cancel", title: "Retirer de la liste"}, drop1));
      const row = el("div", {class: "li" + (i === S.sel && t.has_inspect && S.files.length > 1 ? " sel" : ""), title: p}, b,
        el("div", {class: "grow"}, el("b", {text: (ordered && S.files.length > 1 ? `${i + 1}. ` : "") + name}),
          el("span", {text: isFolder ? p : (FINFO[p] || "Lecture…")})), tools);
      if (t.has_inspect) row.addEventListener("click", (e) => { if (e.target.closest("button")) return; S.sel = i; drawFiles(); inspect(); });
      list.appendChild(row);
    });
  }
  async function inspect() {
    info.textContent = "";
    if (!t.has_inspect || !S.files.length) return;
    const p = S.files[Math.min(S.sel, S.files.length - 1)];
    info.appendChild(el("div", {class: "card row muted", style: "gap:10px"}, el("span", {class: "spin", "aria-hidden": "true"}), el("span", {text: "Analyse du fichier…"})));
    const r = await call("tool_inspect", tid, p);
    info.textContent = "";
    if (!r) return;
    if (r.values) { for (const [k, v] of Object.entries(r.values)) S.opts[k] = v; drawFields(); }
    const card = el("div", {class: "card col", style: "gap:10px"});
    if (r.info) card.appendChild(el("p", {class: "muted", style: "margin:0", text: r.info}));
    if (r.table) card.appendChild(tableEl(r.table));
    if (card.children.length) info.appendChild(card);
  }

  // ---- réglages
  const form = el("div", {class: "col", style: "gap:16px"});
  const prevBox = el("div", {class: "col"});
  const runB = btn(t.button || "Lancer", {cls: "primary", icon: famIcon(t.family)}, start);
  const note = t.note ? el("p", {class: "muted small", style: "margin:0", text: t.note}) : null;
  const jobBox = el("div", {class: "tasks"});
  const result = el("div", {class: "col", style: "gap:12px"});
  function drawFields() {
    form.textContent = "";
    for (const f of t.fields) {
      if (!fieldVisible(f, S.opts)) continue;
      const set = (v) => {
        S.opts[f.key] = v;
        const pre = f.sets && f.sets[v];          // un préréglage (style) règle d'un coup les autres curseurs
        if (pre) Object.assign(S.opts, pre);
        if (pre || t.fields.some((x) => x.show && f.key in x.show)) drawFields();
        preview(); remember();
      };
      const v = S.opts[f.key];
      let c;
      if (f.type === "seg") { c = seg(f.options, v, set); c.classList.add("wrap"); }
      else if (f.type === "select") c = select(f.options, v, set);
      else if (f.type === "toggle") { form.appendChild(toggle(f.label, v, set)); continue; }
      else if (f.type === "range") { form.appendChild(rangeField(f, v, (x) => { S.opts[f.key] = x; preview(); remember(); })); continue; }
      else if (f.type === "tracks") { form.appendChild(field(f.label, tracksEl(f))); continue; }
      else if (f.type === "voice") c = voicePicker(() => S.opts[f.key], (x) => { S.opts[f.key] = x; remember(); });
      else if (f.type === "number") {
        const inp = el("input", {class: "input", type: "number", min: f.min, max: f.max, step: f.step || 1, value: v, style: "width:140px"});
        inp.addEventListener("input", () => { S.opts[f.key] = inp.value; preview(); remember(); });
        c = el("div", {class: "row"}, inp, f.unit ? el("span", {class: "muted", text: f.unit}) : null);
      } else if (f.type === "color") {
        const inp = el("input", {type: "color", value: v, class: "colorin"});
        inp.addEventListener("input", () => { S.opts[f.key] = inp.value; remember(); });
        c = el("div", {class: "row"}, inp, el("span", {class: "muted small", text: v}));
        inp.addEventListener("input", () => { c.lastChild.textContent = inp.value; });
      } else if (f.type === "file" || f.type === "dir") {
        const name = el("span", {class: "grow", style: "font-weight:600;word-break:break-all", text: v ? v.split(/[\\/]/).pop() || v : (f.empty || (f.type === "dir" ? "À côté des fichiers d'origine" : "Aucun"))});
        c = el("div", {class: "row"}, name, btn("Choisir…", {cls: "sm", icon: "folder"}, async () => { const p = await call("tool_pick_field", tid, f.key); if (p) { set(p); drawFields(); } }),
          v ? btn("", {cls: "sm iconbtn ghost", icon: "cancel", title: "Retirer"}, () => { set(""); drawFields(); }) : null);
      } else if (f.type === "textarea") {
        c = el("textarea", {class: "input", rows: 3, placeholder: f.placeholder || "", style: "height:auto;padding:12px 14px;resize:vertical"});
        c.value = v || ""; c.addEventListener("input", () => { S.opts[f.key] = c.value; preview(); remember(); });
      } else {
        c = el("input", {class: "input", type: f.type === "password" ? "password" : "text", placeholder: f.placeholder || "", value: v || "", autocomplete: "off"});
        c.addEventListener("input", () => { S.opts[f.key] = c.value; preview(); if (f.type !== "password") remember(); });
      }
      if (f.fill === "wifi") c = wifiField(c);
      form.appendChild(field(f.label, c, f.hint ? el("span", {class: "muted small", text: f.hint}) : null));
    }
  }
  // Wi-Fi de ce PC : rempli tout seul s'il est connecté, sinon choix parmi les réseaux connus
  function wifiField(inp) {
    const sel = el("div"), box = el("div", {class: "col", style: "gap:8px"}, inp, sel);
    const fill = async (name, force) => {
      const w = await call("wifi_here", name || ""); if (!w) return;
      S.wifi = w;
      if (w.ssid && (force || !S.opts.ssid || (w.ssid === S.opts.ssid && !S.opts.wpw && w.password))) { S.opts.ssid = w.ssid; S.opts.wpw = w.password; drawFields(); preview(); if (force) toast(`Wi-Fi « ${w.ssid} » rempli.`); }
      else { if (force && w.text) toast(w.text, true); tools(); }
    };
    const tools = () => {
      const w = S.wifi || {known: [], text: ""}; sel.textContent = "";
      sel.appendChild(el("div", {class: "row"}, btn("Le Wi-Fi de ce PC", {cls: "sm", icon: "retry"}, () => fill("", true)),
        w.known.length ? select([["", "Réseaux déjà enregistrés…"], ...w.known.map((k) => [k, k])], "", (k) => { if (k) fill(k, true); }) : null));
      if (w.text && !S.opts.ssid) sel.appendChild(el("span", {class: "muted small", text: w.text}));
    };
    tools(); if (!S.wifi) { S.wifi = {known: [], text: "Je regarde à quel Wi-Fi ce PC est connecté…"}; tools(); fill(S.opts.ssid && !S.opts.wpw ? S.opts.ssid : ""); }
    return box;
  }
  // mixage : rôle, volume et place de chaque piste
  function tracksEl(f) {
    const box = el("div", {class: "col", style: "gap:8px"});
    const val = S.opts[f.key] && typeof S.opts[f.key] === "object" ? S.opts[f.key] : (S.opts[f.key] = {});
    if (!S.files.length) { box.appendChild(el("p", {class: "muted", style: "margin:0", text: "Ajoute une voix seule, ou plusieurs pistes : leur rôle est deviné d'après leur nom et leur son."})); return box; }
    const miss = S.files.filter((p) => !val[p] || !val[p].role);
    if (miss.length) { call("mix_roles", S.files).then((g) => { if (!g) return; for (const p of S.files) if (!val[p] || !val[p].role) val[p] = Object.assign({gain: 0, pan: null, mute: false}, val[p], {role: g[p] || "inst"}); drawFields(); }); return box; }
    for (const p of S.files) {
      const q = val[p];
      const g = el("input", {class: "input sm", type: "number", min: -24, max: 24, step: 0.5, value: q.gain || 0, title: "Volume en plus ou en moins (dB)", style: "width:64px;flex:none"}); g.addEventListener("input", () => { q.gain = Number(g.value) || 0; });
      const pan = select([["", "Place auto"], ["-100", "Gauche"], ["-50", "Un peu à gauche"], ["0", "Centre"], ["50", "Un peu à droite"], ["100", "Droite"]], q.pan === null || q.pan === undefined ? "" : q.pan, (v) => { q.pan = v === "" ? null : Number(v); }); pan.classList.add("sm");
      const role = select(f.roles, q.role, (v) => { q.role = v; }); role.classList.add("sm");
      box.appendChild(el("div", {class: "track" + (q.mute ? " off" : "")}, el("b", {text: p.split(/[\\/]/).pop(), title: p}), el("div", {class: "row", style: "gap:6px;flex-wrap:nowrap"}, role, g, el("span", {class: "muted small", text: "dB"}), pan,
        btn("", {cls: "sm iconbtn ghost", icon: q.mute ? "mute" : "speaker", title: q.mute ? "Piste coupée : cliquer pour la remettre" : "Couper cette piste"}, () => { q.mute = !q.mute; drawFields(); }))));
    }
    return box;
  }
  let pt = null;
  function preview() {
    if (!t.has_preview) return;
    clearTimeout(pt);
    pt = setTimeout(async () => {
      if (!S.files.length && !optional) { prevBox.textContent = ""; return; }
      const turn = preview.n = (preview.n || 0) + 1;
      const r = await call("tool_preview", tid, S.files, S.opts);
      if (turn !== preview.n) return;
      prevBox.textContent = "";
      if (r && r.image) prevBox.append(el("img", {class: "qrprev", src: r.image, alt: "Aperçu"}), el("p", {class: "small", style: "margin:0;text-align:center;color:" + (r.bad ? "var(--bad)" : "var(--ok)"), text: r.caption}));
      else if (r && r.hint) prevBox.appendChild(el("p", {class: "muted small", style: "margin:0", text: r.hint}));
      if (r && r.rows) prevBox.appendChild(tableEl({title: "Aperçu", head: r.head, rows: r.rows}));
      else if (r && r.error) prevBox.appendChild(el("p", {class: "small", style: "color:var(--bad)", text: r.error}));
    }, 250);
  }
  async function start() {
    if (!optional && !S.files.length) return toast(isFolder ? "Choisis d'abord un dossier." : "Ajoute d'abord des fichiers.", true);
    runB.disabled = true;
    const r = await call("tool_start", tid, S.files, S.opts);
    runB.disabled = false;
    if (!r) return;
    if (!r.ok) return toast(r.text, true);
    S.job = r.job; S.shown = null; result.textContent = "";
    poll();
  }
  const needs = BOOT.ia_needs[tid] ? needsBanner(tid) : null;
  if (needs) root.insertBefore(needs, root.children[1]);
  const hasOpts = t.fields.some((f) => !["file", "dir", "password"].includes(f.type));
  const toolPresets = hasOpts ? presetBar("tool:" + tid, () => Object.assign({}, S.opts), (o, n) => {
    Object.assign(S.opts, o); drawFields(); preview(); remember(); toast(`Préréglage « ${n} » appliqué.`);
  }) : null;
  const right = el("div", {class: "card col", style: "gap:18px;align-self:start"},
    el("div", {class: "row", style: "gap:10px;flex-wrap:wrap"}, el("h2", {text: "Réglages"}), el("div", {class: "spacer"}), toolPresets), form, note, prevBox,
    el("div", {class: "row"}, runB, tid === "mixage" || tid === "mastering" ? btn("Régler à l'oreille dans le Studio", {cls: "ghost", icon: "wave", title: "Écoute en direct pendant que tu règles ; rien n'est enregistré avant que tu cliques sur Enregistrer"}, () => {
      if (!S.files.length) return toast("Ajoute d'abord tes fichiers.", true);
      const tr = S.opts.tracks && typeof S.opts.tracks === "object" ? S.opts.tracks : {};
      const files = S.files.filter((p) => !(tr[p] && tr[p].mute));
      SAVED.studio = Object.assign(SAVED.studio || {adv: false, ab: "moby"}, {files, roles: Object.fromEntries(files.filter((p) => tr[p] && tr[p].role).map((p) => [p, tr[p].role])), sid: null, playing: false, autoOpen: true});
      go("studio");
    }) : null, t.kind === "files" && t.per_file ? btn("Surveiller un dossier", {cls: "ghost", icon: "folder", title: "Chaque fichier qui arrive dans ce dossier passera dans cet outil avec ces réglages"},
      async () => { const r = await call("watch_add", tid, S.opts); if (r && r.ok) toast("Dossier surveillé : " + r.folder.split(/[\\/]/).pop() + ". Les résultats iront dans « Moby »."); else if (r && r.text) toast(r.text, true); }) : null), jobBox, result);
  if (!t.fields.length) right.firstChild.textContent = t.name;
  const side = tid === "qr" ? el("div", {class: "card col sticky", style: "gap:16px;align-self:start"}, el("h2", {text: "Aperçu"}), prevBox, runB.parentNode, jobBox, result) : null;
  if (["mastering", "mixage"].includes(tid)) leftCol.appendChild(el("div", {class: "card col respane", style: "gap:12px"}, jobBox, result));
  const showFiles = () => { const on = !optional || S.opts.mode === "read"; leftCol.classList.toggle("hidden", !on); grid.classList.toggle("single", !on && !side); if (side) { side.firstChild.classList.toggle("hidden", on); grid.classList.toggle("three", on); } };
  const grid = el("div", {class: "grid2 toolgrid"}, leftCol, right, side);
  root.appendChild(grid);
  drawFiles(); drawFields(); inspect(); preview(); showFiles();
  const oldDraw = drawFields;

  async function showResult(jid) {
    const r = await call("tool_job", jid);
    if (!r) return;
    result.textContent = "";
    const card = el("div", {class: "result " + (r.state === "error" ? "bad" : "")});
    if (r.state === "error") card.appendChild(el("p", {style: "margin:0;font-weight:600", text: r.error}));
    else if (r.summary) card.appendChild(el("p", {style: "margin:0;font-weight:600", text: r.summary}));
    if (r.text) {
      const ta = el("textarea", {class: "input", rows: 8, style: "height:auto;padding:12px;font-size:14px;line-height:1.5", readonly: true}); ta.value = r.text;
      card.append(ta, el("div", {class: "row"}, btn("Copier le texte", {cls: "primary sm", icon: "copy"}, () => { call("clipboard_copy", r.text); toast("Texte copié"); })));
    }
    if (r.listen && r.listen.tracks.length) card.appendChild(listenCard(r.listen));
    for (const tb of r.tables) card.appendChild(tableEl(tb));
    if (tid === "cible" && r.state === "done") call("tool_spec", "mastering").then((s) => { if (s) TOOL.mastering = s; });
    if (COMPARE_TOOLS.includes(tid) && r.outputs.length && r.state === "done") {
      const cmpBox = el("div", {class: "col", style: "gap:8px"});
      card.appendChild(cmpBox);
      const showCmp = async (i) => {
        const v = await call("compare_view", jid, i);
        cmpBox.textContent = "";
        if (!v) return;
        const tabs = r.outputs.length > 1 ? el("div", {class: "row", style: "gap:6px"}, r.files.slice(0, 12).map((n, k) => {
          const b = btn(n, {cls: "sm" + (k === i ? " primary" : "")}, () => showCmp(k)); return b; })) : null;
        cmpBox.append(...[tabs, compareEl(v.before, v.after, ["Avant · " + v.sizes[0], "Après · " + v.sizes[1]])].filter(Boolean));
      };
      showCmp(0);
    }
    if (r.outputs.length) {
      const outs = el("div", {class: "list"});
      r.outputs.slice(0, 50).forEach((o, i) => {
        const b = el("div", {class: "badge", style: "background:" + famColor(t.family)}); b.appendChild(icon(o.dir ? "folder" : "check", 16));
        outs.appendChild(el("div", {class: "li"}, b, el("div", {class: "grow"}, el("b", {text: o.name})),
          o.dir ? null : btn("Ouvrir", {cls: "sm"}, () => call("tool_output", jid, i, "open")),
          btn("", {cls: "sm iconbtn", icon: "folder", title: "Afficher dans le dossier"}, () => call("tool_output", jid, i, "folder"))));
      });
      card.appendChild(outs);
    }
    if (r.edit) {
      if (tid === "sub_editor") { SAVED.editor = {jid}; go("editor"); return; }
      card.appendChild(el("div", {class: "row"}, btn("Ouvrir l'éditeur de sous-titres", {cls: "primary", icon: "eye"}, () => { SAVED.editor = {jid}; go("editor"); })));
    }
    if (card.children.length) result.appendChild(card);
  }
  return {
    leave: () => { if (recC) recC.leave(); },
    update: (st) => {
      showFiles();
      if (needs) needs.refresh();
      const mine = st.tasks.filter((x) => x.tool === tid && !["done"].includes(x.state));
      jobBox.textContent = "";
      for (const x of mine) jobBox.appendChild(taskRow(x));
      const cur = S.job && st.tasks.find((x) => x.job === S.job);
      if (cur && ["done", "error"].includes(cur.state) && S.shown !== cur.state + cur.status) { S.shown = cur.state + cur.status; showResult(S.job); }
    },
    drop: async (paths) => {
      const ok = await call("tool_filter", tid, paths);
      if (ok && ok.length) { addFiles(ok); if (ok.length > paths.length) toast(`${ok.length} fichiers ajoutés (dossiers et sous-dossiers compris).`); else if (ok.length < paths.length) toast(`${paths.length - ok.length} fichier(s) ignoré(s) : pas pour cet outil.`); }
      else toast(isFolder ? "Dépose un dossier." : `Cet outil prend : ${t.accept_label}.`, true);
    },
  };
};

function tableEl(tb) {
  const box = el("div", {class: "tbl" + (tb.head && tb.head.length ? "" : " notes")});
  if (tb.title) box.appendChild(el("div", {class: "tbl-t", text: tb.title}));
  const table = el("table");
  if (tb.head && tb.head.length) table.appendChild(el("thead", null, el("tr", null, tb.head.map((h) => el("th", {text: h})))));
  table.appendChild(el("tbody", null, tb.rows.map((r) => el("tr", null, r.map((c) => el("td", {text: c, title: c.length > 40 ? c : null}))))));
  box.appendChild(el("div", {class: "tbl-s"}, table));
  return box;
}


/* ---------------------------------------------------------------- modèles d'IA requis par un outil */
function needsBanner(tid, why) {
  const box = el("div", {class: "col hidden", style: "gap:10px"});
  let key = "";
  box.refresh = async (force) => {
    const ia = ST && ST.ia ? ST.ia.current + ST.ia.queue.join() + Math.round(ST.ia.progress / 5) : "";
    if (!force && ia === key) return;
    key = ia;
    const n = await call("tool_needs", tid);
    box.textContent = "";
    const miss = (n || []).filter((x) => !x.ok);
    box.classList.toggle("hidden", !miss.length);
    for (const x of miss) {
      const busy = ST && ST.ia && (ST.ia.current === x.install || ST.ia.queue.includes(x.install));
      const ic = el("div", {class: "ticon", style: "background:var(--accent);width:40px;height:40px"}); ic.appendChild(icon("download", 18));
      const right = !x.available ? el("span", {class: "pill wait", text: "Bientôt sur ce système"})
        : busy ? el("span", {class: "pill run", text: ST.ia.current === x.install ? `Installation… ${Math.round(ST.ia.progress)} %` : "En attente"})
        : btn(`Installer (${x.size >= 1000 ? (x.size / 1000).toFixed(1).replace(".", ",") + " Go" : x.size + " Mo"})`, {cls: "primary sm", icon: "download"},
            async () => { await call("ia_install", [x.install]); poll(); setTimeout(() => box.refresh(true), 400); });
      box.appendChild(el("div", {class: "needs"}, ic, el("div", {class: "grow"}, el("b", {text: x.label}),
        el("span", {text: x.broken ? BROKEN : why || "Cet outil en a besoin. Il se télécharge une seule fois, puis tout se passe sur ton ordinateur."})), right));
    }
  };
  box.refresh(true);
  return box;
}

/* ---------------------------------------------------------------- éditeur de sous-titres */
function msTxt(ms) {
  ms = Math.max(0, Math.round(ms));
  const h = Math.floor(ms / 3600000), m = Math.floor(ms / 60000) % 60, s = Math.floor(ms / 1000) % 60, r = ms % 1000;
  return (h ? h + ":" + String(m).padStart(2, "0") : String(m).padStart(2, "0")) + ":" + String(s).padStart(2, "0") + "." + String(r).padStart(3, "0");
}
function txtMs(t) {
  const p = String(t).trim().replace(",", ".").split(":").map(Number);
  if (p.some(isNaN)) return null;
  let v = 0; for (const x of p) v = v * 60 + x; return Math.round(v * 1000);
}

PAGES.editor = (root) => {
  const E = SAVED.editor;
  if (!E) return PAGES.tool(root, "sub_editor");
  setAccent("video");
  const status = el("span", {class: "muted small", text: "Chargement…"});
  const head = el("div", {class: "head"}, el("div", null, el("h1", {text: "Éditeur de sous-titres"}), el("p", {class: "sub", id: "edName", text: ""})),
    el("div", {class: "row"}, status));
  root.appendChild(head);
  const body = el("div", {class: "editor"});
  root.appendChild(body);
  (async () => {
    const r = await call("editor_open", E.jid || null, E.media || null, E.subs || null);
    if (!r || !r.ok) { status.textContent = (r && r.text) || "Ouverture impossible."; return; }
    E.media = r.media; E.subs = r.subs; E.segs = E.segs && E.keep ? E.segs : r.segs.map((s) => ({...s})); E.dur = r.dur * 1000;
    document.getElementById("edName").textContent = r.name + (r.subs ? " · " + r.subs.split(/[\\/]/).pop() : " · nouveaux sous-titres");
    status.textContent = `${E.segs.length} sous-titres`;
    build(r);
  })();

  function build(r) {
    const media = el(r.video ? "video" : "audio", {src: r.url, preload: "auto", controls: true, class: r.video ? "ed-video" : "ed-audio"});
    const cap = el("div", {class: "ed-cap"});
    const stage = el("div", {class: "ed-stage"}, media, r.video ? cap : null);
    const cv = el("canvas", {class: "ed-tl", height: 120});
    const zoomIn = btn("", {cls: "sm iconbtn", icon: "plus", title: "Zoomer"}, () => { view.dur = Math.max(4000, view.dur / 1.6); draw(); });
    const zoomOut = btn("", {cls: "sm iconbtn", icon: "minus", title: "Dézoomer"}, () => { view.dur = Math.min(E.dur || 60000, view.dur * 1.6); draw(); });
    const addB = btn("Ajouter ici", {cls: "sm", icon: "plus"}, () => {
      const t = media.currentTime * 1000;
      E.segs.push({start: Math.round(t), end: Math.round(t + 2000), text: "…"}); E.segs.sort((a, b) => a.start - b.start); dirty(); drawList(); draw();
    });
    const save = async (fmt) => {
      const res = await call("editor_save", E.media, E.subs, E.segs, fmt);
      if (res && res.ok) { if (fmt === "srt") E.subs = res.path; E.clean = true; status.textContent = `Enregistré : ${res.name}`; toast(`${res.count} sous-titres enregistrés dans ${res.name}.`); }
      return res;
    };
    const saveB = btn("Enregistrer (SRT)", {cls: "primary", icon: "check"}, () => save("srt"));
    const vttB = btn("VTT", {cls: ""}, () => save("vtt"));
    const burnB = btn("Ajouter à la vidéo", {cls: "", icon: "video"}, async () => {
      const res = await save("srt");
      if (!res || !res.ok) return;
      SAVED.tool_video_subs = {files: [E.media], opts: {subfile: res.path}, job: null};
      go("tool:video_subs");
    });
    const folderB = btn("", {cls: "iconbtn", icon: "folder", title: "Afficher le fichier"}, () => E.subs && call("reveal", E.subs));
    head.lastChild.replaceChildren(status, folderB, vttB, burnB, saveB);
    const list = el("div", {class: "ed-list"});
    body.append(el("div", {class: "col", style: "gap:12px;min-width:0"}, stage,
      el("div", {class: "card tight col", style: "gap:8px"}, el("div", {class: "row"}, el("b", {text: "Chronologie"}),
        el("span", {class: "muted small", text: "Glisse les bords d'un bloc pour changer ses temps · molette pour avancer · Ctrl + molette pour zoomer"}),
        el("div", {class: "spacer"}), addB, zoomOut, zoomIn), cv)),
      el("div", {class: "card tight ed-side"}, list));
    const view = {start: 0, dur: Math.min(E.dur || 30000, 30000)};
    function dirty() { E.clean = false; status.textContent = `${E.segs.length} sous-titres · modifications non enregistrées`; }
    function drawList() {
      list.textContent = "";
      E.segs.forEach((s, i) => {
        const a = el("input", {class: "ed-t", value: msTxt(s.start), title: "Début"}), b = el("input", {class: "ed-t", value: msTxt(s.end), title: "Fin"});
        const ta = el("textarea", {class: "ed-text", rows: 2}); ta.value = s.text;
        const fix = (inp, k) => inp.addEventListener("change", () => { const v = txtMs(inp.value); if (v === null) { inp.value = msTxt(s[k]); return; } s[k] = v; if (s.end <= s.start) s.end = s.start + 500; dirty(); draw(); });
        fix(a, "start"); fix(b, "end");
        ta.addEventListener("input", () => { s.text = ta.value; dirty(); draw(); });
        const del = btn("", {cls: "sm iconbtn ghost", icon: "trash", title: "Supprimer"}, () => { E.segs.splice(i, 1); dirty(); drawList(); draw(); });
        const row = el("div", {class: "ed-row"}, el("div", {class: "ed-num", text: String(i + 1)}),
          el("div", {class: "col", style: "gap:6px;flex:1;min-width:0"}, el("div", {class: "row", style: "gap:6px"}, a, el("span", {class: "muted", text: "→"}), b, el("div", {class: "spacer"}), del), ta));
        row.addEventListener("click", (e) => { if (e.target.closest("input,textarea,button")) return; media.currentTime = s.start / 1000 + 0.001; media.play(); });
        a.addEventListener("focus", () => { media.currentTime = s.start / 1000; });
        s._row = row;
        list.appendChild(row);
      });
    }
    function draw() {
      const w = cv.clientWidth, h = 120, dpr = devicePixelRatio || 1;
      if (cv.width !== Math.round(w * dpr)) { cv.width = Math.round(w * dpr); cv.height = h * dpr; }
      const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0);
      const css = getComputedStyle(document.documentElement);
      g.fillStyle = css.getPropertyValue("--soft").trim(); g.fillRect(0, 0, w, h);
      const x = (ms) => (ms - view.start) / view.dur * w;
      // graduations
      g.fillStyle = css.getPropertyValue("--muted2").trim(); g.font = "11px Inter, sans-serif";
      const stepS = [1, 2, 5, 10, 15, 30, 60, 120, 300].find((s) => view.dur / 1000 / s < 12) || 600;
      for (let t = Math.ceil(view.start / 1000 / stepS) * stepS; t * 1000 < view.start + view.dur; t += stepS) {
        g.fillRect(x(t * 1000), 0, 1, 6); g.fillText(msTxt(t * 1000).slice(0, -4), x(t * 1000) + 3, 12);
      }
      // forme d'onde
      g.fillStyle = css.getPropertyValue("--muted2").trim() + "88";
      const pps = r.pps, mid = 70;
      for (let px = 0; px < w; px++) {
        const t0 = view.start + px / w * view.dur, i = Math.floor(t0 / 1000 * pps), j = Math.max(i + 1, Math.floor((view.start + (px + 1) / w * view.dur) / 1000 * pps));
        let m = 0; for (let k = i; k < j && k < r.peaks.length; k++) m = Math.max(m, r.peaks[k] || 0);
        const hh = m / 100 * 44; g.fillRect(px, mid - hh, 1, hh * 2 || 1);
      }
      // blocs
      const acc = css.getPropertyValue("--accent").trim();
      for (const s of E.segs) {
        const a = x(s.start), b = x(s.end);
        if (b < 0 || a > w) continue;
        const on = media.currentTime * 1000 >= s.start && media.currentTime * 1000 < s.end;
        g.fillStyle = acc + (on ? "55" : "30"); g.strokeStyle = acc; g.lineWidth = on ? 2 : 1;
        g.beginPath(); g.roundRect(a, 20, Math.max(2, b - a), 92, 6); g.fill(); g.stroke();
        g.save(); g.beginPath(); g.rect(a + 4, 20, Math.max(0, b - a - 8), 92); g.clip();
        g.fillStyle = css.getPropertyValue("--text").trim(); g.font = "600 12px Inter, sans-serif"; g.fillText(s.text.replace(/\n/g, " "), a + 6, 36); g.restore();
      }
      const ph = x(media.currentTime * 1000);
      g.fillStyle = "#ff3b5c"; g.fillRect(ph - 1, 0, 2, h);
    }
    // interactions sur la chronologie
    let drag = null;
    const msAt = (e) => view.start + (e.offsetX / cv.clientWidth) * view.dur;
    const hit = (e) => {
      const t = msAt(e), tol = view.dur / cv.clientWidth * 7;
      for (const s of E.segs) {
        if (Math.abs(t - s.start) < tol) return {s, edge: "start"};
        if (Math.abs(t - s.end) < tol) return {s, edge: "end"};
      }
      const s = E.segs.find((s) => t > s.start && t < s.end);
      return s ? {s, edge: "move", off: t - s.start} : null;
    };
    cv.addEventListener("mousemove", (e) => {
      if (drag) {
        const t = Math.max(0, Math.round(msAt(e))), s = drag.s;
        if (drag.edge === "start") s.start = Math.min(t, s.end - 200);
        else if (drag.edge === "end") s.end = Math.max(t, s.start + 200);
        else { const d = s.end - s.start; s.start = Math.max(0, t - drag.off); s.end = s.start + d; }
        drag.moved = true; draw(); return;
      }
      const hv = hit(e); cv.style.cursor = hv ? (hv.edge === "move" ? "grab" : "ew-resize") : "pointer";
    });
    cv.addEventListener("mousedown", (e) => { drag = hit(e); if (!drag) { media.currentTime = msAt(e) / 1000; draw(); } });
    window.addEventListener("mouseup", () => {
      if (drag && drag.moved) { E.segs.sort((a, b) => a.start - b.start); dirty(); drawList(); const s = drag.s; if (s._row) s._row.scrollIntoView({block: "nearest"}); }
      else if (drag && drag.s) { media.currentTime = drag.s.start / 1000 + 0.001; }
      drag = null;
    });
    cv.addEventListener("wheel", (e) => {
      e.preventDefault();
      if (e.ctrlKey) { const c = msAt(e), f = e.deltaY > 0 ? 1.25 : 0.8; view.dur = Math.min(E.dur || 60000, Math.max(3000, view.dur * f)); view.start = Math.max(0, c - (e.offsetX / cv.clientWidth) * view.dur); }
      else view.start = Math.max(0, Math.min((E.dur || 0) - view.dur, view.start + (e.deltaY + e.deltaX) / cv.clientWidth * view.dur));
      draw();
    }, {passive: false});
    let lastRow = null;
    function tick() {
      if (!document.body.contains(cv)) return;
      const t = media.currentTime * 1000;
      if (!media.paused && (t > view.start + view.dur * 0.9 || t < view.start)) view.start = Math.max(0, t - view.dur * 0.1);
      const cur = E.segs.find((s) => t >= s.start && t < s.end);
      cap.textContent = cur ? cur.text : ""; cap.classList.toggle("hidden", !cur);
      if (cur && cur._row !== lastRow) { if (lastRow) lastRow.classList.remove("on"); lastRow = cur._row; if (lastRow) { lastRow.classList.add("on"); if (!media.paused) lastRow.scrollIntoView({block: "nearest", behavior: "smooth"}); } }
      draw(); requestAnimationFrame(tick);
    }
    document.addEventListener("keydown", E.key = (e) => {
      if (!document.body.contains(cv)) { document.removeEventListener("keydown", E.key); return; }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); save("srt"); }
      else if (e.key === " " && !e.target.closest("input,textarea")) { e.preventDefault(); media.paused ? media.play() : media.pause(); }
    });
    drawList(); requestAnimationFrame(tick);
    new ResizeObserver(draw).observe(cv);
  }
  return {};
};

/* ---------------------------------------------------------------- gomme magique */
PAGES.erase = (root) => {
  const G = SAVED.erase || (SAVED.erase = {path: "", history: []});
  setAccent("image");
  const dot = el("div", {class: "ticon", style: "background:" + famColor("image")}); dot.appendChild(icon("image", 22));
  root.appendChild(el("div", {class: "head"}, el("div", {class: "row", style: "gap:14px"}, dot,
    el("div", null, el("h1", {text: "Gomme magique"}), el("p", {class: "sub", text: "Peins sur ce qu'il faut effacer, l'IA reconstruit le fond."}))),
    btn("Image", {cls: "sm ghost", icon: "back"}, () => go("fam:image"))));
  const needs = needsBanner("erase");
  root.appendChild(needs);
  const wrap = el("div", {class: "er-wrap"});
  const img = el("img", {class: "er-img", alt: ""});
  const cv = el("canvas", {class: "er-mask"});
  const stage = el("div", {class: "er-stage hidden"}, img, cv);
  const big = el("div", {class: "big"}); big.appendChild(icon("plus", 28));
  const drop = el("div", {class: "drop"}, big, el("div", null, el("h2", {text: "Glisse une photo ici"}), el("p", {class: "muted", style: "margin:4px 0 0", text: "ou clique pour la choisir"})));
  drop.addEventListener("click", async () => { const p = await call("tool_pick", "erase"); if (p && p.length) load(p[0], true); });
  const size = el("input", {type: "range", min: 6, max: 160, value: G.size || 40});
  size.addEventListener("input", () => { G.size = +size.value; });
  const runB = btn("Effacer", {cls: "primary", icon: "spark"}, run);
  const undoB = btn("Annuler", {cls: "", icon: "back"}, async () => { if (G.history.length > 1) { G.history.pop(); await load(G.history[G.history.length - 1], false); } });
  const clearB = btn("Effacer le pinceau", {cls: "", icon: "cancel"}, () => { cv.getContext("2d").clearRect(0, 0, cv.width, cv.height); });
  const openB = btn("", {cls: "iconbtn", icon: "folder", title: "Afficher le fichier"}, () => G.path && call("reveal", G.path));
  const cmpWrap = el("div", {class: "col hidden", style: "gap:8px"});
  const cmpB = btn("Avant / après", {cls: "", icon: "eye"}, async () => {
    if (!cmpWrap.classList.contains("hidden")) { cmpWrap.classList.add("hidden"); stage.classList.remove("hidden"); return; }
    if (G.history.length < 2) return toast("Efface d'abord quelque chose.");
    const a = await call("image_view", G.history[0]), b = await call("image_view", G.path);
    cmpWrap.textContent = ""; cmpWrap.appendChild(compareEl(a.src, b.src)); cmpWrap.classList.remove("hidden"); stage.classList.add("hidden");
  });
  const newB = btn("Autre photo", {cls: "ghost", icon: "plus"}, async () => { const p = await call("tool_pick", "erase"); if (p && p.length) load(p[0], true); });
  const info = el("span", {class: "muted small"});
  const bar = el("div", {class: "card tight row hidden", style: "gap:14px"}, el("b", {text: "Pinceau"}), size, clearB, undoB, el("div", {class: "spacer"}), info, cmpB, openB, newB, runB);
  wrap.append(drop, bar, stage, cmpWrap);
  root.appendChild(wrap);
  async function load(p, fresh) {
    const v = await call("image_view", p);
    if (!v) return toast("Image illisible.", true);
    G.path = p; if (fresh) G.history = [p];
    img.src = v.src; G.w = v.w; G.h = v.h;
    img.onload = () => { cv.width = img.naturalWidth; cv.height = img.naturalHeight; };
    drop.classList.add("hidden"); stage.classList.remove("hidden"); bar.classList.remove("hidden");
    info.textContent = `${p.split(/[\\/]/).pop()} · ${v.w} × ${v.h}`;
  }
  let painting = false, last = null;
  const pos = (e) => { const b = cv.getBoundingClientRect(); return [(e.clientX - b.left) * cv.width / b.width, (e.clientY - b.top) * cv.height / b.height]; };
  const stroke = (a, b) => {
    const g = cv.getContext("2d"), r = (G.size || 40) * cv.width / cv.getBoundingClientRect().width;
    g.strokeStyle = "rgba(255,59,92,.55)"; g.fillStyle = "rgba(255,59,92,.55)"; g.lineWidth = r; g.lineCap = "round"; g.lineJoin = "round";
    g.globalCompositeOperation = "copy" === "x" ? "copy" : "source-over";
    g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke();
  };
  cv.addEventListener("pointerdown", (e) => { painting = true; last = pos(e); stroke(last, last); cv.setPointerCapture(e.pointerId); });
  cv.addEventListener("pointermove", (e) => { if (!painting) return; const p = pos(e); stroke(last, p); last = p; });
  cv.addEventListener("pointerup", () => { painting = false; });
  async function run() {
    // masque binaire (blanc = à effacer)
    const m = document.createElement("canvas"); m.width = cv.width; m.height = cv.height;
    const g = m.getContext("2d"); g.fillStyle = "#000"; g.fillRect(0, 0, m.width, m.height);
    const src = cv.getContext("2d").getImageData(0, 0, cv.width, cv.height), dst = g.getImageData(0, 0, m.width, m.height);
    let any = false;
    for (let i = 3; i < src.data.length; i += 4) if (src.data[i] > 10) { dst.data[i - 3] = dst.data[i - 2] = dst.data[i - 1] = 255; any = true; }
    if (!any) return toast("Peins d'abord ce qu'il faut effacer.", true);
    g.putImageData(dst, 0, 0);
    runB.disabled = true; runB.lastChild.textContent = "Calcul…";
    const r = await call("erase_start", G.path, m.toDataURL("image/png"));
    if (!r || !r.ok) { runB.disabled = false; runB.lastChild.textContent = "Effacer"; return toast((r && r.text) || "Erreur", true); }
    G.job = r.job;
  }
  return {update: (st) => {
    needs.refresh();
    if (!G.job) return;
    const t = st.tasks.find((x) => x.job === G.job);
    if (!t || !["done", "error"].includes(t.state)) return;
    const jid = G.job; G.job = null; runB.disabled = false; runB.lastChild.textContent = "Effacer";
    if (t.state === "error") return toast(t.error || "Erreur", true);
    call("tool_output_path", jid, 0).then(async (p) => { if (p) { G.history.push(p); cv.getContext("2d").clearRect(0, 0, cv.width, cv.height); await load(p, false); toast("Effacé. Tu peux continuer, c'est enregistré à chaque passage."); } });
  }, drop: (paths) => { if (paths.length) call("tool_filter", "erase", paths).then((p) => p && p.length ? load(p[0], true) : toast("Dépose une image.", true)); }};
};


/* ---------------------------------------------------------------- avant / après */
function compareEl(before, after, labels) {
  const a = el("img", {src: after, alt: "Après", draggable: "false"});
  const b = el("img", {src: before, alt: "Avant", draggable: "false"});
  const top = el("div", {class: "cmp-top"}, b);
  const handle = el("div", {class: "cmp-h"}, el("i"));
  const box = el("div", {class: "cmp"}, a, top, handle,
    el("span", {class: "cmp-l l", text: (labels && labels[0]) || "Avant"}), el("span", {class: "cmp-l r", text: (labels && labels[1]) || "Après"}));
  const set = (p) => { p = Math.max(0, Math.min(100, p)); box.style.setProperty("--p", p + "%"); };
  set(50);
  a.addEventListener("load", () => { box.style.aspectRatio = `${a.naturalWidth} / ${a.naturalHeight}`; });
  const move = (e) => { const r = box.getBoundingClientRect(); set((e.clientX - r.left) / r.width * 100); };
  let on = false;
  box.addEventListener("pointerdown", (e) => { on = true; box.setPointerCapture(e.pointerId); move(e); });
  box.addEventListener("pointermove", (e) => { if (on) move(e); });
  box.addEventListener("pointerup", () => { on = false; });
  return box;
}
const COMPARE_TOOLS = ["remove_bg", "product_photo", "image_compress", "upscale_image", "image_batch", "erase", "face_restore"];

/* ---------------------------------------------------------------- capture d'écran */
PAGES.capture = (root) => {
  setAccent("utils");
  const C = SAVED.cap || (SAVED.cap = {ops: [], tool: "blur", color: "#ff3b5c"});
  const dot = el("div", {class: "ticon", style: "background:" + famColor("utils")}); dot.appendChild(icon("image", 22));
  root.appendChild(el("div", {class: "head"}, el("div", {class: "row", style: "gap:14px"}, dot,
    el("div", null, el("h1", {text: "Capture d'écran"}), el("p", {class: "sub", text: "Capture, floute les infos sensibles, annote, puis copie ou enregistre."}))),
    btn("Utilitaires", {cls: "sm ghost", icon: "back"}, () => go("fam:utils"))));
  const img = el("img", {class: "cap-img", draggable: "false"});
  const cv = el("canvas", {class: "cap-cv"});
  const stage = el("div", {class: "cap-stage hidden"}, img, cv);
  const shot = btn("Capturer l'écran", {cls: "primary", icon: "image"}, async () => {
    shot.disabled = true; const r = await call("screen_capture"); shot.disabled = false;
    if (!r || r.error) return toast((r && r.error) || "Capture impossible", true);
    show(r);
  });
  const openB = btn("Ouvrir une image", {cls: "", icon: "folder"}, async () => { const r = await call("capture_load"); if (r) show(r); });
  const toolSeg = seg([["blur", "Flouter"], ["box", "Encadrer"], ["arrow", "Flèche"], ["text", "Texte"], ["crop", "Recadrer"]], C.tool, (v) => { C.tool = v; });
  const colorIn = el("input", {type: "color", value: C.color, class: "colorin"}); colorIn.addEventListener("input", () => { C.color = colorIn.value; draw(); });
  const autoB = btn("Flouter les infos sensibles", {cls: "", icon: "eye"}, async () => {
    autoB.disabled = true; const r = await call("capture_sensitive"); autoB.disabled = false;
    if (!r || r.error) return toast((r && r.error) || "Analyse impossible", true);
    for (const [x, y, w, h] of r) C.ops.push({k: "blur", x, y, w, h});
    draw(); toast(r.length ? `${r.length} zone${r.length > 1 ? "s" : ""} floutée${r.length > 1 ? "s" : ""} (e-mails, téléphones, IBAN, cartes…)` : "Rien de sensible trouvé.");
  });
  const undoB = btn("", {cls: "iconbtn", icon: "back", title: "Annuler"}, () => { C.ops.pop(); draw(); });
  const save = async (copy) => {
    const r = await call("capture_save", C.ops, copy);
    if (r && r.ok) toast((r.copied ? "Copiée dans le presse-papiers et enregistrée : " : "Enregistrée : ") + r.name);
    return r;
  };
  const copyB = btn("Copier", {cls: "primary", icon: "copy"}, () => save(true));
  const saveB = btn("Enregistrer", {cls: "", icon: "check"}, async () => { const r = await save(false); if (r && r.ok) call("reveal", r.path); });
  const bar = el("div", {class: "card tight row hidden", style: "gap:10px"}, toolSeg, colorIn, autoB, undoB, el("div", {class: "spacer"}), saveB, copyB);
  root.append(el("div", {class: "row"}, shot, openB, el("span", {class: "muted small", text: "Moby se cache le temps de la capture."})), bar, stage);
  function show(r) {
    C.ops = []; C.w = r.w; C.h = r.h; img.src = r.src;
    img.onload = () => { cv.width = r.w; cv.height = r.h; draw(); };
    stage.classList.remove("hidden"); bar.classList.remove("hidden");
  }
  function draw() {
    const g = cv.getContext("2d"); g.clearRect(0, 0, cv.width, cv.height);
    const lw = Math.max(3, cv.width / 500);
    for (const o of C.ops) {
      g.strokeStyle = o.c || C.color; g.fillStyle = o.c || C.color; g.lineWidth = lw;
      if (o.k === "blur") { g.fillStyle = "rgba(120,120,140,.85)"; g.fillRect(o.x, o.y, o.w, o.h); g.strokeStyle = "#fff"; g.setLineDash([lw * 2, lw * 2]); g.strokeRect(o.x, o.y, o.w, o.h); g.setLineDash([]); }
      else if (o.k === "box") { g.beginPath(); g.roundRect(o.x, o.y, o.w, o.h, 6); g.stroke(); }
      else if (o.k === "arrow") { const x2 = o.x + o.w, y2 = o.y + o.h, a = Math.atan2(o.h, o.w), L = lw * 5;
        g.lineWidth = lw * 1.3; g.beginPath(); g.moveTo(o.x, o.y); g.lineTo(x2, y2); g.stroke();
        g.beginPath(); g.moveTo(x2, y2); g.lineTo(x2 - L * Math.cos(a - .45), y2 - L * Math.sin(a - .45)); g.lineTo(x2 - L * Math.cos(a + .45), y2 - L * Math.sin(a + .45)); g.fill(); }
      else if (o.k === "text") { g.font = `700 ${o.s}px Inter, Arial`; g.textBaseline = "top"; g.fillStyle = "#000"; g.fillText(o.t, o.x + 2, o.y + 2); g.fillStyle = o.c; g.fillText(o.t, o.x, o.y); }
      else if (o.k === "crop") { g.fillStyle = "rgba(0,0,0,.5)"; g.fillRect(0, 0, cv.width, cv.height); g.clearRect(o.x, o.y, o.w, o.h); g.strokeStyle = "#fff"; g.strokeRect(o.x, o.y, o.w, o.h); }
    }
  }
  let start = null, cur = null;
  const pos = (e) => { const b = cv.getBoundingClientRect(); return [(e.clientX - b.left) * cv.width / b.width, (e.clientY - b.top) * cv.height / b.height]; };
  cv.addEventListener("pointerdown", (e) => {
    const [x, y] = pos(e);
    if (C.tool === "text") {
      const t = window.prompt("Texte :"); if (t) { C.ops.push({k: "text", x, y, s: Math.round(cv.width / 45), t, c: C.color}); draw(); } return;
    }
    if (C.tool === "crop") C.ops = C.ops.filter((o) => o.k !== "crop");
    start = [x, y]; cur = {k: C.tool, x, y, w: 0, h: 0, c: C.color}; C.ops.push(cur); cv.setPointerCapture(e.pointerId);
  });
  cv.addEventListener("pointermove", (e) => { if (!cur) return; const [x, y] = pos(e); cur.w = x - start[0]; cur.h = y - start[1]; draw(); });
  cv.addEventListener("pointerup", () => {
    if (cur && cur.k !== "arrow") { if (cur.w < 0) { cur.x += cur.w; cur.w = -cur.w; } if (cur.h < 0) { cur.y += cur.h; cur.h = -cur.h; } }
    if (cur && Math.abs(cur.w) + Math.abs(cur.h) < 6) C.ops.pop();
    cur = null; draw();
  });
  return {};
};

/* ---------------------------------------------------------------- mots de passe */
PAGES.vault = (root) => {
  setAccent("utils");
  const dot = el("div", {class: "ticon", style: "background:" + famColor("utils")}); dot.appendChild(icon("library", 22));
  root.appendChild(el("div", {class: "head"}, el("div", {class: "row", style: "gap:14px"}, dot,
    el("div", null, el("h1", {text: "Mots de passe"}), el("p", {class: "sub", text: "Tous tes mots de passe dans un coffre chiffré, ouvert par un code principal."}))),
    btn("Utilitaires", {cls: "sm ghost", icon: "back"}, () => go("fam:utils"))));
  const body = el("div"); root.appendChild(body);
  let mode = "?";

  async function render() {
    const st = await call("vault_status");
    body.textContent = "";
    if (!st) return;
    if (!st.exists) { mode = "create"; return renderCreate(); }
    if (st.locked) { mode = "locked"; return renderUnlock(); }
    mode = "open"; return renderList();
  }

  // ---- premier lancement : créer le coffre
  function renderCreate() {
    const p1 = el("input", {class: "input", type: "password", placeholder: "Choisis ton code principal", autocomplete: "off"});
    const p2 = el("input", {class: "input", type: "password", placeholder: "Encore une fois", autocomplete: "off"});
    const msg = el("p", {class: "small", style: "margin:0;color:var(--bad)"});
    const create = btn("Créer mon coffre", {cls: "primary", icon: "check"}, async () => {
      if (p1.value.length < 6) { msg.textContent = "Au moins 6 caractères (une phrase, c'est l'idéal)."; return; }
      if (p1.value !== p2.value) { msg.textContent = "Les deux codes ne sont pas identiques."; return; }
      const r = await call("vault_create", p1.value);
      if (r && r.ok) { toast("Coffre créé. Note bien ton code principal !"); render(); }
      else msg.textContent = (r && r.error) || "Impossible de créer le coffre.";
    });
    p2.addEventListener("keydown", (e) => { if (e.key === "Enter") create.click(); });
    body.appendChild(el("div", {class: "card col", style: "gap:14px;max-width:480px"},
      el("h2", {text: "Crée ton coffre"}),
      el("p", {class: "muted", style: "margin:0", text: "Le code principal ouvre tous tes mots de passe. Il n'est enregistré nulle part : si tu l'oublies, le coffre est définitivement illisible. Choisis-en un solide et retiens-le bien."}),
      field("Code principal", p1), field("Confirmer", p2), msg, el("div", {class: "row"}, create)));
  }

  // ---- coffre fermé : saisir le code
  function renderUnlock() {
    const pw = el("input", {class: "input", type: "password", placeholder: "Ton code principal", autocomplete: "off", style: "max-width:320px"});
    const msg = el("p", {class: "small", style: "margin:0;color:var(--bad)"});
    const openB = btn("Ouvrir", {cls: "primary", icon: "check"}, async () => {
      openB.disabled = true; const r = await call("vault_unlock", pw.value); openB.disabled = false;
      if (r && r.ok) render(); else { msg.textContent = (r && r.error) || "Code incorrect."; pw.select(); }
    });
    pw.addEventListener("keydown", (e) => { if (e.key === "Enter") openB.click(); });
    body.appendChild(el("div", {class: "card col", style: "gap:14px;max-width:460px"},
      el("div", {class: "row", style: "gap:10px"}, icon("library", 22), el("h2", {text: "Coffre verrouillé"})),
      field("Code principal", pw), msg, el("div", {class: "row"}, openB)));
    setTimeout(() => pw.focus(), 50);
  }

  // ---- coffre ouvert : liste + recherche
  function renderList() {
    const search = el("input", {class: "input", placeholder: "Rechercher…", style: "max-width:260px"});
    const listBox = el("div", {class: "pw-list"});
    const addB = btn("Ajouter", {cls: "primary sm", icon: "plus"}, () => openEntry(null));
    const lockB = btn("Verrouiller", {cls: "sm", icon: "stopped"}, async () => { await call("vault_lock"); render(); });
    const moreB = btn("", {cls: "sm iconbtn ghost", icon: "chip", title: "Importer, changer le code"}, (e) => openMenu(e));
    async function load() {
      const r = await call("vault_list", search.value);
      listBox.textContent = "";
      const items = (r && r.entries) || [];
      if (!items.length) { listBox.appendChild(el("div", {class: "empty", text: search.value ? "Aucun résultat." : "Aucun mot de passe. Clique sur « Ajouter »."})); return; }
      for (const e of items) listBox.appendChild(rowFor(e, load));
    }
    let t = null; search.addEventListener("input", () => { clearTimeout(t); t = setTimeout(load, 150); });
    body.appendChild(el("div", {class: "col", style: "gap:16px"},
      el("div", {class: "row", style: "gap:10px;flex-wrap:wrap"}, search, el("div", {class: "spacer"}), moreB, lockB, addB),
      el("div", {class: "card", style: "padding:8px"}, listBox)));
    load();
    body._reload = load;
  }

  function rowFor(e, reload) {
    const ic = el("div", {class: "pw-ic"}, (e.title || "?").trim().charAt(0).toUpperCase());
    const sub = [e.username, e.url].filter(Boolean).join("  ·  ");
    const copyPw = btn("", {cls: "sm iconbtn ghost", icon: "copy", title: "Copier le mot de passe"}, async (ev) => {
      ev.stopPropagation();
      if (await call("vault_copy", e.id)) toast("Mot de passe copié — effacé du presse-papiers dans 30 s.");
      else toast("Copie impossible.", true);
    });
    const row = el("div", {class: "pw-row"}, ic,
      el("div", {class: "grow", style: "min-width:0"}, el("b", {text: e.title}), el("span", {class: "muted small", text: sub, style: "display:block;overflow:hidden;text-overflow:ellipsis"})),
      copyPw);
    row.addEventListener("click", () => openEntry(e.id));
    return row;
  }

  // ---- fiche : ajouter / modifier
  async function openEntry(id) {
    const e = id ? (await call("vault_get", id)) || {} : {};
    const title = el("input", {class: "input", value: e.title || "", placeholder: "ex. Gmail, volyma.fr"});
    const user = el("input", {class: "input", value: e.username || "", placeholder: "identifiant ou e-mail", autocomplete: "off"});
    const pass = el("input", {class: "input", type: "password", value: e.password || "", autocomplete: "off"});
    const url = el("input", {class: "input", value: e.url || "", placeholder: "https://…"});
    const notes = el("textarea", {class: "input", rows: 3, style: "height:auto;padding:12px 14px;resize:vertical"}); notes.value = e.notes || "";
    const meter = el("div", {class: "pw-meter"}); const meterFill = el("i"); meter.appendChild(meterFill);
    const showB = btn("", {cls: "sm iconbtn ghost", icon: "eye", title: "Afficher"}, () => { pass.type = pass.type === "password" ? "text" : "password"; });
    const genB = btn("Générer", {cls: "sm", icon: "spark"}, () => openGen((v) => { pass.value = v; pass.type = "text"; updMeter(); }));
    async function updMeter() {
      const s = await call("vault_strength", pass.value);
      meterFill.style.width = ((s || 0) * 25) + "%";
      meterFill.style.background = ["#e5484d", "#f5a524", "#f5a524", "#3fb950", "#2ea043"][s || 0];
    }
    pass.addEventListener("input", updMeter); updMeter();
    const err = el("p", {class: "small", style: "margin:0;color:var(--bad)"});
    const saveB = btn("Enregistrer", {cls: "primary", icon: "check"}, async () => {
      const r = await call("vault_save", {id: id || "", title: title.value, username: user.value, password: pass.value, url: url.value, notes: notes.value});
      if (r && r.ok) { toast("Enregistré."); render(); }
      else err.textContent = (r && r.error) || "Impossible d'enregistrer.";
    });
    const cancelB = btn("Retour", {cls: "sm ghost", icon: "back"}, render);
    const delB = id ? btn("Supprimer", {cls: "sm danger", icon: "trash"}, async () => {
      if (!confirmBox(`Supprimer « ${e.title} » ? C'est définitif.`)) return;
      await call("vault_delete", id); toast("Supprimé."); render();
    }) : null;
    body.textContent = "";
    body.appendChild(el("div", {class: "card col", style: "gap:14px;max-width:560px"},
      el("div", {class: "row"}, el("h2", {text: id ? "Modifier" : "Nouvelle entrée"}), el("div", {class: "spacer"}), cancelB),
      field("Nom", title), field("Identifiant", user),
      field("Mot de passe", el("div", {class: "col", style: "gap:8px"}, el("div", {class: "row", style: "gap:6px"}, pass, showB, genB), meter)),
      field("Site (facultatif)", url), field("Notes (facultatif)", notes),
      err, el("div", {class: "row"}, saveB, delB)));
    setTimeout(() => title.focus(), 50);
  }

  // ---- générateur
  function openGen(onpick) {
    const len = el("input", {type: "range", min: "8", max: "40", value: "20", class: "pw-range"});
    const lenV = el("b", {text: "20"});
    const up = el("input", {type: "checkbox", checked: true}), dg = el("input", {type: "checkbox", checked: true}), sy = el("input", {type: "checkbox", checked: true});
    const out = el("input", {class: "input", readonly: true, style: "font-family:monospace"});
    async function gen() { out.value = await call("vault_generate", Number(len.value), up.checked, dg.checked, sy.checked); }
    len.addEventListener("input", () => { lenV.textContent = len.value; gen(); });
    for (const c of [up, dg, sy]) c.addEventListener("change", gen);
    const ck = (box, lab) => el("label", {class: "pw-ck"}, box, el("span", {text: lab}));
    const useB = btn("Utiliser", {cls: "primary", icon: "check"}, () => { onpick(out.value); ov.remove(); });
    const card = el("div", {class: "card col", style: "gap:14px;max-width:460px;margin:60px auto", onclick: (e) => e.stopPropagation()},
      el("h2", {text: "Générer un mot de passe"}), out,
      el("div", {class: "row", style: "gap:10px"}, el("span", {class: "muted small", text: "Longueur"}), len, lenV),
      el("div", {class: "row", style: "gap:16px;flex-wrap:wrap"}, ck(up, "MAJUSCULES"), ck(dg, "chiffres"), ck(sy, "symboles")),
      el("div", {class: "row"}, useB, btn("Annuler", {cls: "ghost"}, () => ov.remove())));
    const ov = el("div", {class: "pw-ov", onclick: () => ov.remove()}, card);
    document.body.appendChild(ov); gen();
  }

  // ---- menu : importer, changer le code
  function openMenu() {
    const importB = btn("Importer (Firefox, Chrome…)", {cls: "", icon: "download"}, async () => {
      ov.remove();
      const p = await call("vault_pick_import"); if (!p) return;
      const r = await call("vault_import", p);
      if (r && r.ok) { toast(`${r.added} mot(s) de passe importé(s).`); render(); }
      else toast((r && r.error) || "Import impossible.", true);
    });
    const changeB = btn("Changer le code principal", {cls: "", icon: "chip"}, () => { ov.remove(); openChange(); });
    const card = el("div", {class: "card col", style: "gap:10px;max-width:420px;margin:80px auto", onclick: (e) => e.stopPropagation()},
      el("h2", {text: "Options du coffre"}),
      el("p", {class: "muted small", style: "margin:0", text: "Importe un export CSV de ton navigateur (Firefox : Paramètres → Mots de passe → Exporter)."}),
      importB, changeB, el("div", {class: "row"}, btn("Fermer", {cls: "ghost"}, () => ov.remove())));
    const ov = el("div", {class: "pw-ov", onclick: () => ov.remove()}, card);
    document.body.appendChild(ov);
  }

  function openChange() {
    const o1 = el("input", {class: "input", type: "password", placeholder: "Code actuel", autocomplete: "off"});
    const n1 = el("input", {class: "input", type: "password", placeholder: "Nouveau code", autocomplete: "off"});
    const err = el("p", {class: "small", style: "margin:0;color:var(--bad)"});
    const okB = btn("Changer", {cls: "primary", icon: "check"}, async () => {
      const r = await call("vault_change", o1.value, n1.value);
      if (r && r.ok) { toast("Code principal changé."); ov.remove(); }
      else err.textContent = (r && r.error) || "Impossible.";
    });
    const card = el("div", {class: "card col", style: "gap:12px;max-width:420px;margin:80px auto", onclick: (e) => e.stopPropagation()},
      el("h2", {text: "Changer le code principal"}), field("Code actuel", o1), field("Nouveau code", n1), err,
      el("div", {class: "row"}, okB, btn("Annuler", {cls: "ghost"}, () => ov.remove())));
    const ov = el("div", {class: "pw-ov", onclick: () => ov.remove()}, card);
    document.body.appendChild(ov);
  }

  render();
  return {update: (s) => { if (mode === "open" && s.vault && s.vault.locked) render(); }};
};

/* ---------------------------------------------------------------- pipette */
PAGES.picker = (root) => {
  setAccent("utils");
  const K = SAVED.picker || (SAVED.picker = {list: []});
  const dot = el("div", {class: "ticon", style: "background:" + famColor("utils")}); dot.appendChild(icon("eye", 22));
  root.appendChild(el("div", {class: "head"}, el("div", {class: "row", style: "gap:14px"}, dot,
    el("div", null, el("h1", {text: "Pipette"}), el("p", {class: "sub", text: "Prends une couleur n'importe où sur ton écran : HEX, RGB, HSL et CMJN pour l'impression."}))),
    btn("Utilitaires", {cls: "sm ghost", icon: "back"}, () => go("fam:utils"))));
  const img = el("img", {class: "cap-img", draggable: "false", style: "cursor:crosshair"});
  const lens = el("div", {class: "lens hidden"});
  const stage = el("div", {class: "cap-stage hidden"}, img, lens);
  const res = el("div", {class: "col", style: "gap:10px"});
  const shot = btn("Capturer l'écran", {cls: "primary", icon: "eye"}, async () => {
    const r = await call("screen_capture"); if (!r || r.error) return toast((r && r.error) || "Capture impossible", true);
    K.w = r.w; K.h = r.h; img.src = r.src; stage.classList.remove("hidden");
  });
  root.append(el("div", {class: "row"}, shot, el("span", {class: "muted small", text: "Puis clique sur la couleur voulue. La loupe aide à viser."})),
    el("div", {class: "grid2", style: "grid-template-columns:minmax(0,1.6fr) minmax(0,1fr)"}, stage, el("div", {class: "card col", style: "align-self:start"}, el("h2", {text: "Couleurs"}), res)));
  const xy = (e) => { const b = img.getBoundingClientRect(); return [(e.clientX - b.left) / b.width * K.w, (e.clientY - b.top) / b.height * K.h, e.clientX - b.left, e.clientY - b.top]; };
  img.addEventListener("mousemove", (e) => {
    const [, , px, py] = xy(e), z = 8;
    lens.classList.remove("hidden"); lens.style.left = px + 18 + "px"; lens.style.top = py + 18 + "px";
    lens.style.backgroundImage = `url(${img.src})`; lens.style.backgroundSize = `${img.width * z}px ${img.height * z}px`;
    lens.style.backgroundPosition = `${-px * z + 60}px ${-py * z + 60}px`;
  });
  img.addEventListener("mouseleave", () => lens.classList.add("hidden"));
  img.addEventListener("click", async (e) => {
    const [x, y] = xy(e); const c = await call("color_at", x, y); if (!c) return;
    K.list.unshift(c); K.list = K.list.slice(0, 12); draw(); call("clipboard_copy", c.hex); toast(`${c.hex} copié`);
  });
  function draw() {
    res.textContent = "";
    if (!K.list.length) res.appendChild(el("p", {class: "muted", text: "Aucune couleur pour l'instant."}));
    for (const c of K.list) {
      const sw = el("div", {class: "swatch", style: "background:" + c.hex});
      const line = (k, v) => { const b = el("button", {class: "chip", type: "button", title: "Copier"}, el("span", {class: "muted", text: k}), el("b", {text: v})); b.addEventListener("click", () => { call("clipboard_copy", v); toast(v + " copié"); }); return b; };
      res.appendChild(el("div", {class: "row", style: "gap:12px;align-items:flex-start"}, sw, el("div", {class: "row", style: "gap:6px"},
        line("HEX", c.hex), line("RGB", c.rgb), line("HSL", c.hsl), line("CMJN", c.cmjn))));
    }
  }
  draw();
  return {};
};

/* ---------------------------------------------------------------- enregistrement de l'écran */
PAGES.record = (root) => {
  setAccent("video");
  const R = SAVED.rec || (SAVED.rec = {fps: "30", mic: "", hide: true});
  const dot = el("div", {class: "ticon", style: "background:" + famColor("video")}); dot.appendChild(icon("video", 22));
  root.appendChild(el("div", {class: "head"}, el("div", {class: "row", style: "gap:14px"}, dot,
    el("div", null, el("h1", {text: "Enregistrer l'écran"}), el("p", {class: "sub", text: "Filme ton écran, avec ou sans ta voix. La vidéo va dans Vidéos › Moby."}))),
    btn("Vidéo", {cls: "sm ghost", icon: "back"}, () => go("fam:video"))));
  const micBox = el("div");
  call("rec_mics").then((m) => { micBox.appendChild(select([["", "Sans son"]].concat((m || []).map((x) => [x, x])), R.mic, (v) => { R.mic = v; })); });
  const big = el("button", {class: "recbtn", type: "button"}, el("i"), el("b", {text: "Démarrer"}));
  const timer = el("div", {class: "rectime", text: "00:00"});
  const last = el("div", {class: "col"});
  big.addEventListener("click", async () => {
    if (ST && ST.rec.on) {
      const r = await call("rec_stop");
      if (r && r.ok) { last.textContent = ""; last.appendChild(el("div", {class: "result"}, el("b", {text: r.name}),
        el("div", {class: "row"}, btn("Afficher", {cls: "sm", icon: "folder"}, () => call("reveal", r.path)),
          btn("Supprimer", {cls: "sm ghost", icon: "trash"}, async () => {
            if (!confirmBox("Supprimer cet enregistrement ? La vidéo est effacée.")) return;
            if (await call("rec_delete", r.path)) { last.textContent = ""; toast("Enregistrement supprimé."); } else toast("Suppression impossible.", true);
          })))); }
      else toast((r && r.text) || "Erreur", true);
    } else {
      const r = await call("rec_start", R.fps, R.mic, R.hide); if (!r || !r.ok) toast((r && r.text) || "Démarrage impossible", true);
    }
    poll();
  });
  root.appendChild(el("div", {class: "grid2"}, el("div", {class: "card col", style: "gap:16px"}, field("Images par seconde", seg([["15", "15"], ["30", "30"], ["60", "60"]], R.fps, (v) => { R.fps = v; })),
    field("Micro", micBox), toggle("Cacher Moby pendant l'enregistrement", R.hide, (v) => { R.hide = v; })),
    el("div", {class: "card col", style: "align-items:center;justify-content:center;gap:14px"}, big, timer, last)));
  return {update: (st) => {
    const on = st.rec.on; big.classList.toggle("on", on); big.lastChild.textContent = on ? "Arrêter" : "Démarrer";
    const s = st.rec.secs; timer.textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
    if (st.rec.error && st.rec.error !== R.err) { R.err = st.rec.error; toast(st.rec.error, true); }
  }};
};

/* ---------------------------------------------------------------- dossiers surveillés */
PAGES.watch = (root) => {
  setAccent("utils");
  const dot = el("div", {class: "ticon", style: "background:" + famColor("utils")}); dot.appendChild(icon("folder", 22));
  root.appendChild(el("div", {class: "head"}, el("div", {class: "row", style: "gap:14px"}, dot,
    el("div", null, el("h1", {text: "Dossiers surveillés"}), el("p", {class: "sub", text: "Tout fichier qui arrive dans le dossier passe tout seul dans l'outil choisi, avec tes réglages."}))),
    btn("Utilitaires", {cls: "sm ghost", icon: "back"}, () => go("fam:utils"))));
  const list = el("div", {class: "list"});
  root.append(el("div", {class: "card col"}, el("p", {class: "muted", style: "margin:0",
    text: "Pour en ajouter un : ouvre un outil (compresser une image, normaliser le son, détourer…), règle-le, puis clique sur « Surveiller un dossier ». Les résultats vont dans un sous-dossier « Moby »."}), list));
  async function load() {
    const w = await call("watch_list"); list.textContent = "";
    if (!w || !w.length) list.appendChild(el("div", {class: "empty", text: "Aucun dossier surveillé."}));
    (w || []).forEach((x, i) => {
      const b = el("div", {class: "badge", style: "background:" + famColor(x.family)}); b.appendChild(icon("folder", 16));
      list.appendChild(el("div", {class: "li"}, b, el("div", {class: "grow"}, el("b", {text: x.folder}), el("span", {text: "→ " + x.name + (x.exists ? "" : " · dossier introuvable")})),
        btn("Ouvrir l'outil", {cls: "sm"}, () => go("tool:" + x.tool)), btn("", {cls: "sm iconbtn danger", icon: "trash", title: "Arrêter de surveiller"}, async () => { await call("watch_remove", i); load(); })));
    });
  }
  load();
  return {};
};

/* ---------------------------------------------------------------- sons : un seul lecteur à la fois */
const PLAYER = {a: null, b: null};
function stopSound() {
  if (PLAYER.a) { PLAYER.a.pause(); PLAYER.a = null; }
  if (PLAYER.b) { playIcon(PLAYER.b, false); PLAYER.b = null; }
}
function playIcon(b, on) { const s = b.querySelector("svg"); if (s) b.replaceChild(icon(on ? "stopsq" : "resume", 15), s); }
function playBtn(url, label, cls) {
  const b = btn(label || "", {cls: "sm " + (label ? "" : "iconbtn ") + (cls || ""), icon: "resume", size: 15, title: "Écouter"}, (e) => {
    e.stopPropagation();
    const was = PLAYER.b === b;
    stopSound();
    if (was) return;
    const a = new Audio(typeof url === "function" ? url() : url);
    PLAYER.a = a; PLAYER.b = b; playIcon(b, true);
    a.addEventListener("ended", () => { if (PLAYER.a === a) stopSound(); });
    a.play().catch(() => { if (PLAYER.a === a) { stopSound(); toast("Lecture impossible.", true); } });
  });
  return b;
}
const clock = (s) => { s = Math.max(0, Math.floor(s || 0)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };

/* ---- comparer avant / après / référence, au même volume, sans coupure */
function listenCard(L) {
  stopSound();
  const A = L.tracks.map((t) => { const a = new Audio(t.url); a.preload = "auto"; return a; });
  let cur = Math.min(1, A.length - 1), on = false, raf = 0;
  const bar = el("input", {type: "range", min: 0, max: 1000, value: 0, class: "seek", "aria-label": "Position"});
  const time = el("span", {class: "muted small", style: "min-width:88px;text-align:right;font-variant-numeric:tabular-nums"});
  const play = btn("", {cls: "primary iconbtn", icon: "resume", title: "Lecture"}, () => on ? pause() : start());
  const tabs = seg(L.tracks.map((t, i) => [i, t.label]), cur, (i) => {
    i = Number(i);
    const same = i < L.sync && cur < L.sync;
    if (!same && on) A[cur].pause();
    if (same) A[i].currentTime = A[cur].currentTime;
    cur = i; vol(); if (on) start(); else tick();
  });
  function vol() { A.forEach((a, i) => { a.volume = i === cur ? 1 : 0; }); }
  function start() {
    stopSound(); on = true; vol();
    A.forEach((a, i) => { if (i === cur || (i < L.sync && cur < L.sync)) { if (i !== cur) a.currentTime = A[cur].currentTime; a.play().catch(() => {}); } else a.pause(); });
    playIcon(play, true); cancelAnimationFrame(raf); loop();
  }
  function pause() { on = false; A.forEach((a) => a.pause()); playIcon(play, false); }
  function tick() { const a = A[cur], d = a.duration || 0; if (d) { bar.value = 1000 * a.currentTime / d; bar.style.setProperty("--p", bar.value / 10 + "%"); } time.textContent = clock(a.currentTime) + " / " + clock(d); if (on && a.ended) pause(); }
  function loop() { tick(); if (!document.body.contains(bar)) return pause(); if (on) raf = requestAnimationFrame(loop); }
  bar.addEventListener("input", () => { const a = A[cur], t = bar.value / 1000 * (a.duration || 0); A.forEach((x, i) => { if (i === cur || (i < L.sync && cur < L.sync)) x.currentTime = t; }); tick(); });
  A.forEach((a) => a.addEventListener("loadedmetadata", tick));
  const box = el("div", {class: "col listen", style: "gap:12px"}, el("div", {class: "tbl-t", text: "Écouter et comparer (même volume partout)"}), tabs,
    el("div", {class: "row", style: "flex-wrap:nowrap"}, play, bar, time));
  if (L.curves.length) box.appendChild(curvesEl(L));
  return box;
}
function curvesEl(L) {
  const W = 640, H = 190, l = 30, b = 20, x0 = Math.log(25), x1 = Math.log(18000);
  const X = (f) => l + (Math.log(f) - x0) / (x1 - x0) * (W - l - 6), lo = -36, hi = 18, Y = (v) => 8 + (hi - Math.max(lo, Math.min(hi, v))) / (hi - lo) * (H - b - 8);
  const s = svgEl("svg", {viewBox: `0 0 ${W} ${H}`, class: "curves", role: "img", "aria-label": "Équilibre des fréquences"});
  for (const [f, t] of [[50, "50"], [100, "100"], [250, "250"], [500, "500"], [1000, "1k"], [2500, "2,5k"], [5000, "5k"], [10000, "10k"]]) {
    s.appendChild(svgEl("line", {x1: X(f), x2: X(f), y1: 8, y2: H - b, class: "grid"}));
    const g = svgEl("text", {x: X(f), y: H - 6, "text-anchor": "middle"}); g.textContent = t; s.appendChild(g);
  }
  for (const v of [-30, -15, 0, 15]) { s.appendChild(svgEl("line", {x1: l, x2: W - 6, y1: Y(v), y2: Y(v), class: "grid"})); const g = svgEl("text", {x: l - 5, y: Y(v) + 3, "text-anchor": "end"}); g.textContent = v; s.appendChild(g); }
  const cls = ["c-a", "c-b", "c-r"], leg = el("div", {class: "row small", style: "gap:16px"});
  [0, 2, 1].forEach((i) => {
    const c = L.curves[i]; if (!c) return;
    s.appendChild(svgEl("path", {class: "cv " + cls[i], d: L.freqs.map((f, k) => f < 25 || f > 18000 ? "" : `${X(f).toFixed(1)},${Y(c.v[k]).toFixed(1)}`).filter(Boolean).map((p, k) => (k ? "L" : "M") + p).join("")}));
  });
  L.curves.forEach((c, i) => leg.appendChild(el("span", {class: "lg " + cls[i]}, el("i"), c.label)));
  return el("div", {class: "col", style: "gap:6px"}, el("div", {class: "tbl-t", text: "Équilibre des fréquences (dB)"}), s, leg);
}

/* ---- curseur de réglage */
function rangeField(f, v, onchange) {
  const out = el("output", {text: String(v).replace(".", ",")});
  const inp = el("input", {type: "range", min: f.min, max: f.max, step: f.step || 1, value: v, "aria-label": f.label});
  const fill = () => inp.style.setProperty("--p", 100 * (inp.value - f.min) / (f.max - f.min) + "%"); fill();
  inp.addEventListener("input", () => { fill(); out.textContent = inp.value.replace(".", ","); onchange(Number(inp.value)); });
  return el("div", {class: "col", style: "gap:2px"}, el("div", {class: "slider"}, el("label", {text: f.label}), out, inp), f.hint ? el("span", {class: "muted small", text: f.hint}) : null);
}

/* ---- prise de voix au micro */
function recorder(onDone, text) {
  let on = false, t = null, mic = SAVED.mic || "";
  const lv = el("div", {class: "vu"}, el("i")), secs = el("b", {text: "0:00", style: "font-variant-numeric:tabular-nums"});
  const mics = el("div"), box = el("div", {class: "col", style: "gap:12px"});
  const b = btn("Enregistrer", {cls: "primary", icon: "mic"}, async () => {
    if (!on) {
      stopSound(); b.disabled = true;
      const r = await call("voice_rec", "start", mic); b.disabled = false;
      if (!r || !r.ok) return toast((r && r.text) || "Micro indisponible.", true);
      on = true; box.classList.add("recon"); b.lastChild.textContent = "Arrêter"; b.classList.add("recbtn");
      t = setInterval(async () => { const s = await call("voice_rec", "level"); if (!on || !s) return; lv.firstChild.style.width = Math.round(s.level * 100) + "%"; secs.textContent = clock(s.secs); }, 120);
    } else {
      reset(); const r = await call("voice_rec", "stop");
      if (r && r.ok) onDone(r); else toast((r && r.text) || "Rien n'a été enregistré.", true);
    }
  });
  function reset() { on = false; clearInterval(t); box.classList.remove("recon"); b.lastChild.textContent = "Enregistrer"; b.classList.remove("recbtn"); lv.firstChild.style.width = "0"; }
  box.leave = () => { if (on) { reset(); call("voice_rec", "cancel"); } };
  call("voice_mics").then((m) => { if (m && m.length) { if (!m.includes(mic)) mic = m[0]; mics.appendChild(select(m.map((x) => [x, x]), mic, (v) => { mic = SAVED.mic = v; })); } else mics.appendChild(el("span", {class: "muted", text: "Aucun micro trouvé."})); });
  if (text) box.appendChild(el("div", {class: "readme"}, el("span", {class: "muted small", text: "À lire à voix haute, en y mettant de l'intention (ou dis ce que tu veux) :"}),
    el("p", {text, style: text.includes("\n") ? "white-space:pre-line;max-height:260px;overflow:auto" : ""})));
  box.append(field("Micro", mics), el("div", {class: "row", style: "flex-wrap:nowrap"}, b, lv, secs));
  return box;
}

/* ---- choix d'une voix (cartes) */
function voicePicker(get, set, after) {
  const box = el("div", {class: "col", style: "gap:8px"});
  box.load = async () => {
    const vs = await call("voice_list") || [];
    box.textContent = "";
    if (vs.length && !vs.some((v) => v.id === get())) set(vs[0].id);
    for (const v of vs) {
      const c = el("div", {class: "vcard" + (v.id === get() ? " on" : ""), tabindex: "0", role: "radio", "aria-checked": v.id === get() ? "true" : "false"}, playBtn(v.url),
        el("div", {class: "grow"}, el("b", {text: v.name}), el("span", {text: v.kind === "clone" ? "Voix clonée" + (v.info ? " · " + v.info : "") : v.desc || "Voix créée"})));
      const pick = () => { set(v.id); for (const x of box.querySelectorAll(".vcard")) x.classList.toggle("on", x === c); if (after) after(); };
      c.addEventListener("click", pick); c.addEventListener("keydown", (e) => { if (e.key === "Enter") pick(); });
      box.appendChild(c);
    }
    if (!vs.length) box.appendChild(el("p", {class: "muted", style: "margin:0", text: "Tu n'as pas encore de voix : crée la première, c'est l'affaire d'une minute."}));
    box.appendChild(el("div", {class: "row"}, btn(vs.length ? "Nouvelle voix" : "Créer ma première voix", {cls: vs.length ? "sm" : "primary", icon: "plus"}, () => go("voices"))));
  };
  box.load();
  return box;
}

/* ---------------------------------------------------------------- Voix off */
function pageHead(fam, title, sub, ic, right) {
  const dot = el("div", {class: "ticon", style: "background:" + famColor(fam)}); dot.appendChild(icon(ic, 22));
  return el("div", {class: "head"}, el("div", {class: "row", style: "gap:14px"}, dot, el("div", null, el("h1", {text: title}), el("p", {class: "sub", text: sub}))), right);
}
PAGES.voice = (root) => {
  const T = TOOL.voice_over, V = BOOT.voice;
  const S = SAVED.voice || (SAVED.voice = {opts: Object.assign({}, (BOOT.tool_last || {}).voice_over || {}), job: null, shown: null});
  for (const f of T.fields) if (!(f.key in S.opts)) S.opts[f.key] = f.default;
  let rt = null;
  const remember = () => { clearTimeout(rt); rt = setTimeout(() => call("tool_remember", "voice_over", S.opts), 900); };
  root.appendChild(pageHead("audio", "Voix off IA", "Écris, choisis une voix, ajoute les émotions dans le texte. Tout se passe sur ton ordinateur.", "mic", btn("Audio", {cls: "sm ghost", icon: "back"}, () => go("fam:audio"))));
  const needs = needsBanner("voice_over"); root.appendChild(needs);
  const ta = el("textarea", {class: "input script", rows: 13, placeholder: "Écris ou colle ton texte ici.\n\n[sérieux] Il est trois heures du matin.\n[chuchoté] Et quelqu'un vient d'ouvrir la porte… [pause 1s]\n[joyeux] C'était le chat ! [rire]"});
  ta.value = S.opts.text || "";
  const count = el("span", {class: "muted small"});
  const stat = () => {
    const n = ta.value.replace(/\[[^\]]*\]/g, "").trim().length, s = Math.round(n / 14.5);
    count.textContent = n ? `${n} caractères · environ ${s < 60 ? s + " s" : Math.floor(s / 60) + " min " + String(s % 60).padStart(2, "0")} de voix` : "Les tons s'appliquent jusqu'au ton suivant.";
  };
  ta.addEventListener("input", () => { S.opts.text = ta.value; stat(); remember(); }); stat();
  const insert = (w) => {
    const a = ta.selectionStart, b = ta.selectionEnd, v = ta.value, pre = v.slice(0, a), post = v.slice(b);
    const t = (pre && !/\s$/.test(pre) ? " " : "") + `[${w}]` + (/^\s/.test(post) ? "" : " ");
    ta.value = pre + t + v.slice(a, b) + post; ta.focus(); ta.selectionStart = ta.selectionEnd = (pre + t).length; ta.dispatchEvent(new Event("input"));
  };
  const chips = (list, cls) => el("div", {class: "chips"}, list.map((w) => { const c = el("button", {type: "button", class: "chip " + cls, text: w}); c.addEventListener("click", () => insert(w)); return c; }));
  const left = el("div", {class: "card col", style: "gap:14px;align-self:start"}, el("div", {class: "row"}, el("h2", {text: "Texte"}), el("div", {class: "spacer"}), count), ta,
    el("div", {class: "col", style: "gap:6px"}, el("div", {class: "label", text: "Ton (clique pour l'insérer)"}), chips(V.emotions, "emo"),
      el("span", {class: "muted small", text: "Tu peux aussi écrire le tien entre crochets : [ton : désabusé, un peu moqueur]"})),
    el("div", {class: "col", style: "gap:6px"}, el("div", {class: "label", text: "Bruits et pauses"}), chips([...V.sounds, "pause 1s"], "snd")));
  const form = optsForm(T.fields.filter((f) => !["text", "voice", "name"].includes(f.key)), S.opts, remember);
  form.addEventListener("input", remember);
  const name = el("input", {class: "input", placeholder: "Facultatif", value: S.opts.name || ""}); name.addEventListener("input", () => { S.opts.name = name.value; });
  const dirT = el("span", {class: "grow", style: "font-weight:600;word-break:break-all", text: S.opts._dir || "Dossier « Voix off » dans tes téléchargements"});
  const jobBox = el("div", {class: "tasks"});
  const goB = btn("Générer la voix off", {cls: "primary", icon: "mic"}, async () => {
    if (!ta.value.trim()) return toast("Écris d'abord le texte à lire.", true);
    if (!S.opts.voice) return toast("Choisis d'abord une voix.", true);
    goB.disabled = true; const r = await call("tool_start", "voice_over", [], S.opts); goB.disabled = false;
    if (r && r.ok) { S.job = r.job; S.shown = null; stopSound(); poll(); } else if (r) toast(r.text, true);
  });
  const more = el("details", {class: "more"}, el("summary", {text: "Réglages"}), el("div", {class: "col", style: "gap:16px;padding-top:14px"}, form, field("Nom du fichier", name),
    field("Dossier de sortie", el("div", {class: "row"}, dirT, btn("Choisir…", {cls: "sm", icon: "folder"}, async () => { const d = await call("tool_pick_field", "voice_over", "_dir"); if (d) { S.opts._dir = d; dirT.textContent = d; } })))));
  const right = el("div", {class: "card col", style: "gap:18px;align-self:start"}, el("h2", {text: "Voix"}), voicePicker(() => S.opts.voice, (v) => { S.opts.voice = v; remember(); }), more, el("div", {class: "row"}, goB), jobBox);
  root.appendChild(el("div", {class: "grid2 toolgrid"}, left, right));
  const res = el("div"); root.appendChild(res);
  async function show(jid) {
    const r = await call("voice_speech", jid);
    res.textContent = "";
    if (!r) return;
    const list = el("div", {class: "col", style: "gap:4px"});
    r.parts.forEach((p, i) => {
      const inp = el("textarea", {class: "input line", rows: 1}); inp.value = p.text;
      const fit = () => { inp.style.height = "auto"; inp.style.height = Math.max(40, inp.scrollHeight + 3) + "px"; };
      inp.addEventListener("input", fit); setTimeout(fit, 0);
      const known = V.emotions.includes(p.emo || "neutre");
      const emo = select([...(known ? [] : [[p.emo, p.emo]]), ...V.emotions.map((e) => [e, e])], p.emo || "neutre", () => {});
      const redo = btn("Refaire", {cls: "sm", icon: "retry", title: "Nouvelle prise de cette réplique, avec le texte et le ton affichés"}, async () => {
        redo.disabled = true; stopSound();
        const q = await call("tool_start", "voice_redo", [], {project: r.project, i, text: inp.value, emo: emo.value});
        if (q && q.ok) { S.job = q.job; S.shown = null; poll(); } else { redo.disabled = false; if (q) toast(q.text, true); }
      });
      list.appendChild(el("div", {class: "take" + (p.warn ? " warn" : "")}, playBtn(p.url), el("span", {class: "muted small tc", text: clock(p.start)}), el("div", {class: "grow"}, inp, p.warn ? el("span", {class: "small wtxt", text: p.warn}) : null), emo, redo));
    });
    res.appendChild(el("div", {class: "card col", style: "gap:14px"}, el("div", {class: "row"}, el("h2", {text: r.name}), el("div", {class: "spacer"}), playBtn(r.url, "Tout écouter", "primary"),
      btn("Afficher dans le dossier", {cls: "sm", icon: "folder"}, () => call("reveal", r.path))),
      el("p", {class: "muted", style: "margin:0", text: "Une réplique ne te plaît pas ? Change son texte ou son ton, puis « Refaire » : le fichier final est mis à jour tout seul."}), list));
  }
  if (S.job && S.shown) show(S.job);
  return {leave: stopSound, update: (st) => {
    needs.refresh();
    jobBox.textContent = "";
    for (const x of st.tasks.filter((t) => ["voice_over", "voice_redo"].includes(t.tool) && !["done", "cancelled"].includes(t.state))) jobBox.appendChild(taskRow(x));
    const cur = S.job && st.tasks.find((x) => x.job === S.job);
    if (cur && cur.state !== S.shown && ["done", "error", "cancelled"].includes(cur.state)) {
      S.shown = cur.state;
      if (cur.state === "done") { toast(cur.status); show(S.job); }
      else for (const b of res.querySelectorAll(".take button")) b.disabled = false;
    }
  }};
};

/* ---------------------------------------------------------------- Mes voix */
PAGES.voices = (root) => {
  const V = BOOT.voice, S = SAVED.voices || (SAVED.voices = {tab: "design", o: {sample: V.sample}, job: null, shown: null, clone: {name: "", clean: false, consent: false}, file: null});
  if (S.clone.learn === undefined) S.clone.learn = true;
  if (S.target === undefined) S.target = "";
  let clones = [], tgtBox = null;
  root.appendChild(pageHead("audio", "Mes voix", "Décris une voix imaginaire, ou clone la tienne. Elles restent sur ton ordinateur.", "mic", el("div", {class: "row"}, btn("Voix off", {cls: "sm", icon: "mic"}, () => go("voice")), btn("Audio", {cls: "sm ghost", icon: "back"}, () => go("fam:audio")))));
  const needs = needsBanner("voice_clone"); root.appendChild(needs);
  const list = el("div", {class: "col", style: "gap:8px"}), make = el("div", {class: "col", style: "gap:16px"}), jobBox = el("div", {class: "tasks"}), takes = el("div", {class: "col", style: "gap:10px"});
  let rec = null;
  const learnBtn = (v) => {
    const pick = async () => { const p = await call("tool_pick", "voice_train"); if (p && p.length) run("voice_train", p, {voice: v.id}); };
    if (v.learned) return btn("Ajouter", {cls: "sm ghost", icon: "plus", title: "Ajouter des enregistrements : elle réapprend avec tout"}, pick);
    if (v.source_secs >= V.learn_min) return btn("Apprendre", {cls: "sm", icon: "spark", title: "Lui apprendre ta façon de parler (quelques minutes)"}, () => run("voice_train", [], {voice: v.id}));
    return btn("Apprendre", {cls: "sm ghost", icon: "spark", title: `Ajoute des enregistrements (au moins ${V.learn_min / 60} min de parole, idéal 3 à 10 min) pour qu'elle apprenne ta façon de parler`}, pick);
  };
  const fillTarget = () => {
    if (!tgtBox) return;
    tgtBox.textContent = "";
    if (!clones.length) { S.target = ""; return; }
    if (S.target && !clones.some((v) => v.id === S.target)) S.target = "";
    tgtBox.appendChild(field("Pour", select([["", "Une nouvelle voix"]].concat(clones.map((v) => [v.id, "Ajouter à « " + v.name + " » (elle réapprend)"])), S.target, (x) => { S.target = x; draw(); })));
  };
  async function load() {
    const vs = await call("voice_list") || [];
    clones = vs.filter((v) => v.kind === "clone"); fillTarget();
    list.textContent = "";
    if (!vs.length) list.appendChild(el("div", {class: "empty", text: "Aucune voix pour l'instant."}));
    for (const v of vs) {
      const n = el("input", {class: "input sm vname", value: v.name, maxlength: 40, "aria-label": "Nom de la voix"});
      n.addEventListener("change", async () => { if (!await call("voice_rename", v.id, n.value)) n.value = v.name; else toast("Voix renommée."); });
      list.appendChild(el("div", {class: "vcard"}, playBtn(v.url), el("div", {class: "grow"}, n, el("span", {text: v.kind === "clone" ? (v.learned ? "Voix apprise · " + clock(v.learn_secs) + " de parole" : "Voix clonée" + (v.info ? " · " + v.info : "")) : v.desc || "Voix créée"})),
        v.kind === "clone" ? learnBtn(v) : null,
        btn("", {cls: "sm iconbtn ghost", icon: "trash", title: "Supprimer cette voix"}, async () => { if (confirmBox(`Supprimer la voix « ${v.name} » ?`)) { stopSound(); await call("voice_delete", v.id); load(); } })));
    }
  }
  const run = async (tid, files, opts) => {
    stopSound(); takes.textContent = "";
    const r = await call("tool_start", tid, files, opts);
    if (r && r.ok) { S.job = r.job; S.shown = null; poll(); } else if (r) toast(r.text, true);
  };
  function draw() {
    if (rec) rec.leave(); rec = null;
    make.textContent = "";
    make.appendChild(seg([["design", "Décrire"], ["rec", "M'enregistrer"], ["file", "Depuis un fichier"]], S.tab, (v) => { S.tab = v; takes.textContent = ""; draw(); }));
    if (S.tab === "design") {
      const ta = el("textarea", {class: "input", rows: 3, style: "height:auto;padding:12px 14px;resize:vertical", placeholder: "Avec tes mots : accent allemand fort, grave mais pas trop, posée, un peu mystérieuse…"});
      ta.value = S.o.desc || ""; ta.addEventListener("input", () => { S.o.desc = ta.value; });
      make.appendChild(field("Description", ta));
      for (const [k, l] of [["sexe", "Voix"], ["age", "Âge"], ["hauteur", "Hauteur"], ["timbre", "Timbre"], ["accent", "Accent"], ["debit", "Débit"]]) {
        const s = seg(V.traits[k], S.o[k] || "", (v) => { S.o[k] = v; }); s.classList.add("wrap"); make.appendChild(field(l, s));
      }
      const sm = el("textarea", {class: "input", rows: 4, style: "height:auto;padding:12px 14px;resize:vertical"}); sm.value = S.o.sample; sm.addEventListener("input", () => { S.o.sample = sm.value; });
      make.append(field("Phrase d'essai", sm), el("div", {class: "row"}, btn("Proposer trois voix", {cls: "primary", icon: "spark"}, () => run("voice_design", [], S.o))));
      return;
    }
    const fileT = el("div");
    const showFile = () => {
      fileT.textContent = "";
      if (!S.file) return;
      const isRec = /^Prise de voix /.test(S.file.name || "");
      const del = btn("", {cls: "sm iconbtn ghost", icon: "trash", title: isRec ? "Supprimer cette prise" : "Retirer ce fichier"}, async () => {
        stopSound();
        if (isRec) { if (!confirmBox("Supprimer cette prise de voix ? Le fichier est effacé.")) return; await call("rec_delete", S.file.path); toast("Prise supprimée."); }
        S.file = null; showFile();
      });
      fileT.appendChild(el("div", {class: "row"}, S.file.url ? playBtn(S.file.url) : null, el("b", {class: "grow", text: S.file.name, style: "word-break:break-all"}),
        el("span", {class: "muted small", text: S.file.secs ? clock(S.file.secs) : ""}), del));
    };
    if (S.tab === "rec") {
      make.appendChild(el("p", {class: "muted", style: "margin:0", text: "Plus tu parles, plus elle te ressemble : avec 3 à 10 minutes (lis le texte en changeant de ton, puis parle librement), Moby apprend ta façon de parler, pas seulement ton timbre."}));
      rec = recorder((r) => { S.file = r; showFile(); if (r.secs < 8) toast("C'est un peu court : 10 à 20 secondes au minimum."); else if (r.secs < V.learn_min) toast(`Pour qu'elle apprenne ta façon de parler, il faut au moins ${V.learn_min / 60} minute (idéal : 3 à 10 minutes).`); }, V.read_long || V.read); make.appendChild(rec);
    }
    else make.append(el("p", {class: "muted", style: "margin:0", text: "Un son ou une vidéo où une seule personne parle, sans musique. Courts (10 à 20 s) : Moby imite le timbre. Longs (3 à 10 minutes, plusieurs fichiers possibles) : il apprend aussi la façon de parler."}),
      el("div", {class: "row"}, btn("Choisir un fichier…", {cls: "", icon: "folder"}, async () => { const p = await call("tool_pick", "voice_clone"); if (p && p.length) { S.file = {path: p[0], name: p[0].split(/[\\/]/).pop()}; showFile(); } })));
    tgtBox = el("div"); fillTarget();
    if (S.target) {
      make.append(fileT, tgtBox, el("div", {class: "row"}, btn("Ajouter et réapprendre", {cls: "primary", icon: "spark"}, () => S.file ? run("voice_train", [S.file.path], {voice: S.target}) : toast(S.tab === "rec" ? "Enregistre-toi d'abord." : "Choisis d'abord un fichier.", true))));
      showFile();
      return;
    }
    const n = el("input", {class: "input", placeholder: "Ma voix", maxlength: 40, value: S.clone.name}); n.addEventListener("input", () => { S.clone.name = n.value; });
    make.append(fileT, tgtBox, field("Nom de la voix", n), toggle("Nettoyer le bruit de fond", S.clone.clean, (v) => { S.clone.clean = v; }),
      toggle("Apprendre aussi ma façon de parler (si au moins 1 minute de parole)", S.clone.learn, (v) => { S.clone.learn = v; }),
      toggle("C'est ma voix, ou la personne est d'accord", S.clone.consent, (v) => { S.clone.consent = v; }),
      el("div", {class: "row"}, btn("Créer la voix", {cls: "primary", icon: "check"}, () => S.file ? run("voice_clone", [S.file.path], S.clone) : toast(S.tab === "rec" ? "Enregistre-toi d'abord." : "Choisis d'abord un fichier.", true))));
    showFile();
  }
  async function showTakes(jid) {
    const r = await call("voice_takes", jid);
    takes.textContent = "";
    if (!r || !r.urls.length) return;
    const name = el("input", {class: "input", placeholder: "Donne-lui un nom", maxlength: 40});
    takes.append(el("div", {class: "tbl-t", text: "Laquelle te plaît ?"}), name);
    r.urls.forEach((u, i) => takes.appendChild(el("div", {class: "vcard"}, playBtn(u), el("div", {class: "grow"}, el("b", {text: "Proposition " + (i + 1)}), el("span", {text: r.desc})),
      btn("Garder", {cls: "sm primary", icon: "check"}, async () => { const v = await call("voice_keep", jid, i, name.value || "Voix " + (i + 1)); if (v) { toast("Voix enregistrée."); load(); } }))));
  }
  root.appendChild(el("div", {class: "grid2 toolgrid"}, el("div", {class: "card col", style: "gap:16px;align-self:start"}, el("h2", {text: "Nouvelle voix"}), make, jobBox, takes),
    el("div", {class: "card col", style: "gap:14px;align-self:start"}, el("h2", {text: "Voix enregistrées"}), list)));
  draw(); load();
  if (S.job && S.shown === "done") showTakes(S.job);
  return {leave: () => { stopSound(); if (rec) rec.leave(); }, drop: async (p) => { const ok = await call("tool_filter", "voice_clone", p); if (ok && ok.length) { S.tab = "file"; S.file = {path: ok[0], name: ok[0].split(/[\\/]/).pop()}; draw(); } else toast("Dépose un son ou une vidéo.", true); },
    update: (st) => {
      needs.refresh();
      jobBox.textContent = "";
      for (const x of st.tasks.filter((t) => ["voice_design", "voice_clone", "voice_train"].includes(t.tool) && !["done", "cancelled"].includes(t.state))) jobBox.appendChild(taskRow(x));
      const cur = S.job && st.tasks.find((x) => x.job === S.job);
      if (cur && cur.state !== S.shown && ["done", "error", "cancelled"].includes(cur.state)) { S.shown = cur.state; if (cur.state === "done") { if (cur.tool === "voice_design") showTakes(S.job); else { toast(cur.status); S.file = null; draw(); load(); } } }
    }};
};

/* ---------------------------------------------------------------- Clips TikTok : meilleurs moments, bibliothèque, calendrier */
/* ---------------------------------------------------------------- texte : corriger, reformuler, humaniser, résumer, détecter */
const TEXT_MODES = {
  correct: ["Correcteur", "Corrige l'orthographe, la grammaire, les accords et la ponctuation, sans changer ton style. Chaque correction est surlignée.", "check", "Corriger"],
  rephrase: ["Reformuler", "Réécrit ton texte comme tu veux : plus clair, plus court, plus pro, plus simple ou plus percutant.", "retry", "Reformuler"],
  humanize: ["Humaniser", "Réécrit un texte qui sent l'IA pour qu'il sonne naturel : phrases variées, plus de formules toutes faites ni de tirets longs.", "pen", "Humaniser"],
  detect: ["Détecteur d'IA", "Estime si un texte a été écrit par une IA ou par une personne, et montre les passages les plus suspects.", "eye", "Analyser"],
  translate: ["Traduire", "Traduit ton texte dans une autre langue en gardant le ton et la mise en forme, sans rien envoyer sur Internet.", "convert", "Traduire"],
  summary: ["Résumer", "L'essentiel d'un long texte, en quelques phrases ou en points.", "tasks", "Résumer"],
  mail: ["Écrire un mail", "Tape tes idées en vrac, Moby en fait un mail propre. Il peut aussi rédiger la réponse à un mail reçu.", "external", "Écrire le mail"],
  points: ["Points clés", "Colle un compte rendu, des notes ou la transcription d'une réunion : Moby sort l'essentiel, les décisions, qui doit faire quoi et ce qui reste à régler.", "tasks", "Sortir les points clés"],
  case: ["Casse et compteur", "Passe un texte en MAJUSCULES, en minuscules ou en Première Lettre en un clic, et vois tout de suite ses mots, ses caractères et son temps de lecture.", "info", ""],
  clean: ["Nettoyer un texte de PDF", "Un texte copié d'un PDF arrive plein de retours à la ligne au milieu des phrases et de mots coupés : Moby remet tout d'aplomb, instantanément.", "clear", "Nettoyer"],
};
const TEXT_STYLES = {
  rephrase: [["clair", "Plus clair"], ["court", "Plus court"], ["pro", "Plus pro"], ["simple", "Plus simple"], ["percutant", "Plus percutant"], ["long", "Plus développé"]],
  humanize: [["naturel", "Naturel"], ["familier", "Familier"], ["pro", "Pro"]],
  summary: [["court", "2-3 phrases"], ["moyen", "Un paragraphe"], ["points", "En points"]],
};
PAGES.text = (root, mode) => {
  const S = SAVED.text || (SAVED.text = {mode: "correct", text: "", style: {}, last: null,
    tr: {dst: "en", src: "auto", engine: BOOT.platform === "win" ? "llm" : "nllb"}, langs: null,
    mail: {kind: "new", tone: "pro", tu: false, recv: ""}, clean: {headers: true}});
  if (!S.mail) S.mail = {kind: "new", tone: "pro", tu: false, recv: ""};
  if (!S.clean) S.clean = {headers: true};
  if (mode && TEXT_MODES[mode]) S.mode = mode;
  const M = () => TEXT_MODES[S.mode];
  const head = el("div");
  root.appendChild(head);
  const needsWrap = el("div");
  root.appendChild(needsWrap);
  let needs = null, needsKey = "";
  function drawNeeds() {
    const k = S.mode === "clean" || S.mode === "case" ? "" : S.mode === "translate" && S.tr.engine === "nllb" ? "text_translate" : "text_tools";
    if (k === needsKey) return;
    needsKey = k; needsWrap.textContent = ""; needs = null;
    if (!k) return;
    needs = needsBanner(k, k === "text_tools" ? "Le modèle de texte qui fait tout le travail, sur ton PC : rien n'est envoyé sur Internet."
      : "Le modèle de traduction, sur ton ordinateur : rien n'est envoyé sur Internet.");
    needsWrap.appendChild(needs);
  }
  const TAB = {detect: "Détecteur d'IA", mail: "Mail", clean: "Nettoyer un PDF", case: "Casse et compteur"};
  const tabs = seg(Object.keys(TEXT_MODES).map((k) => [k, TAB[k] || TEXT_MODES[k][0]]), S.mode, (v) => { S.mode = v; S.last = null; drawHead(); drawOpts(); drawRes(); drawNeeds(); }, {cls: "wide"});
  const ta = el("textarea", {class: "input", rows: 14, placeholder: "Colle ou écris ton texte ici…", style: "width:100%;min-height:260px;resize:vertical;line-height:1.55"});
  ta.value = S.text;
  const count = el("span", {class: "muted", style: "font-size:13px"});
  const recount = () => { const w = (ta.value.match(/[\p{L}\p{N}]+(?:['’-][\p{L}\p{N}]+)*/gu) || []).length; count.textContent = w + (w > 1 ? " mots" : " mot") + " · " + ta.value.length + " caractères"; };
  ta.addEventListener("input", () => { S.text = ta.value; recount(); if (S.mode === "case") drawRes(); });
  recount();
  const opts = el("div", {class: "col", style: "gap:10px"});
  const goLbl = el("span"), go_ = btn("", {cls: "primary", icon: "spark"}, () => run());
  go_.appendChild(goLbl);
  const stopB = btn("Arrêter", {cls: "ghost hidden", icon: "stop"}, async () => { await call("text_cancel"); });
  const status = el("div", {class: "row hidden", style: "gap:10px;align-items:center"});
  const bar = el("div", {class: "bar", style: "flex:1"}, el("i"));
  const stTxt = el("span", {class: "muted", style: "font-size:13px;white-space:nowrap"});
  status.append(stTxt, bar);
  const left = el("div", {class: "card col", style: "gap:12px;align-self:start"},
    el("div", {class: "row", style: "justify-content:space-between;gap:8px;flex-wrap:wrap"}, count,
      el("div", {class: "row", style: "gap:6px"},
        btn("Coller", {cls: "sm ghost", icon: "paste"}, async () => { const t = await call("clipboard_paste"); if (t) { ta.value = t; S.text = t; recount(); } }),
        btn("Effacer", {cls: "sm ghost", icon: "clear"}, () => { ta.value = ""; S.text = ""; S.last = null; recount(); drawRes(); }))),
    ta, opts, el("div", {class: "row", style: "gap:10px;flex-wrap:wrap"}, go_, stopB), status);
  const right = el("div", {class: "card col", style: "gap:12px;align-self:start;min-height:200px"});
  root.appendChild(el("div", {class: "col", style: "gap:14px"}, tabs, el("div", {class: "grid2 toolgrid"}, left, right)));

  function drawHead() {
    head.textContent = "";
    head.appendChild(pageHead("text", M()[0], M()[1], M()[2], btn("Texte", {cls: "sm ghost", icon: "back"}, () => go("fam:text"))));
    tabs.setValue(S.mode);
    goLbl.textContent = M()[3];
    go_.classList.toggle("hidden", !M()[3]);
  }
  function drawOpts() {
    opts.textContent = "";
    const st = TEXT_STYLES[S.mode];
    if (st) opts.appendChild(field(S.mode === "summary" ? "Longueur" : S.mode === "humanize" ? "Ton" : "Comment", seg(st, S.style[S.mode] || st[0][0], (v) => { S.style[S.mode] = v; })));
    if (S.mode === "detect") opts.appendChild(el("p", {class: "muted", style: "margin:0;font-size:13px"}, "Il faut au moins 60 mots ; à partir de 150, c'est bien plus fiable."));
    ta.placeholder = S.mode === "mail" ? (S.mail.kind === "reply" ? "Ce que tu veux répondre, en vrac : « ok pour jeudi, prix 45 € pièce, livraison sous 10 jours »…"
      : "Tes idées en vrac : « relancer Paul devis 3D, il a pas répondu depuis lundi, dispo pour un appel jeudi »…")
      : S.mode === "points" ? "Colle le compte rendu, les notes ou la transcription de la réunion…"
      : S.mode === "clean" ? "Colle le texte copié depuis le PDF…" : "Colle ou écris ton texte ici…";
    if (S.mode === "mail") {
      const recv = el("textarea", {class: "input", rows: 7, placeholder: "Colle ici le mail auquel tu réponds…", style: "width:100%;min-height:150px;resize:vertical;line-height:1.5"});
      recv.value = S.mail.recv || "";
      recv.addEventListener("input", () => { S.mail.recv = recv.value; });
      opts.append(
        field("Type", seg([["new", "Nouveau mail"], ["reply", "Répondre à un mail"]], S.mail.kind, (v) => { S.mail.kind = v; drawOpts(); })),
        S.mail.kind === "reply" ? field("Le mail reçu", recv) : null,
        el("div", {class: "row", style: "gap:10px;flex-wrap:wrap"},
          field("Ton", seg([["pro", "Pro"], ["cordial", "Cordial"], ["amical", "Amical"], ["court", "Très court"]], S.mail.tone, (v) => { S.mail.tone = v; })),
          field("Destinataire", seg([["vous", "Vouvoyer"], ["tu", "Tutoyer"]], S.mail.tu ? "tu" : "vous", (v) => { S.mail.tu = v === "tu"; }))));
    }
    if (S.mode === "case") {
      const put = (t) => { ta.value = t; S.text = t; recount(); drawRes(); };
      const sent = (t) => t.toLocaleLowerCase("fr").replace(/(^\s*|[.!?…]\s+|\n\s*)(\p{L})/gu, (m, a, b) => a + b.toLocaleUpperCase("fr"));
      const title = (t) => t.toLocaleLowerCase("fr").replace(/(^|[\s\-«"(\/])(\p{L})/gu, (m, a, b) => a + b.toLocaleUpperCase("fr"));
      const swap = (t) => [...t].map((c) => c === c.toLocaleUpperCase("fr") ? c.toLocaleLowerCase("fr") : c.toLocaleUpperCase("fr")).join("");
      const B = (label, fn) => btn(label, {cls: "sm"}, () => { if (!ta.value) { toast("Colle ou écris un texte d'abord.", true); return; } put(fn(ta.value)); });
      opts.append(field("Changer la casse", el("div", {class: "row", style: "gap:6px;flex-wrap:wrap"},
        B("MAJUSCULES", (t) => t.toLocaleUpperCase("fr")), B("minuscules", (t) => t.toLocaleLowerCase("fr")),
        B("Début de phrase", sent), B("Chaque Mot En Majuscule", title), B("iNVERSER", swap),
        B("Sans accents", (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").normalize("NFC")))),
        el("p", {class: "muted", style: "margin:0;font-size:13px"}, "Le texte est changé directement dans la case. « Début de phrase » remet aussi les noms propres en minuscules : relis-les."));
    }
    if (S.mode === "clean") opts.appendChild(toggle("Enlever les numéros de page et les en-têtes répétés", S.clean.headers, (v) => { S.clean.headers = v; }));
    if (S.mode === "translate") {
      const L = S.langs || [];
      opts.append(
        el("div", {class: "row", style: "gap:10px;flex-wrap:wrap"},
          field("Traduire en", select(L, S.tr.dst, (v) => { S.tr.dst = v; })),
          field("Langue du texte", select([["auto", "Reconnaître toute seule"]].concat(L), S.tr.src, (v) => { S.tr.src = v; }))),
        field("Moteur", seg((BOOT.platform === "win" ? [["llm", "Naturel (modèle de texte)"]] : []).concat([["nllb", "Rapide (NLLB)"]]), S.tr.engine,
          (v) => { S.tr.engine = v; drawNeeds(); })));
    }
  }
  const copyBtn = (t) => btn("Copier", {cls: "sm", icon: "copy"}, async () => { await call("text_copy", t); toast("Copié."); });
  const useBtn = (t) => btn("Remplacer mon texte", {cls: "sm ghost", icon: "undo"}, () => { ta.value = t; S.text = t; recount(); toast("C'est ton nouveau texte."); });
  function drawCase() {
    const t = ta.value, words = (t.match(/[\p{L}\p{N}]+(?:['’-][\p{L}\p{N}]+)*/gu) || []).length;
    const sentences = (t.match(/[^.!?…\n]+[.!?…]+|[^.!?…\n]+$/gm) || []).filter((s) => /[\p{L}\p{N}]/u.test(s)).length;
    const paras = t.split(/\n\s*\n/).filter((p) => p.trim()).length;
    const dur = (n, wpm) => { const s = Math.round(n / wpm * 60); return s < 60 ? s + " s" : Math.floor(s / 60) + " min " + String(s % 60).padStart(2, "0") + " s"; };
    const rows = [["Mots", words], ["Caractères", t.length], ["Caractères sans espaces", t.replace(/\s/g, "").length], ["Phrases", sentences],
      ["Paragraphes", paras], ["Temps de lecture", dur(words, 230)], ["Temps pour le dire à voix haute", dur(words, 150)],
      ["Mots par phrase (moyenne)", sentences ? Math.round(words / sentences * 10) / 10 : 0]];
    const grid = el("div", {class: "statgrid"});
    for (const [k, v] of rows) grid.appendChild(el("div", {class: "stat"}, el("b", {text: String(v)}), el("span", {text: k})));
    right.appendChild(el("b", {text: "Ton texte en chiffres"}));
    right.appendChild(grid);
    const lim = [["SMS", 160], ["Post X (Twitter)", 280], ["Légende TikTok", 2200], ["Légende Instagram", 2200], ["Méta-description web", 155]];
    right.appendChild(el("div", {class: "col", style: "gap:4px;font-size:13px"}, el("span", {class: "muted", text: "Limites courantes :"}),
      ...lim.map(([k, n]) => el("span", {text: `${t.length <= n ? "✓" : "✗"} ${k} : ${t.length} / ${n}`, style: t.length <= n ? "" : "color:#c22a49"}))));
  }
  function drawRes() {
    right.textContent = "";
    if (S.mode === "case") return drawCase();
    const r = S.last && S.last.mode === S.mode ? S.last.result : null;
    if (!r) {
      right.appendChild(el("div", {class: "col", style: "gap:8px;align-items:center;justify-content:center;flex:1;text-align:center;padding:30px 10px"},
        el("b", {text: "Le résultat s'affichera ici"}),
        el("span", {class: "muted", text: "Tout se passe sur ton ordinateur, même sans Internet."})));
      return;
    }
    if (S.mode === "detect") return drawDetect(r);
    const box = el("div", {class: "textres", style: "white-space:pre-wrap;line-height:1.6"});
    if (S.mode === "correct") {
      for (const [k, t] of r.segs) box.appendChild(k === "=" ? document.createTextNode(t) : el(k === "-" ? "del" : "ins", {text: t}));
      right.appendChild(el("div", {class: "row", style: "justify-content:space-between;gap:8px;flex-wrap:wrap"},
        el("b", {text: r.changes ? r.changes + (r.changes > 1 ? " corrections" : " correction") : "Aucune faute trouvée"}),
        el("div", {class: "row", style: "gap:6px"}, copyBtn(r.text), useBtn(r.text))));
    } else if (S.mode === "mail") {
      if (r.subject) right.appendChild(el("div", {class: "row", style: "gap:8px;align-items:center;flex-wrap:wrap"},
        el("span", {class: "muted", text: "Objet :"}), el("b", {style: "flex:1", text: r.subject}),
        btn("Copier l'objet", {cls: "sm ghost", icon: "copy"}, async () => { await call("text_copy", r.subject); toast("Objet copié."); })));
      right.appendChild(el("div", {class: "row", style: "gap:6px;flex-wrap:wrap"},
        btn("Copier le mail", {cls: "sm", icon: "copy"}, async () => { await call("text_copy", r.body); toast("Mail copié."); }),
        btn("Ouvrir dans ma messagerie", {cls: "sm ghost", icon: "external"}, () => call("text_mailto", r.subject, r.body)),
        btn("Autre version", {cls: "sm ghost", icon: "retry"}, () => run({again: true}))));
      box.textContent = r.body;
    } else {
      box.textContent = r.text;
      const info = S.mode === "clean" && r.stats ? `${r.stats.joined + r.stats.hyphens} retours à la ligne et ${r.stats.hyphens} mots coupés réparés`
        + (r.stats.removed ? `, ${r.stats.removed} lignes de page retirées` : "") : r.words + " mots";
      right.appendChild(el("div", {class: "row", style: "justify-content:space-between;gap:8px;flex-wrap:wrap"},
        el("b", {text: info}),
        el("div", {class: "row", style: "gap:6px"}, copyBtn(r.text), useBtn(r.text),
          S.mode === "rephrase" || S.mode === "humanize" ? btn("Autre version", {cls: "sm ghost", icon: "retry"}, () => run({again: true})) : null,
          S.mode === "humanize" ? btn("Vérifier avec le détecteur", {cls: "sm ghost", icon: "eye"}, () => { ta.value = r.text; S.text = r.text; recount(); S.mode = "detect"; S.last = null; drawHead(); drawOpts(); drawRes(); run(); }) : null)));
    }
    right.appendChild(box);
  }
  function drawDetect(r) {
    const col = r.score >= 75 ? "#e5484d" : r.score >= 55 ? "#f2702a" : r.score >= 35 ? "#c98a0a" : "#1fa971";
    const gauge = el("div", {class: "aigauge"}, el("i", {style: `width:${r.score}%;background:${col}`}));
    right.appendChild(el("div", {class: "col", style: "gap:8px"},
      el("div", {class: "row", style: "gap:14px;align-items:baseline"}, el("b", {style: `font-size:34px;color:${col}`, text: r.score + " %"}), el("b", {text: r.verdict})),
      gauge,
      el("span", {class: "muted", style: "font-size:13px", text: "Probabilité estimée que le texte vienne d'une IA."})));
    const box = el("div", {class: "textres", style: "white-space:pre-wrap;line-height:1.7"});
    const src = S.last.text;
    let pos = 0;
    for (const [a, b, sc] of r.marks) {
      if (a > pos) box.appendChild(document.createTextNode(src.slice(pos, a)));
      const s = el("span", {text: src.slice(a, b), title: "Ressemble à de l'IA : " + sc + " %"});
      if (sc >= 70) s.className = "ai-hi"; else if (sc >= 50) s.className = "ai-mid";
      box.appendChild(s);
      pos = b;
    }
    if (pos < src.length) box.appendChild(document.createTextNode(src.slice(pos)));
    right.appendChild(el("div", {class: "row", style: "gap:12px;font-size:12px;flex-wrap:wrap"},
      el("span", null, el("span", {class: "ai-hi", text: "  très IA  "})), el("span", null, el("span", {class: "ai-mid", text: "  un peu IA  "})), el("span", {class: "muted", text: "le reste : plutôt humain"})));
    right.appendChild(box);
    const det = el("details", null, el("summary", {style: "cursor:pointer;font-weight:600", text: "Détails de l'analyse"}),
      el("ul", {style: "margin:8px 0 0;padding-left:18px;line-height:1.7;font-size:13.5px"},
        el("li", {text: `Prévisibilité du texte : ${r.ppl} (une IA écrit souvent sous 5 ; une personne plutôt au-dessus de 10).`}),
        el("li", {text: `Variété des phrases : ${r.burst} (une personne varie plus : souvent au-dessus de 0,5).`}),
        el("li", {text: r.tics.length ? `Formules typiques des IA : ${r.tics.map(([t, n]) => `« ${t} »${n > 1 ? " ×" + n : ""}`).join(", ")}.` : "Aucune formule typique des IA repérée."})));
    right.appendChild(det);
    right.appendChild(el("p", {class: "muted", style: "margin:0;font-size:12.5px"},
      "Aucun détecteur n'est fiable à 100 % : un texte très formel ou passé au correcteur peut sembler « IA », et un texte d'IA bien retravaillé peut passer. Sers-t'en comme indice, jamais comme preuve contre quelqu'un."));
    if (r.score >= 35) right.appendChild(el("div", {class: "row", style: "gap:6px"},
      btn("Humaniser ce texte", {cls: "sm", icon: "pen"}, () => { S.mode = "humanize"; S.last = null; drawHead(); drawOpts(); drawRes(); run(); })));
  }
  let timer = null;
  async function run(extra) {
    const text = ta.value.trim();
    if (!text) { toast("Colle ou écris un texte d'abord.", true); return; }
    const more = S.mode === "translate" ? S.tr : S.mode === "mail" ? S.mail : S.mode === "clean" ? S.clean : {};
    const r = await call("text_start", S.mode, text, Object.assign({style: S.style[S.mode] || ""}, more, extra || {}));
    if (!r || r.error) { toast((r && r.error) || "Impossible de démarrer.", true); return; }
    S.pending = {mode: S.mode, text};
    poll();
  }
  async function poll() {
    clearTimeout(timer);
    const st = await call("text_state");
    if (!st) return;
    const busy = st.state === "running";
    go_.disabled = busy; stopB.classList.toggle("hidden", !busy); status.classList.toggle("hidden", !busy);
    stTxt.textContent = st.status || "…"; bar.firstChild.style.width = Math.max(4, st.progress) + "%";
    if (busy) { timer = setTimeout(poll, 400); return; }
    if (st.state === "done" && S.pending && st.mode === S.pending.mode) {
      S.last = {mode: st.mode, text: S.pending.text, result: st.result}; S.pending = null;
      if (st.mode === S.mode) drawRes();
    } else if (st.state === "error" && S.pending) { toast(st.error, true); S.pending = null; }
    else if (st.state === "cancelled") S.pending = null;
  }
  drawHead(); drawOpts(); drawRes(); drawNeeds(); poll();
  if (!S.langs) call("text_langs").then((l) => { S.langs = l || []; if (S.mode === "translate") drawOpts(); });
  return {update: () => needs && needs.refresh(), leave: () => clearTimeout(timer)};
};

PAGES.clips = (root) => {
  const S = SAVED.clips || (SAVED.clips = {files: [], o: {count: "auto", length: "auto", parts: true, layout: "auto", subs: "tiktok", title_top: false, lang: "fr"},
    job: null, shown: null, filter: "todo", plan: null});
  root.appendChild(pageHead("video", "Clips TikTok", "Donne une longue vidéo : Moby repère les vrais bons moments, les recadre en vertical, ajoute des sous-titres mot par mot et prépare titres, légendes et hashtags. Tu publies quand tu veux.",
    "spark", btn("Vidéo", {cls: "sm ghost", icon: "back"}, () => go("fam:video"))));
  const needs = needsBanner("clips_make"); root.appendChild(needs);
  const iaBox = el("div", {class: "col hidden", style: "gap:10px"});
  root.appendChild(iaBox);
  const make = el("div", {class: "col", style: "gap:14px"}), jobBox = el("div", {class: "tasks"});
  const head = el("div", {class: "col", style: "gap:12px"}), grid = el("div", {class: "clipgrid"});
  let data = null, playing = null;

  // ---------------------------------------------------------------- l'IA qui choisit les moments (conseillée)
  async function checkIA() {
    const all = await call("ia_state");
    const r = all && all.find((x) => x.key === "reformat");
    iaBox.textContent = "";
    iaBox.classList.toggle("hidden", !r || r.installed);
    if (!r || r.installed) return;
    const busy = ST && ST.ia && (ST.ia.current === "reformat" || ST.ia.queue.includes("reformat"));
    const ic = el("div", {class: "ticon", style: "background:var(--accent);width:40px;height:40px"}); ic.appendChild(icon("spark", 18));
    iaBox.appendChild(el("div", {class: "needs"}, ic, el("div", {class: "grow"}, el("b", {text: "IA qui choisit les moments (conseillée)"}),
      el("span", {text: "Elle lit ce qui se dit et garde les histoires, les blagues et les réactions qui tiennent seules. Sans elle, Moby choisit d'après le son et les mots."})),
      busy ? el("span", {class: "pill run", text: "Installation…"}) : btn(`Installer (${r.size})`, {cls: "primary sm", icon: "download"}, async () => { await call("ia_install", ["reformat"]); poll(); setTimeout(checkIA, 600); })));
  }

  // ---------------------------------------------------------------- 1. créer des clips
  const run = async () => {
    if (!S.files.length) { toast("Ajoute d'abord une vidéo.", true); return; }
    const r = await call("tool_start", "clips_make", S.files, S.o);
    if (r && r.ok) { S.job = r.job; S.shown = null; S.files = []; drawMake(); poll(); } else if (r) toast(r.text, true);
  };
  function drawMake() {
    make.textContent = "";
    const bigI = el("div", {class: "big"}); bigI.appendChild(icon("plus", 28));
    const drop = el("div", {class: "drop", tabindex: "0"}, bigI, el("div", null, el("h2", {text: "Glisse une ou plusieurs longues vidéos"}),
      el("p", {class: "muted", style: "margin:4px 0 0", text: "Un live, un podcast, une discussion, un vlog, un film : chaque vidéo donne sa série de clips."})));
    drop.addEventListener("click", async () => { const p = await call("tool_pick", "clips_make"); if (p && p.length) { for (const x of p) if (!S.files.includes(x)) S.files.push(x); drawMake(); } });
    drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); drop.click(); } });
    make.appendChild(drop);
    if (S.files.length) {
      make.appendChild(el("div", {class: "col", style: "gap:6px"}, ...S.files.map((p, i) => el("div", {class: "row", style: "gap:8px"}, icon("video", 16),
        el("span", {class: "grow", style: "overflow:hidden;text-overflow:ellipsis;white-space:nowrap", text: p.split(/[\\/]/).pop()}),
        btn("", {cls: "sm iconbtn ghost", icon: "cancel", title: "Retirer"}, () => { S.files.splice(i, 1); drawMake(); })))));
    }
    const o = S.o;
    make.append(
      field("Nombre de clips", seg([["auto", "Auto"], ["5", "5"], ["10", "10"], ["20", "20"], ["max", "Tous les bons"]], o.count, (v) => { o.count = v; })),
      field("Durée d'un clip", seg([["auto", "Auto (15-60 s)"], ["court", "Courts"], ["moyen", "30-60 s"], ["long", "Longs (45-90 s)"]], o.length, (v) => { o.length = v; })),
      toggle("Découper les longues histoires en plusieurs parties (Partie 1, 2…)", o.parts, (v) => { o.parts = v; }),
      field("Cadrage", seg([["auto", "Auto"], ["face", "Suivre le visage"], ["blur", "Image entière, fond flou"], ["center", "Centré"]], o.layout, (v) => { o.layout = v; })),
      field("Sous-titres", seg([["tiktok", "Mot en jaune"], ["vert", "Mot en vert"], ["karaoke", "Karaoké"], ["simple", "Simple"], ["none", "Aucun"]], o.subs, (v) => { o.subs = v; })),
      toggle("Titre en haut pendant les 3 premières secondes", o.title_top, (v) => { o.title_top = v; }),
      field("Langue parlée", select([["fr", "Français"], ["en", "Anglais"], ["es", "Espagnol"], ["de", "Allemand"], ["it", "Italien"], ["pt", "Portugais"], ["auto", "Détection auto"]], o.lang, (v) => { o.lang = v; })),
      el("div", {class: "row"}, btn(S.files.length > 1 ? `Créer les clips (${S.files.length} vidéos)` : "Créer les clips", {cls: "primary", icon: "spark"}, run)),
      el("p", {class: "muted small", style: "margin:0", text: "Les clips sont rangés dans un dossier « … - Clips » à côté de chaque vidéo, et ajoutés à la bibliothèque ci-dessous."}));
  }

  // ---------------------------------------------------------------- 2. bibliothèque
  const fmtDate = (d) => { if (!d) return ""; const [day, h] = d.split(" "); const [y, m, j] = day.split("-"); return `${j}/${m}${h ? " " + h : ""}`; };
  async function load() { data = await call("clips_list"); drawLib(); }
  function stats() {
    const c = data ? data.clips : [];
    return {all: c.length, posted: c.filter((x) => x.posted).length, planned: c.filter((x) => !x.posted && x.date).length,
      todo: c.filter((x) => !x.posted).length, today: c.filter((x) => !x.posted && x.date && x.date.slice(0, 10) <= data.today).length};
  }
  function drawLib() {
    head.textContent = ""; grid.textContent = "";
    if (!data) return;
    const st = stats();
    if (st.today) head.appendChild(el("div", {class: "needs"}, el("div", {class: "ticon", style: "background:#ff5c7a;width:40px;height:40px"}, icon("clock", 18)),
      el("div", {class: "grow"}, el("b", {text: `${st.today} clip${st.today > 1 ? "s" : ""} à publier aujourd'hui`}),
        el("span", {text: "Copie la légende, publie sur TikTok, puis coche « Publié »."})),
      btn("Voir", {cls: "sm"}, () => { S.filter = "planned"; drawLib(); })));
    head.appendChild(el("div", {class: "row", style: "gap:10px;flex-wrap:wrap"},
      seg([["todo", `À publier (${st.todo})`], ["planned", `Programmés (${st.planned})`], ["posted", `Publiés (${st.posted})`], ["all", `Tous (${st.all})`]], S.filter, (v) => { S.filter = v; drawLib(); }),
      el("div", {class: "spacer"}),
      btn("Calendrier (CSV)", {cls: "sm ghost", icon: "download", title: "Exporter le calendrier pour Excel"}, async () => { const p = await call("clips_export"); if (!p) toast("La bibliothèque est vide.", true); })));
    head.appendChild(planCard());
    let list = data.clips.slice();
    if (S.filter === "todo") list = list.filter((c) => !c.posted);
    else if (S.filter === "planned") list = list.filter((c) => !c.posted && c.date);
    else if (S.filter === "posted") list = list.filter((c) => c.posted);
    list.sort(S.filter === "planned" ? (a, b) => (a.date || "").localeCompare(b.date || "") : (a, b) => (b.created || "").localeCompare(a.created || "") || (a.t0 - b.t0));
    if (!list.length) { grid.appendChild(el("p", {class: "muted", style: "margin:0", text: data.clips.length ? "Aucun clip ici." : "Pas encore de clip : glisse une longue vidéo au-dessus."})); return; }
    for (const c of list) grid.appendChild(clipCard(c));
  }
  function planCard() {
    const P = S.plan || (S.plan = {start: data.today, every: String((data.plan && data.plan.every) || 1), per_day: String((data.plan && data.plan.per_day) || 1),
      hour: (data.plan && data.plan.hour) || "18:00", order: (data.plan && data.plan.order) || "smart"});
    const d = el("input", {class: "input", type: "date", value: P.start, style: "width:170px"}); d.addEventListener("change", () => { P.start = d.value; });
    const h = el("input", {class: "input", type: "time", value: P.hour, style: "width:120px"}); h.addEventListener("change", () => { P.hour = h.value; });
    const go1 = async (replan) => {
      const r = await call("clips_plan", P.start, Number(P.every), Number(P.per_day), P.hour, replan, P.order);
      if (r) { data = r; toast(r.count ? `${r.count} clip${r.count > 1 ? "s" : ""} programmé${r.count > 1 ? "s" : ""}.` : "Rien à programmer : tous les clips ont déjà une date."); S.filter = "planned"; drawLib(); }
    };
    const box = el("details", {class: "card tight col", style: "gap:12px", open: !!S.planOpen}, el("summary", {style: "cursor:pointer;font-weight:700", text: "Calendrier de publication"}),
      el("div", {class: "row", style: "gap:14px;flex-wrap:wrap;margin-top:12px"}, field("À partir du", d), field("Heure", h),
        field("Rythme", seg([["1", "Chaque jour"], ["2", "Tous les 2 jours"], ["7", "Chaque semaine"]], P.every, (v) => { P.every = v; })),
        field("Clips par jour", seg([["1", "1"], ["2", "2"], ["3", "3"]], P.per_day, (v) => { P.per_day = v; })),
        field("Ordre", seg([["smart", "Meilleurs d'abord"], ["chrono", "Dans l'ordre"]], P.order, (v) => { P.order = v; }))),
      el("p", {class: "muted small", style: "margin:0", text: "Les parties d'une même histoire se suivent toujours. Avec plusieurs clips par jour, ils sont espacés de 3 heures. Moby ne publie rien lui-même : il te rappelle ce qui est prévu."}),
      el("div", {class: "row", style: "gap:8px;flex-wrap:wrap"}, btn("Programmer les clips sans date", {cls: "primary sm", icon: "check"}, () => go1(false)),
        btn("Tout reprogrammer", {cls: "sm", title: "Redonne une date à tous les clips non publiés"}, () => go1(true)),
        btn("Effacer le calendrier", {cls: "sm ghost", icon: "cancel"}, async () => { data = await call("clips_clear_plan"); drawLib(); })));
    box.addEventListener("toggle", () => { S.planOpen = box.open; });
    return box;
  }
  function clipCard(c) {
    const card = el("div", {class: "card tight col clipcard" + (c.posted ? " posted" : ""), style: "gap:10px"});
    const media = el("div", {class: "clipmedia"});
    const showThumb = () => {
      media.textContent = "";
      if (c.thumb) media.appendChild(el("img", {src: c.thumb, alt: ""}));
      const pb = el("button", {class: "clipplay", type: "button", title: "Lire"}); pb.appendChild(icon("play", 22));
      pb.addEventListener("click", () => {
        if (playing && playing !== showThumb) playing();
        playing = showThumb;
        media.textContent = "";
        const v = el("video", {src: c.url, controls: true, autoplay: true, playsinline: true});
        media.appendChild(v);
      });
      media.appendChild(pb);
      media.appendChild(el("span", {class: "clipdur", text: Math.round(c.dur) + " s"}));
    };
    showThumb();
    const save = (k, v) => call("clips_update", c.id, {[k]: v}).then((r) => { if (r) Object.assign(c, r); });
    const title = el("input", {class: "input", value: c.title || "", placeholder: "Titre"});
    title.addEventListener("change", () => save("title", title.value));
    const desc = el("textarea", {class: "input", rows: 3, style: "height:auto;padding:10px 12px;resize:vertical", placeholder: "Légende"});
    desc.value = c.desc || ""; desc.addEventListener("change", () => save("desc", desc.value));
    const tags = el("input", {class: "input", value: (c.tags || []).join(" "), placeholder: "#hashtags"});
    tags.addEventListener("change", () => save("tags", tags.value));
    const date = el("input", {class: "input", type: "datetime-local", value: (c.date || "").replace(" ", "T"), style: "height:36px"});
    date.addEventListener("change", () => save("date", date.value.replace("T", " ")).then(() => drawLib()));
    const badges = el("div", {class: "row", style: "gap:6px;flex-wrap:wrap"},
      c.parts > 1 ? el("span", {class: "pill wait", text: `Partie ${c.part}/${c.parts}`}) : null,
      c.posted ? el("span", {class: "pill ok", text: "Publié" + (c.posted_at ? " le " + fmtDate(c.posted_at).split(" ")[0] : "")})
        : c.date ? el("span", {class: "pill " + (c.date.slice(0, 10) <= data.today ? "bad" : "pause"), text: (c.date.slice(0, 10) <= data.today ? "À publier · " : "Prévu · ") + fmtDate(c.date)}) : null,
      el("span", {class: "muted small", style: "overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%", text: c.source_name}));
    const postB = btn(c.posted ? "Publié" : "Marquer publié", {cls: "sm" + (c.posted ? "" : " primary"), icon: "check"}, async () => { await save("posted", !c.posted); drawLib(); });
    card.append(media, badges, title, desc, tags, field("Date prévue", date),
      el("div", {class: "row", style: "gap:6px;flex-wrap:wrap"},
        btn("Copier la légende", {cls: "sm", icon: "copy"}, async () => { if (await call("clips_copy", c.id)) toast("Légende copiée : colle-la dans TikTok."); }),
        postB,
        btn("", {cls: "sm iconbtn ghost", icon: "folder", title: "Afficher le fichier"}, () => call("clips_reveal", c.id)),
        btn("", {cls: "sm iconbtn ghost", icon: "trash", title: "Supprimer ce clip"}, async () => {
          if (!confirmBox("Supprimer ce clip ? Le fichier vidéo est supprimé aussi.")) return;
          await call("clips_remove", c.id, true); load();
        })));
    return card;
  }

  root.appendChild(el("div", {class: "grid2 toolgrid"}, el("div", {class: "card col", style: "gap:16px;align-self:start"}, el("h2", {text: "Créer des clips"}), make, jobBox),
    el("div", {class: "card col", style: "gap:14px;align-self:start"}, el("h2", {text: "Comment ça marche"}),
      el("p", {class: "muted", style: "margin:0", text: "1. Whisper écrit tout ce qui se dit, mot par mot. 2. L'IA lit la transcription et garde les moments qui tiennent seuls : une histoire, une blague, une réaction, une info qui surprend. Sans paroles, Moby suit le son et les changements de plan. 3. Chaque clip commence au début d'une phrase et s'arrête quand l'idée est finie ; une longue histoire devient Partie 1, Partie 2… 4. Recadrage en 9:16 qui suit le visage (ou image entière sur fond flou), sous-titres animés mot par mot, son au bon niveau pour TikTok. 5. Titre, légende et hashtags sont prêts : tu les copies au moment de publier."}))));
  root.appendChild(el("div", {class: "card col", style: "gap:14px"}, el("h2", {text: "Bibliothèque des clips"}), head, grid));
  drawMake(); load(); checkIA();
  return {leave: () => {},
    drop: async (p) => { const ok = await call("tool_filter", "clips_make", p); if (ok && ok.length) { for (const x of ok) if (!S.files.includes(x)) S.files.push(x); drawMake(); } else toast("Dépose une vidéo.", true); },
    update: (st) => {
      needs.refresh();
      jobBox.textContent = "";
      for (const x of st.tasks.filter((t) => t.tool === "clips_make" && !["done", "cancelled"].includes(t.state))) jobBox.appendChild(taskRow(x));
      const cur = S.job && st.tasks.find((x) => x.job === S.job);
      if (cur && cur.state !== S.shown && ["done", "error", "cancelled"].includes(cur.state)) { S.shown = cur.state; if (cur.state === "done") { toast(cur.status); load(); } }
      if (st.tasks.some((t) => t.tool === "clips_make" && t.state === "done" && !(SAVED.clipsSeen || {})[t.job])) {
        SAVED.clipsSeen = SAVED.clipsSeen || {};
        for (const t of st.tasks) if (t.tool === "clips_make" && t.state === "done") SAVED.clipsSeen[t.job] = 1;
        load();
      }
    }};
};

/* ---------------------------------------------------------------- Dictée partout */
/* ---------------------------------------------------------------- Studio : mix et master à l'oreille, en direct */
PAGES.studio = (root) => {
  const S = SAVED.studio || (SAVED.studio = {files: [], roles: {}, sid: null, fields: null, playing: false, ab: "moby"});
  S.locks = S.locks || {};
  const ROLES = (TOOL.mixage && (TOOL.mixage.fields.find((f) => f.key === "tracks") || {}).roles) || [];
  root.appendChild(pageHead("audio", "Studio", "Réglé tout seul, puis à ton oreille, en direct. Rien n'est enregistré avant que tu le décides.",
    "wave", btn("Audio", {cls: "sm ghost", icon: "back"}, () => go("fam:audio"))));
  const body = el("div", {class: "col", style: "gap:18px"});
  root.appendChild(body);
  let poll = null, A = null, last = null, alive = true, pend = null, pendT = null, R = null;

  // ---------------------------------------------------------------- 1. choisir les pistes
  function drawPick() {
    body.textContent = "";
    const list = el("div", {class: "col", style: "gap:8px"});
    const add = (p) => { if (!p || !p.length) return; for (const x of p) if (!S.files.includes(x)) S.files.push(x); draw(); };
    const bigI = el("div", {class: "big"}); bigI.appendChild(icon("plus", 28));
    const drop = el("div", {class: "drop", tabindex: "0"}, bigI, el("div", null, el("h2", {text: "Glisse ta prod et ta voix, toutes tes pistes, ou un morceau fini"}),
      el("p", {class: "muted", style: "margin:4px 0 0", text: "Plusieurs pistes : Moby les mixe puis masterise. Un seul morceau : Moby le masterise."})));
    drop.addEventListener("click", async () => add(await call("studio_pick")));
    drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); drop.click(); } });
    S.dropAdd = add;
    const dirB = btn("Ajouter un dossier entier", {cls: "sm ghost", icon: "folder"}, async () => add(await call("studio_pick_dir")));
    const openB = btn("Ouvrir dans le Studio", {cls: "primary", icon: "wave"}, () => openSession());
    function draw() {
      list.textContent = "";
      openB.disabled = !S.files.length;
      if (!S.files.length) { list.appendChild(el("div", {class: "empty", text: "Aucun fichier pour l'instant."})); return; }
      const miss = S.files.filter((p) => !S.roles[p]);
      if (miss.length) call("mix_roles", S.files).then((g) => { if (!g) return; for (const p of S.files) if (!S.roles[p]) S.roles[p] = g[p] || "inst"; draw(); });
      for (const p of S.files) {
        const r = select(ROLES, S.roles[p] || "inst", (v) => { S.roles[p] = v; }); r.classList.add("sm");
        list.appendChild(el("div", {class: "track"}, el("b", {text: p.split(/[\\/]/).pop(), title: p}), el("div", {class: "row", style: "gap:6px;flex-wrap:nowrap"},
          S.files.length > 1 ? r : null, btn("", {cls: "sm iconbtn ghost", icon: "cancel", title: "Retirer"}, () => { S.files.splice(S.files.indexOf(p), 1); delete S.roles[p]; draw(); }))));
      }
    }
    draw();
    const recent = el("div", {class: "col", style: "gap:6px"});
    const recCard = el("div", {class: "card col hidden", style: "gap:10px"}, recent);
    call("studio_recent").then((list) => {
      if (!list || !list.length) return;
      recCard.classList.remove("hidden");
      recent.appendChild(el("h2", {text: "Reprendre un projet"}));
      for (const p of list) recent.appendChild(el("div", {class: "track"}, el("div", null, el("b", {text: p.name}),
        el("div", {class: "muted small", text: `${p.n} fichier${p.n > 1 ? "s" : ""} · ${new Date(p.saved * 1000).toLocaleString("fr-FR", {dateStyle: "short", timeStyle: "short"})}`})),
        el("div", {class: "row", style: "gap:4px;flex-wrap:nowrap"},
          btn("Rouvrir", {cls: "sm"}, () => { S.files = p.files.slice(); S.roles = Object.assign({}, p.roles); S.video = p.video || null; openSession(); }),
          btn("", {cls: "sm iconbtn ghost", icon: "trash", title: "Oublier ce projet (les fichiers ne sont pas touchés)"}, async (e) => {
            if (!confirmBox(`Oublier le projet « ${p.name} » ? Ses réglages sont effacés, tes fichiers ne sont pas touchés.`)) return;
            await call("studio_forget", p.id); e.target.closest(".track").remove();
            if (!recent.querySelector(".track")) recCard.classList.add("hidden");
          }))));
    });
    body.append(el("div", {class: "col", style: "gap:8px"}, drop, el("div", {class: "row"}, dirB, el("span", {class: "muted small", text: "sous-dossiers compris"}))),
      el("div", {class: "card col", style: "gap:10px"}, el("div", {class: "row"}, el("h2", {text: "Pistes"}), el("div", {class: "spacer"}),
        btn("Vider", {cls: "sm", icon: "trash"}, () => { S.files = []; S.roles = {}; S.video = null; draw(); })), list,
        S.video ? el("p", {class: "muted small", style: "margin:0", text: `Sound design : à l'enregistrement, le son final est aussi posé sur « ${S.video.split(/[\\/]/).pop()} ».`}) : null,
        el("p", {class: "muted small", style: "margin:0", text: "Le rôle de chaque piste est deviné d'après son nom et son son ; corrige-le si besoin."}),
        el("div", {class: "row"}, el("div", {class: "spacer"}), openB)), recCard);
  }
  async function openSession(mode) {
    stopAudio();
    body.textContent = "";
    body.appendChild(el("div", {class: "card row muted", style: "gap:10px"}, el("span", {class: "spin"}), el("span", {text: "Ouverture…"})));
    const r = await call("studio_open", S.files, S.roles, S.video || null, mode === "mix" ? "mix" : "");
    if (!r || r.error) { toast((r && r.error) || "Le Studio n'a pas pu s'ouvrir.", true); drawPick(); return; }
    S.sid = r.id; S.fields = r.fields; S.kind = r.kind;
    drawStudio(r);
    return r;
  }
  // fermer les fichiers en cours et revenir à un Studio vide
  function clearAll() {
    stopAudio(); call("studio_close"); S.sid = null; S.files = []; S.roles = {}; S.video = null; S.ref = null; drawPick();
  }

  // ---------------------------------------------------------------- 2. le Studio
  let ui = null;
  function drawStudio(st) {
    body.textContent = "";
    const prog = el("div", {class: "card col", style: "gap:10px"});
    const status = el("span", {class: "muted small"});
    const closeB = btn("Fermer", {cls: "sm ghost", icon: "cancel", title: "Retirer ces fichiers du Studio (tes fichiers ne sont pas touchés)"}, clearAll);
    const playB = btn("", {cls: "primary iconbtn", icon: "resume", title: "Lecture (barre d'espace)"}, () => S.playing ? pause() : play());
    const abBox = el("span");
    const drawAb = () => {
      abBox.textContent = "";
      const opts = [["orig", S.kind === "mix" ? "Pistes brutes" : "Original"], ["moby", "Moby"]].concat(S.ref ? [["ref", "Référence"]] : []);
      if (S.ab === "ref" && !S.ref) S.ab = "moby";
      abBox.appendChild(seg(opts, S.ab, (v) => { S.ab = v; vol(); }));
    };
    drawAb();
    const ab = abBox;
    const refB = btn(S.ref ? "Changer la référence" : "Référence…", {cls: "sm ghost", icon: "speaker", title: "Compare ton morceau à un titre que tu aimes, ramené au même volume (sinon le plus fort semble toujours meilleur)"}, async () => {
      const r = await call("studio_ref_pick", S.sid);
      if (!r) return;
      if (r.error) return toast(r.error, true);
      if (R) R.pause();
      R = new Audio(r.url); R.loop = true; S.ref = r; S.ab = "ref"; drawAb(); vol();
      refB.lastChild.textContent = "Changer la référence";
      toast(`Référence : ${r.name}, ${r.db >= 0 ? "montée" : "baissée"} de ${Math.abs(r.db).toFixed(1).replace(".", ",")} dB pour être au même volume que ton rendu.`);
    });
    if (S.ref && S.ref.url && !R) { R = new Audio(S.ref.url); R.loop = true; }
    const alertBox = el("div", {class: "col", style: "gap:6px"});
    const tl = timeline();
    const fullInfo = el("span", {class: "muted small"});
    const pos = el("div", {class: "muted small", style: "font-variant-numeric:tabular-nums;min-width:96px;text-align:right"});
    const zoomRow = el("div", {class: "row", style: "gap:6px"},
      btn("", {cls: "sm iconbtn ghost", icon: "minus", title: "Dézoomer (Ctrl + molette)"}, () => tl.zoom(1.6)),
      btn("", {cls: "sm iconbtn ghost", icon: "plus", title: "Zoomer (Ctrl + molette)"}, () => tl.zoom(1 / 1.6)),
      btn("Tout le morceau", {cls: "sm ghost"}, () => tl.view(0, S.dur)), fullInfo);
    const player = el("div", {class: "card col", style: "gap:10px"},
      el("div", {class: "row", style: "gap:12px;flex-wrap:nowrap"}, playB, ab, refB, pos, el("div", {class: "spacer"}), status, closeB),
      tl.el, el("div", {class: "row", style: "gap:10px"}, zoomRow, el("div", {class: "spacer"}),
        el("span", {class: "muted small", text: "Clique pour écouter depuis là · glisse sur une voix pour y poser un double ou un effet · Ctrl + molette : zoom · Maj + molette : défiler"})));
    const regBox = el("div", {class: "col", style: "gap:8px"});
    const regCard = S.kind === "mix" ? el("div", {class: "card col", style: "gap:12px"}, el("div", {class: "row"}, el("h2", {text: "Doubles et effets sur la voix"}), el("div", {class: "spacer"}),
      el("span", {class: "muted small", text: "Glisse sur la ligne d'une voix, dans la vue en pistes, pour en poser un."})), regBox) : null;
    const trackBox = el("div", {class: "col", style: "gap:6px"});
    const autoB = btn("Tout remettre en automatique", {cls: "sm ghost", icon: "undo"}, () => { const d = {}; for (const f of S.fields) if (f.key in S.auto) d[f.key] = S.auto[f.key]; if (S.kind === "mix") { d.tracks = {}; d.roles = {}; } S.locks = {}; send(d, true); });
    const fieldsBox = el("div", {class: "studio-groups"});
    const presetsBox = el("div", {class: "row", style: "gap:8px;flex-wrap:wrap"});
    S.extras = S.extras || [];
    const EXTRAS = [["stream", "Version streaming (−14 LUFS)"], ["instru", "Instrumentale"], ["tv", "Version TV (sans voix principale)"], ["acap", "A cappella"], ["stems", "Pistes séparées (voix, batterie, basse, instruments)"]].filter((x) => S.kind === "mix" || x[0] === "stream");
    const extrasBox = el("div", {class: "row", style: "gap:14px;flex-wrap:wrap"}, ...EXTRAS.map(([k, label]) => toggle(label, S.extras.includes(k), (on) => { S.extras = on ? S.extras.concat([k]) : S.extras.filter((x) => x !== k); })));
    const saveB = btn("Enregistrer le morceau", {cls: "primary", icon: "save"}, () => { call("studio_export", S.sid, S.extras); toast("Enregistrement du morceau entier…"); });
    const expBox = el("div", {class: "col", style: "gap:8px"});
    const detailBox = el("div");
    const otherB = btn("Autres fichiers", {cls: "sm ghost", icon: "folder"}, () => { stopAudio(); call("studio_close"); S.sid = null; drawPick(); });
    // un morceau fini : seulement le mastering ; on peut le découper en pistes pour tout régler (voix, prod, doubles, effets)
    const masterNote = S.kind === "master" ? el("div", {class: "card row", style: "gap:12px"},
      el("div", {class: "grow col", style: "gap:2px"}, el("b", {text: "Un seul fichier : Moby le masterise"}),
        el("span", {class: "muted small", text: "Pour régler la voix, la prod, et poser des doubles ou des effets, il faut les pistes. Si tu ne les as pas, Moby peut découper ce morceau en voix, batterie, basse et instruments."})),
      btn("Découper et mixer", {cls: "primary", icon: "spark"}, async () => {
        const r = await openSession("mix");
        if (!r) return;
        for (let i = 0; i < 240; i++) {           // les pistes sont chargées en fond : on attend qu'elles soient prêtes
          const st = await call("studio_state", S.sid);
          if (!st || st.error) return;
          if (st.phase === "error") return;
          if (st.tracks && st.tracks.length && (st.phase === "ready" || st.phase === "render")) { splitTrack(st.tracks[0].name); return; }
          await new Promise((ok) => setTimeout(ok, 500));
        }
      })) : null;
    const zeroB = btn("Recommencer à zéro", {cls: "sm ghost", icon: "undo"}, async () => {
      if (!confirmBox("Tout recommencer à zéro ? Les réglages, les doubles et effets posés, et les découpes sont oubliés. Tes fichiers ne sont pas touchés.")) return;
      stopAudio();
      body.textContent = "";
      body.appendChild(el("div", {class: "card row muted", style: "gap:10px"}, el("span", {class: "spin"}), el("span", {text: "On repart de zéro…"})));
      const r = await call("studio_reset", S.sid);
      if (!r || r.error) { toast((r && r.error) || "Impossible de recommencer.", true); S.sid = null; drawPick(); return; }
      S.sid = r.id; S.fields = r.fields; S.kind = r.kind; S.extras = [];
      drawStudio(r); toast("C'est reparti de zéro.");
    });
    body.append(...[prog, player, alertBox, masterNote,
      regCard,
      el("div", {class: "card col", style: "gap:14px"}, el("div", {class: "row"}, el("h2", {text: "Réglages"}), el("div", {class: "spacer"}),
        el("span", {class: "muted small", text: "Tout est réglé automatiquement. Déplie un groupe pour l'ajuster ; double-clic sur un curseur pour le remettre en auto."}), autoB), fieldsBox),
      el("div", {class: "card col", style: "gap:12px"}, el("h2", {text: "Mes réglages"}), presetsBox),
      el("div", {class: "card col", style: "gap:12px"}, el("div", {class: "row"}, el("h2", {text: "Enregistrer"}), el("div", {class: "spacer"}), zeroB, otherB),
        el("p", {class: "muted small", style: "margin:0", text: "Écrit le morceau entier en WAV 24 bits à côté de tes fichiers (le mix, et le master s'il est activé). Tu peux continuer à régler et réenregistrer : rien n'est écrasé."}),
        el("div", {class: "muted small", text: "En plus du mix et du master :"}), extrasBox, el("div", {class: "row"}, saveB), expBox),
      detailBox].filter(Boolean));
    ui = {prog, status, playB, tl, pos, fullInfo, fieldsBox, presetsBox, expBox, detailBox, saveB, regBox, trackBox, alertBox};
    S.tracksInfo = st.tracks || []; S.fx = st.fx_kinds || []; S.roleOpts = st.roles || ROLES;
    S.auto = Object.assign({_sid: S.sid}, st.auto || st.values);
    if (st.resumed && !S.resumedShown) { S.resumedShown = S.sid; toast("Projet repris : tes réglages, doubles et découpages de la dernière fois sont là."); }
    S.hist = [JSON.stringify(st.values)]; S.redo = [];
    S.values = Object.assign({}, st.values);
    drawFields(); drawPresets(); drawRegions(); update(st); tl.view(0, st.dur);
    clearInterval(poll); poll = setInterval(tick, 400);
    const raf = () => { if (!alive || !ui) return; if (S.playing) { ui.tl.draw(); ui.pos.textContent = clock(now()) + " / " + clock(S.dur || 0); } requestAnimationFrame(raf); };
    requestAnimationFrame(raf);
  }
  function fmtV(f, v) {
    if (f.type !== "range") return "";
    const x = f.scale === 1 ? Number(v) : Math.round(Number(v) * 100);
    const s = (f.unit === "dB" && x > 0 ? "+" : "") + (Math.round(x * 10) / 10).toString().replace(".", ",").replace("-", "−");
    return s + (f.unit === "%" ? " %" : " " + f.unit);
  }
  function drawFields() {
    const box = ui.fieldsBox; box.textContent = "";
    const groups = {};
    for (const f of S.fields) (groups[f.group] = groups[f.group] || []).push(f);
    if (S.kind === "mix") groups["Pistes"] = [];
    const order = ["Voix", "Chœurs et doubles", "Prod", "Pistes", "Ensemble", "Mastering", "Nettoyage"];
    for (const g of order.filter((g) => groups[g]).concat(Object.keys(groups).filter((g) => !order.includes(g)))) {
      const fs = groups[g], open = !!S.locks[g];
      const lockB = btn("", {cls: "sm iconbtn ghost", icon: open ? "up" : "down", title: open ? "Replier" : "Déplier"}, () => { S.locks[g] = !open; drawFields(); });
      const mOn = g === "Mastering" ? toggle("", S.values.m_on, (x) => { S.values.m_on = x; send({m_on: x}); drawFields(); }) : null;
      const head = el("div", {class: "row studio-head", style: "gap:8px"}, el("div", {class: "tbl-t", text: g}), mOn, el("div", {class: "spacer"}), lockB);
      head.addEventListener("click", (e) => { if (!e.target.closest("button,label,input")) lockB.click(); });
      const col = el("div", {class: "col studio-group" + (open ? " open" : "") + (open && g === "Pistes" ? " wide" : ""), style: "gap:14px"}, head);
      box.appendChild(col);
      if (g === "Mastering" && S.values.m_on === false) { col.appendChild(el("span", {class: "muted small", text: "Pas de mastering : le mix sort avec 6 dB de marge."})); continue; }
      if (!open) { col.appendChild(el("span", {class: "muted small", text: summary(g, fs)})); continue; }
      if (g === "Pistes") { col.appendChild(tracksStrip()); continue; }
      for (const f of fs) {
        if (f.key === "m_on") continue;
        const v = S.values[f.key];
        if (f.type === "toggle") { col.appendChild(toggle(f.label, v, (x) => { S.values[f.key] = x; send({[f.key]: x}); drawFields(); })); continue; }
        if (f.type === "select") { const h = f.key === "tkey" && S.tonality ? `Auto : ${S.tonality} (détectée sur la prod)` : f.hint; col.appendChild(field(f.label, select(f.options, v, (x) => send({[f.key]: x})), h ? el("span", {class: "muted small", text: h}) : null)); continue; }
        const out = el("output", {text: fmtV(f, v)});
        const k = f.scale === 1 ? 1 : 100;
        const inp = el("input", {type: "range", min: f.min, max: f.max, step: f.step, value: Number(v) * k, "aria-label": f.label});
        const fill = () => inp.style.setProperty("--p", 100 * (inp.value - f.min) / (f.max - f.min) + "%"); fill();
        const moved = S.auto && Math.abs(Number(S.auto[f.key]) - Number(v)) > 1e-6;
        const lab = el("label", {text: f.label + (moved ? " ·" : ""), title: moved ? "Modifié (double-clic sur le curseur : retour à l'automatique)" : ""});
        inp.addEventListener("input", () => { fill(); const x = Number(inp.value) / k; S.values[f.key] = x; out.textContent = fmtV(f, x); later({[f.key]: x}); });
        inp.addEventListener("dblclick", () => { const x = S.auto[f.key]; S.values[f.key] = x; send({[f.key]: x}); drawFields(); });
        col.appendChild(el("div", {class: "col", style: "gap:2px"}, el("div", {class: "slider"}, lab, out, inp),
          f.hint ? el("span", {class: "muted small", text: f.hint + (f.slow ? " — plus long à appliquer." : "")}) : null));
      }
    }
  }
  function summary(g, fs) {
    const moved = fs.filter((f) => f.key in S.auto && f.type === "range" && Math.abs(Number(S.auto[f.key]) - Number(S.values[f.key])) > 1e-6).length;
    if (g === "Pistes") { const n = (S.tracksInfo || []).length, m = Object.values(S.values.tracks || {}).filter((q) => q && (q.gain || q.mute || q.solo || (q.pan !== undefined && q.pan !== null))).length + Object.keys(S.values.roles || {}).length;
      return `${n} piste${n > 1 ? "s" : ""}` + (m ? ` · ${m} réglage${m > 1 ? "s" : ""} à la main` : " · réglées par Moby"); }
    const sel = fs.find((f) => f.type === "select");
    const name = sel ? (sel.options.find((o) => String(o[0]) === String(S.values[sel.key])) || [0, ""])[1] : "";
    return (moved ? `${moved} réglage${moved > 1 ? "s" : ""} modifié${moved > 1 ? "s" : ""}` : "Automatique") + (name ? " · " + name : "");
  }
  // ---- les pistes une par une
  function tracksStrip() {
    const box = el("div", {class: "col", style: "gap:8px"});
    const TR = S.values.tracks || (S.values.tracks = {}), RO = S.values.roles || (S.values.roles = {});
    for (const t of S.tracksInfo) {
      const q = TR[t.name] || (TR[t.name] = {});
      const role = select(S.roleOpts, RO[t.name] || t.role, (v) => { RO[t.name] = v; send({roles: RO}); toast("Rôle changé : cette piste est refaite (quelques secondes)."); });
      role.classList.add("sm");
      const g = el("input", {type: "range", min: -12, max: 12, step: 0.5, value: q.gain || 0, title: "Volume (dB)", style: "width:120px"});
      const gv = el("span", {class: "muted small", style: "width:52px;text-align:right", text: (q.gain > 0 ? "+" : "") + (q.gain || 0) + " dB"});
      const fill = () => g.style.setProperty("--p", 100 * (g.value - -12) / 24 + "%"); fill();
      g.addEventListener("input", () => { fill(); q.gain = Number(g.value); gv.textContent = (q.gain > 0 ? "+" : "") + q.gain + " dB"; later({tracks: TR}); });
      const pan = select([["", "Place auto"], ["-1", "Gauche"], ["-0.5", "Un peu à gauche"], ["0", "Centre"], ["0.5", "Un peu à droite"], ["1", "Droite"]],
        q.pan === undefined || q.pan === null ? "" : String(q.pan), (v) => { if (v === "") delete q.pan; else q.pan = Number(v); send({tracks: TR}); });
      pan.classList.add("sm");
      const mute = btn("", {cls: "sm iconbtn " + (q.mute ? "" : "ghost"), icon: q.mute ? "mute" : "speaker", title: q.mute ? "Piste coupée" : "Couper"}, () => { q.mute = !q.mute; send({tracks: TR}); drawFields(); });
      const solo = btn("S", {cls: "sm " + (q.solo ? "primary" : "ghost"), title: "Écouter cette piste seule"}, () => { q.solo = !q.solo; send({tracks: TR}); drawFields(); });
      box.appendChild(el("div", {class: "track" + (q.mute ? " off" : "")}, el("b", {text: t.name, title: t.name}),
        el("div", {class: "row", style: "gap:6px;flex-wrap:nowrap"}, role, g, gv, pan, mute, solo)));
    }
    return box;
  }
  // ---- découper une prod en pistes (IA) ; installe le modèle la première fois
  async function splitTrack(name) {
    const r = await call("studio_split", S.sid, name);
    if (r && r.need) {
      if (!confirmBox(`Pour découper la prod, Moby doit télécharger « ${r.label} » (${r.size} Mo), une seule fois. On y va ?`)) return;
      await call("ia_install", [r.need]);
      toast("Téléchargement du modèle… le découpage démarre tout seul ensuite.");
      const wait = setInterval(async () => {
        const st = await call("ia_state"); const a = (st || []).find((x) => x.key === r.need);
        if (a && a.installed) { clearInterval(wait); splitTrack(name); }
      }, 2000);
      return;
    }
    if (r && r.ok) toast("Découpage de la prod en cours (batterie, basse, mélodies…).");
  }
  // ---- doubles et effets posés sur la voix
  function drawRegions() {
    if (!ui.regBox) return;
    const box = ui.regBox; box.textContent = "";
    const R = S.values.regions || [];
    if (!R.length) { box.appendChild(el("p", {class: "muted", style: "margin:0", text: "Aucun pour l'instant. Exemple : sélectionne une phrase à renforcer, Moby crée une deuxième voix derrière, un peu décalée et un peu différente."})); return; }
    R.slice().sort((a, b) => a.start - b.start).forEach((r) => {
      const kind = select(S.fx, r.type, (v) => { r.type = v; listenAt(r); send({regions: R}); ui.tl.draw(); });
      kind.classList.add("sm");
      const am = el("input", {type: "range", min: 0, max: 100, step: 5, value: Math.round(r.amount * 100), title: "Quantité", style: "width:140px"});
      const fill = () => am.style.setProperty("--p", am.value + "%"); fill();
      am.addEventListener("input", () => { fill(); r.amount = Number(am.value) / 100; later({regions: R}); });
      am.addEventListener("change", () => listenAt(r));
      box.appendChild(el("div", {class: "track"}, el("b", {text: clock(r.start) + " – " + clock(r.end)}),
        el("div", {class: "row", style: "gap:6px;flex-wrap:nowrap"}, kind, el("span", {class: "muted small", text: "Quantité"}), am,
          btn("Écouter", {cls: "sm ghost", icon: "resume"}, () => { listenAt(r); if (!S.playing) play(); }),
          btn("", {cls: "sm iconbtn ghost", icon: "trash", title: "Retirer"}, () => { S.values.regions = R.filter((x) => x !== r); send({regions: S.values.regions}); drawRegions(); ui.tl.draw(); }))));
    });
  }
  // écouter une zone : le passage calculé commence juste avant, et la lecture repart du début de la zone
  function listenAt(r) {
    const t = Math.max(0, r.start - 1);
    S.jump = t; S.cursor = t;
    call("studio_seek", S.sid, Math.max(0, r.start - 2));
    if (A) { A.o.pause(); A.m.pause(); }
    if (A && !A.full && t >= A.seg0 && t < A.seg0 + A.len - 0.5) { A.o.currentTime = A.m.currentTime = t - A.seg0; if (S.playing) { A.o.play().catch(() => {}); A.m.play().catch(() => {}); } }
  }
  // un curseur qui bouge envoie au plus un réglage toutes les 250 ms ; le moteur ne rend que le dernier
  function later(d) { pend = Object.assign(pend || {}, d); clearTimeout(pendT); pendT = setTimeout(() => { const p = pend; pend = null; send(p); }, 250); }
  function send(d, redraw, noHist) {
    Object.assign(S.values, d);
    if (!noHist) { const snap = JSON.stringify(S.values); if (S.hist[S.hist.length - 1] !== snap) { S.hist.push(snap); if (S.hist.length > 200) S.hist.shift(); S.redo = []; } }
    call("studio_set", S.sid, d);
    // le passage recalculé suit ce que tu écoutes : sinon on entendrait le refrain alors qu'on règle le couplet
    const t = now();
    if (last && S.dur && (t < last.seg[0] || t > last.seg[1] - 1.5)) { S.jump = t; call("studio_seek", S.sid, Math.max(0, t - 2)); }
    ui.status.textContent = "Rendu…";
    if (redraw) drawFields();
  }
  async function drawPresets() {
    const box = ui.presetsBox; box.textContent = "";
    const list = (await call("studio_presets")) || [];
    let pick = list.length ? list[0].id : "";
    if (list.length) {
      const s = select(list.map((p) => [p.id, p.name]), pick, (v) => { pick = v; }); s.style.minWidth = "200px";
      box.append(s,
        btn("Appliquer", {cls: "sm"}, () => { const p = list.find((x) => x.id === pick); if (p) { send(Object.fromEntries(Object.entries(p.values).filter(([k]) => k in S.values)), true); toast(`Réglage « ${p.name} » appliqué.`); } }),
        btn("Exporter", {cls: "sm ghost", icon: "folder", title: "Copier ce réglage dans un dossier (pour le partager ou le garder)"}, async () => { const r = await call("studio_preset_export", pick); if (r) toast("Réglage exporté."); }),
        btn("", {cls: "sm iconbtn ghost", icon: "trash", title: "Supprimer ce réglage"}, async () => { await call("studio_preset_delete", pick); drawPresets(); }));
    } else box.appendChild(el("span", {class: "muted small", text: "Aucun réglage enregistré pour l'instant."}));
    const name = el("input", {class: "input", placeholder: "Nom du réglage (ex. : Rap sombre)", style: "width:220px"});
    box.append(el("div", {class: "spacer"}), name,
      btn("Enregistrer mes réglages", {cls: "sm", icon: "save"}, async () => { if (!name.value.trim()) { name.focus(); return toast("Donne un nom à ce réglage.", true); } await call("studio_preset_save", name.value, S.values); toast("Réglage enregistré."); drawPresets(); }),
      btn("Importer", {cls: "sm ghost", icon: "download"}, async () => { const r = await call("studio_preset_import"); if (r && r.error) toast(r.error, true); else if (r) { toast("Réglage importé."); drawPresets(); } }));
  }

  // ---------------------------------------------------------------- lecture en boucle, sans coupure quand le rendu change
  // ---------------------------------------------------------------- lecture : morceau entier si prêt, sinon le passage en boucle
  function stopAudio() { S.playing = false; if (A) { A.o.pause(); A.m.pause(); } if (R) R.pause(); A = null; last = null; }
  // référence : un autre morceau, au même volume que ton rendu ; elle joue à la place (son refrain), le Studio reste en pause dessous
  function vol() {
    if (!A) return; A.o.volume = S.ab === "orig" ? 1 : 0; A.m.volume = S.ab === "moby" ? 1 : 0;
    if (R) { if (S.ab === "ref" && S.playing) { A.o.volume = A.m.volume = 0; R.play().catch(() => {}); } else R.pause(); }
  }
  function now() { if (!A) return S.cursor || 0; return (A.full ? 0 : A.seg0) + A.m.currentTime; }
  function play() { if (!A) return; stopSound(); S.playing = true; A.o.currentTime = A.m.currentTime; A.o.play().catch(() => {}); A.m.play().catch(() => {}); vol(); playIcon(ui.playB, true); }
  function pause() { S.cursor = now(); S.playing = false; if (A) { A.o.pause(); A.m.pause(); } if (R) R.pause(); playIcon(ui.playB, false); }
  function sources(st) {
    const u = st.urls || {};
    if (st.full && st.full.ready && u.full_moby) return {full: true, o: u.full_orig, m: u.full_moby, seg0: 0, len: st.dur};
    if (u.moby) return {full: false, o: u.orig, m: u.moby, seg0: st.seg[0], len: st.seg[1] - st.seg[0]};
    return null;
  }
  // on change de fichiers sans couper : le nouveau démarre au même endroit du morceau, puis l'ancien s'arrête
  function swap(src) {
    if (!src) return;
    if (A && A.mu === src.m && A.ou === src.o) return;
    if (S.pending === src.m) return;
    S.pending = src.m;
    const mk = (u) => { const a = new Audio(u); a.loop = !src.full; a.preload = "auto"; return a; };
    const o = mk(src.o), m = mk(src.m);
    let n = 0;
    const go = () => {
      if (++n < 2 || S.pending !== src.m) return;
      S.pending = null;
      let t = S.jump !== undefined ? S.jump : now();
      S.jump = undefined;
      let rel = t - src.seg0;
      if (rel < 0 || rel > src.len - 0.05) rel = 0;
      o.currentTime = m.currentTime = rel;
      const old = A;
      A = {o, m, ou: src.o, mu: src.m, full: src.full, seg0: src.seg0, len: src.len};
      vol();
      if (S.playing) { o.play().catch(() => {}); m.play().catch(() => {}); }
      if (old) { old.o.pause(); old.m.pause(); }
      m.addEventListener("ended", () => { if (A && A.m === m) { pause(); S.cursor = 0; } });
    };
    o.addEventListener("canplaythrough", go, {once: true}); m.addEventListener("canplaythrough", go, {once: true});
    o.load(); m.load();
  }
  // aller à un endroit : dans le morceau entier s'il est prêt, sinon on fait calculer le passage qui commence là
  function jump(t) {
    t = Math.max(0, Math.min(S.dur - 0.1, t));
    S.cursor = t;
    if (A && A.full) { A.o.currentTime = A.m.currentTime = t; return; }
    if (A && t >= A.seg0 && t < A.seg0 + A.len - 0.5) { A.o.currentTime = A.m.currentTime = t - A.seg0; return; }
    S.jump = t;
    call("studio_seek", S.sid, Math.max(0, t - 1)); ui.status.textContent = "Calcul de ce passage…";
  }

  // ---------------------------------------------------------------- vue en pistes : une ligne par piste, zoom, défilement
  function timeline() {
    const box = el("div", {class: "tl"});
    const ruler = el("canvas", {class: "tl-ruler", height: 26});
    const lanesBox = el("div", {class: "tl-lanes"});
    box.append(el("div", {class: "tl-row"}, el("div", {class: "tl-name"}), ruler), lanesBox);
    let v0 = 0, v1 = 1, lanes = [], peaksT = null, drag = null;
    const W = () => Math.max(200, Math.round(ruler.getBoundingClientRect().width || 900));
    const tOf = (e, c) => { const b = c.getBoundingClientRect(); return v0 + (e.clientX - b.left) / b.width * (v1 - v0); };
    const xOf = (t, w) => (t - v0) / (v1 - v0) * w;
    function build() {
      lanesBox.textContent = ""; lanes = [];
      const info = S.kind === "mix" ? (S.tracksInfo || []) : [{name: (S.files[0] || "").split(/[\\/]/).pop(), role: ""}];
      for (const t of info) {
        const cv = el("canvas", {class: "tl-lane", height: 44});
        const isVoice = t.role === "lead";
        const TR = S.values.tracks || (S.values.tracks = {});
        const q = () => TR[t.name] || (TR[t.name] = {});
        const mB = S.kind === "mix" ? btn("M", {cls: "sm tl-b" + (q().mute ? " on" : ""), title: "Couper cette piste"}, () => { q().mute = !q().mute; send({tracks: TR}); build(); draw(); }) : null;
        const sB = S.kind === "mix" ? btn("S", {cls: "sm tl-b" + (q().solo ? " on" : ""), title: "Écouter cette piste seule"}, () => { q().solo = !q().solo; send({tracks: TR}); build(); draw(); }) : null;
        const roleName = ((S.roleOpts || []).find((r) => r[0] === t.role) || [0, ""])[1];
        const cutB = S.kind === "mix" && (t.role === "beat" || t.role === "inst") && !/ · /.test(t.name) ? btn("Découper", {cls: "sm tl-b", title: "Découper cette prod en batterie, basse, guitare, piano, autres instruments et voix (IA)"}, () => splitTrack(t.name)) : null;
        const name = el("div", {class: "tl-name", title: t.name}, el("b", {text: t.name.replace(/\.[^.]+$/, "")}), el("div", {class: "row", style: "gap:4px;flex-wrap:nowrap"},
          el("span", {class: "muted small", text: roleName}), el("div", {class: "spacer"}), cutB, mB, sB));
        const row = el("div", {class: "tl-row" + (isVoice ? " voice" : "") + (S.kind === "mix" && q().mute ? " off" : "")}, name, cv);
        lanesBox.appendChild(row);
        lanes.push({t, cv, v: [], isVoice});
        cv.addEventListener("mousedown", (e) => {
          const lane = lanes.find((l) => l.cv === cv), t = tOf(e, cv);
          if (lane.isVoice) {                            // sur une zone : on la déplace (milieu) ou on l'étire (bords)
            const px = (v1 - v0) / Math.max(1, cv.getBoundingClientRect().width) * 7;
            const r = (S.values.regions || []).slice().reverse().find((z) => t >= z.start - px && t <= z.end + px);
            if (r) {
              const mode = Math.abs(t - r.start) <= px ? "start" : Math.abs(t - r.end) <= px ? "end" : "move";
              drag = {lane, edit: r.id, mode, t0: t, s0: r.start, e0: r.end, ns: r.start, ne: r.end, moved: false};
              return;
            }
          }
          drag = {lane, a: t, b: t, moved: false};
        });
        cv.addEventListener("mousemove", (e) => {
          if (drag || !lanes.find((l) => l.cv === cv).isVoice) return;
          const t = tOf(e, cv), px = (v1 - v0) / Math.max(1, cv.getBoundingClientRect().width) * 7;
          const r = (S.values.regions || []).find((z) => t >= z.start - px && t <= z.end + px);
          cv.style.cursor = !r ? "crosshair" : (Math.abs(t - r.start) <= px || Math.abs(t - r.end) <= px) ? "ew-resize" : "grab";
        });
      }
      fetchPeaks();
    }
    window.addEventListener("mousemove", S.tlMove = (e) => {
      if (!drag) return;
      if (drag.edit) {
        const t = tOf(e, drag.lane.cv), d = t - drag.t0, dur = S.dur || 1;
        if (Math.abs(d) > (v1 - v0) * 0.003) drag.moved = true;
        if (drag.mode === "move") { const len = drag.e0 - drag.s0; drag.ns = Math.max(0, Math.min(dur - len, drag.s0 + d)); drag.ne = drag.ns + len; }
        else if (drag.mode === "start") drag.ns = Math.max(0, Math.min(drag.e0 - 0.3, drag.s0 + d));
        else drag.ne = Math.min(dur, Math.max(drag.s0 + 0.3, drag.e0 + d));
        draw();
        return;
      }
      drag.b = tOf(e, drag.lane.cv);
      if (Math.abs(drag.b - drag.a) > (v1 - v0) * 0.005) drag.moved = true;
      draw();
    });
    window.addEventListener("mouseup", S.tlUp = () => {
      if (!drag) return;
      const d = drag; drag = null;
      if (d.edit) {
        if (!d.moved) { jump(d.t0); draw(); return; }
        const r = (S.values.regions || []).find((z) => z.id === d.edit);
        if (!r) { draw(); return; }
        r.start = Math.round(d.ns * 100) / 100; r.end = Math.round(d.ne * 100) / 100;
        S.values.regions = S.values.regions.slice();
        send({regions: S.values.regions}); drawRegions(); listenAt(r); draw();
        return;
      }
      if (!d.moved) { jump(d.a); draw(); return; }
      const a = Math.max(0, Math.min(d.a, d.b)), b = Math.min(S.dur, Math.max(d.a, d.b));
      if (!d.lane.isVoice) { toast("Les doubles et effets se posent sur une ligne de voix principale.", true); draw(); return; }
      if (b - a < 0.3) { draw(); return; }
      const r = {id: Date.now().toString(36), start: Math.round(a * 100) / 100, end: Math.round(b * 100) / 100, type: "double", amount: 0.6};
      S.values.regions = (S.values.regions || []).concat([r]);
      send({regions: S.values.regions}); drawRegions();
      listenAt(r); draw();
      toast("Deuxième voix posée. Change le type ou la quantité dans « Doubles et effets ».");
    });
    ruler.addEventListener("click", (e) => jump(tOf(e, ruler)));
    box.addEventListener("wheel", (e) => {
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        const c = lanes[0] ? lanes[0].cv : ruler, t = tOf(e, c);
        zoomAt(t, e.deltaY > 0 ? 1.25 : 0.8);
      } else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
        e.preventDefault();
        const d = (e.deltaX || e.deltaY) / 800 * (v1 - v0);
        view(v0 + d, v1 + d);
      }
    }, {passive: false});
    function zoomAt(t, f) { const a = t - (t - v0) * f, b = t + (v1 - t) * f; view(a, b); }
    function view(a, b) {
      const d = S.dur || 1, len = Math.max(1, Math.min(d, b - a));
      a = Math.max(0, Math.min(d - len, a)); v0 = a; v1 = a + len;
      draw(); clearTimeout(peaksT); peaksT = setTimeout(fetchPeaks, 120);
    }
    async function fetchPeaks() {
      if (!S.sid || !S.dur) return;
      const w = W();
      const r = await call("studio_peaks", S.sid, v0, v1, w);
      if (!r || !r.length) return;
      r.forEach((p, i) => { if (lanes[i]) { lanes[i].v = p.v; lanes[i].pv = [v0, v1]; } });
      draw();
    }
    function draw() {
      const css = getComputedStyle(document.body), ac = css.getPropertyValue("--accent").trim() || "#6a45f5",
        mu = css.getPropertyValue("--muted").trim() || "#888", tx = css.getPropertyValue("--text").trim() || "#000";
      const w = W();
      // règle : graduations adaptées au zoom, passage calculé en boucle, tête de lecture
      ruler.width = w; const g = ruler.getContext("2d"); g.clearRect(0, 0, w, 26);
      const span = v1 - v0, steps = [0.5, 1, 2, 5, 10, 15, 30, 60];
      const st = steps.find((s) => span / s <= 12) || 60;
      g.fillStyle = mu; g.font = "11px Inter, sans-serif";
      for (let t = Math.ceil(v0 / st) * st; t <= v1; t += st) { const x = xOf(t, w); g.fillRect(x, 16, 1, 10); g.fillText(clock(t) + (st < 1 ? "," + Math.round((t % 1) * 10) : ""), x + 3, 12); }
      if (last && !(A && A.full)) { g.fillStyle = "rgba(255,140,30,.35)"; g.fillRect(xOf(last.seg[0], w), 20, xOf(last.seg[1], w) - xOf(last.seg[0], w), 6); }
      const ph = xOf(now(), w);
      for (const L of lanes) {
        const c = L.cv; c.width = w; const h = c.height, q = c.getContext("2d"); q.clearRect(0, 0, w, h);
        if (L.v.length && L.pv) {
          const [p0, p1] = L.pv, n = L.v.length;
          q.fillStyle = L.isVoice ? ac : mu;
          for (let i = 0; i < n; i++) {
            const t = p0 + (i + 0.5) / n * (p1 - p0); if (t < v0 || t > v1) continue;
            const x = xOf(t, w), hh = Math.max(1, L.v[i] * (h - 6));
            q.fillRect(x, (h - hh) / 2, Math.max(1, w / n * (v1 - v0) / (p1 - p0)), hh);
          }
        }
        if (L.isVoice) for (const r0 of (S.values.regions || [])) {
          const r = drag && drag.edit === r0.id ? Object.assign({}, r0, {start: drag.ns, end: drag.ne}) : r0;
          const a = xOf(r.start, w), b = xOf(r.end, w); if (b < 0 || a > w) continue;
          q.fillStyle = "rgba(255,170,60,.25)"; q.fillRect(a, 0, b - a, h); q.fillStyle = "rgba(255,140,30,.95)"; q.fillRect(a, 0, b - a, 3);
          q.fillStyle = tx; q.font = "600 10px Inter, sans-serif"; q.fillText(((S.fx || []).find((k) => k[0] === r.type) || [0, r.type])[1].split(" (")[0], a + 4, 14);
        }
        if (drag && drag.lane === L && drag.moved) { const a = xOf(Math.min(drag.a, drag.b), w), b = xOf(Math.max(drag.a, drag.b), w); q.fillStyle = "rgba(120,120,255,.25)"; q.fillRect(a, 0, b - a, h); q.strokeStyle = ac; q.strokeRect(a, 1, b - a, h - 2); }
        if (ph >= 0 && ph <= w) { q.fillStyle = tx; q.fillRect(ph, 0, 2, h); }
      }
      if (ph >= 0 && ph <= w) { g.fillStyle = tx; g.fillRect(ph, 0, 2, 26); }
    }
    // la vue suit la lecture quand la tête sort de l'écran
    function follow() { if (S.playing) { const t = now(); if (t > v1 - (v1 - v0) * 0.02 || t < v0) view(t - (v1 - v0) * 0.05, t + (v1 - v0) * 0.95); } }
    return {el: box, build, draw, view: (a, b) => view(a, b), zoom: (f) => zoomAt(S.playing ? now() : (v0 + v1) / 2, f), follow};
  }
  function update(st) {
    if (!ui) return;
    S.dur = st.dur; last = st;
    if (st.tonality && st.tonality !== S.tonality) { S.tonality = st.tonality; }
    const sig = (st.tracks || []).map((t) => t.name + t.role).join("|");
    if (st.tracks && sig !== S.tracksSig) { S.tracksSig = sig; S.tracksInfo = st.tracks; drawFields(); if (ui.built) ui.tl.build(); }
    if (st.phase === "error") { ui.prog.textContent = ""; ui.prog.append(el("b", {text: st.error})); ui.prog.classList.remove("hidden"); return; }
    const preparing = st.phase === "prepare" || st.done < 0;
    ui.prog.classList.toggle("hidden", !preparing);
    if (preparing) { ui.prog.textContent = ""; ui.prog.append(el("div", {class: "row", style: "gap:10px"}, el("span", {class: "spin"}), el("b", {text: st.text || "Préparation…"})), el("div", {class: "bar"}, el("i", {style: `width:${st.pct}%`})),
      el("p", {class: "muted small", style: "margin:0", text: "Le Studio écoute tout le morceau une fois (nettoyage des voix, équilibre, tempo). Ensuite chaque réglage s'entend en quelques secondes."})); }
    if (!ui.built && st.done >= 0) { ui.built = true; ui.tl.build(); ui.tl.view(0, st.dur); }
    swap(sources(st));
    const sp = st.split;
    if (sp && sp.state === "running") ui.fullInfo.textContent = `${sp.text}`;
    else if (sp && sp.state !== S.splitSeen && sp.state !== "running") { S.splitSeen = sp.state; toast(sp.text, sp.state === "error"); }
    if (!(sp && sp.state === "running")) ui.fullInfo.textContent = st.full && st.full.ready ? "Morceau entier prêt : écoute où tu veux" : st.done >= 0 ? `Morceau entier en calcul… ${st.full ? st.full.pct : 0} % (en attendant : le passage en boucle)` : "";
    ui.status.style.color = st.render_error ? "var(--bad)" : "";
    ui.status.textContent = st.render_error ? st.render_error : st.done < st.gen ? (st.phase === "render" ? "Rendu… " + (st.text || "") : "Rendu…") : st.done >= 0 ? `À jour · ${(st.ms / 1000).toFixed(1).replace(".", ",")} s` : "";
    ui.pos.textContent = clock(now()) + " / " + clock(st.dur);
    ui.tl.draw();
    // ce qu'un ingé son te signalerait sur le passage écouté
    const asig = JSON.stringify(st.alerts || []);
    if (asig !== ui.alertSig) {
      ui.alertSig = asig; ui.alertBox.textContent = "";
      if ((st.alerts || []).length) ui.alertBox.appendChild(el("div", {class: "card col", style: "gap:6px"}, el("h2", {text: "À surveiller"}),
        ...st.alerts.map(([lvl, msg]) => el("div", {class: "row", style: "gap:8px;align-items:flex-start"},
          el("span", {style: `width:8px;height:8px;border-radius:50%;margin-top:7px;flex:none;background:${lvl === "bad" ? "var(--bad)" : lvl === "warn" ? "#e8a33d" : "var(--muted)"}`}),
          el("span", {text: msg})))));
    }
    const e = st.export;
    ui.saveB.disabled = !!(e && e.state === "running") || st.done < 0;
    ui.expBox.textContent = "";
    if (e) {
      if (e.state === "running") ui.expBox.append(el("div", {class: "row", style: "gap:10px"}, el("span", {class: "spin"}), el("span", {text: e.text})), el("div", {class: "bar"}, el("i", {style: `width:${e.pct}%`})));
      else if (e.state === "error") ui.expBox.append(el("b", {class: "bad", text: e.text}));
      else for (const p of e.paths) ui.expBox.append(el("div", {class: "row"}, el("b", {text: p.split(/[\\/]/).pop()}), el("div", {class: "spacer"}),
        btn("Dossier", {cls: "sm ghost", icon: "folder"}, () => call("reveal", p))));
      if (e.state === "done" && e.master) ui.expBox.append(el("span", {class: "muted small", text: `Master : ${String(e.master.lufs).replace(".", ",").replace("-", "−")} LUFS, crête après AAC ${String(e.master.tp).replace(".", ",").replace("-", "−")} dBTP.`}));
    }
    if (st.detail && st.detail.length && !ui.detailShown) {
      ui.detailShown = true;
      const d = el("details", {class: "card"}, el("summary", {text: "Ce que Moby a fait sur chaque piste"}));
      d.appendChild(tableEl({title: "", head: ["Piste", "Rôle", "Volume d'origine", "Réglage", "Traitement"], rows: st.detail}));
      ui.detailBox.appendChild(d);
    }
  }
  async function tick() {
    if (!alive || !S.sid) return;
    const st = await call("studio_state", S.sid);
    if (!st) { clearInterval(poll); S.sid = null; drawPick(); return; }
    if (S.playing) { ui.tl.follow(); ui.tl.draw(); if (ui.pos) ui.pos.textContent = clock(now()) + " / " + clock(S.dur || 0); }
    update(st);
  }
  function undo(back) {
    const from = back ? S.hist : S.redo, to = back ? S.redo : S.hist;
    if (back ? S.hist.length < 2 : !S.redo.length) return toast(back ? "Rien à annuler." : "Rien à rétablir.");
    if (back) to.push(from.pop()); else to.push(from.pop());
    const v = JSON.parse(S.hist[S.hist.length - 1]);
    S.values = v; send(v, true, true); drawRegions(); if (ui.built) ui.tl.build();
    toast(back ? "Annulé." : "Rétabli.");
  }
  const key = (e) => {
    if (S.sid && (e.ctrlKey || e.metaKey) && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) {
      if (e.key === "z" || e.key === "Z") { e.preventDefault(); undo(!e.shiftKey); return; }
      if (e.key === "y" || e.key === "Y") { e.preventDefault(); undo(false); return; }
    }
    if (e.code === "Space" && S.sid && !/INPUT|SELECT|TEXTAREA|BUTTON/.test(document.activeElement.tagName)) { e.preventDefault(); S.playing ? pause() : play(); } };
  document.addEventListener("keydown", key);

  if (S.sid) call("studio_state", S.sid).then((st) => { if (st) drawStudio(st); else { S.sid = null; drawPick(); } });
  else if (S.autoOpen && S.files.length) { S.autoOpen = false; openSession(); }
  else drawPick();
  return {
    leave() { alive = false; clearInterval(poll); pause(); document.removeEventListener("keydown", key); if (S.tlUp) window.removeEventListener("mouseup", S.tlUp); if (S.tlMove) window.removeEventListener("mousemove", S.tlMove); },
    drop(paths) { if (!S.sid && S.dropAdd) S.dropAdd(paths); },
  };
};

PAGES.sounddesign = (root) => {
  const S = SAVED.sounddesign || (SAVED.sounddesign = {sid: null, video: null});
  root.appendChild(pageHead("audio", "Sound design IA", "L'IA regarde ta vidéo et invente les ambiances, bruitages, transitions et basses qui collent à l'image. Tout se passe sur ton ordinateur.",
    "spark", btn("Audio", {cls: "sm ghost", icon: "back"}, () => go("fam:audio"))));
  const body = el("div", {class: "col", style: "gap:18px"});
  root.appendChild(body);
  let alive = true, poll = null, st = null, plan = null, vocab = null, ui = {}, sendT = null, shownPhase = "", modelWait = null;
  const KIND = {amb: "Ambiance", fx: "Bruitage"};

  // ---------------------------------------------------------------- modèles à installer
  function modelsCard(models, after) {
    const missing = models.filter((m) => !m.ok);
    if (!missing.length) return null;
    const total = missing.reduce((a, m) => a + m.size, 0);
    const info = el("span", {class: "muted small", text: ""});
    const b = btn(`Installer (${total >= 1000 ? (total / 1000).toFixed(1).replace(".", ",") + " Go" : total + " Mo"})`, {cls: "primary sm", icon: "download"}, async () => {
      b.disabled = true;
      await call("ia_install", missing.map((m) => m.key));
      info.textContent = "Téléchargement… tu peux faire autre chose, ça continue en fond.";
      clearInterval(modelWait);
      modelWait = setInterval(async () => {
        const all = await call("ia_state"); if (!all) return;
        const left = missing.filter((m) => !(all.find((x) => x.key === m.key) || {}).installed);
        if (!left.length) { clearInterval(modelWait); toast("Modèles installés."); if (alive && after) after(); }
      }, 2000);
    });
    return el("div", {class: "card col", style: "gap:8px"}, el("h2", {text: "À installer une seule fois"}),
      ...missing.map((m) => el("div", {class: "row", style: "gap:8px"}, icon("download", 15), el("span", {text: `${m.label} · ${m.size >= 1000 ? (m.size / 1000).toFixed(1).replace(".", ",") + " Go" : m.size + " Mo"}`}))),
      el("p", {class: "muted small", style: "margin:0", text: "La reconnaissance d'image (CLIP) sert à l'analyse, Stable Audio 3 SFX invente les sons. Ils restent sur ton ordinateur."}),
      el("div", {class: "row"}, b, info));
  }

  // ---------------------------------------------------------------- 1. choisir la vidéo
  async function drawPick() {
    body.textContent = "";
    const bigI = el("div", {class: "big"}); bigI.appendChild(icon("plus", 28));
    const drop = el("div", {class: "drop", tabindex: "0"}, bigI, el("div", null, el("h2", {text: "Glisse une vidéo"}),
      el("p", {class: "muted", style: "margin:4px 0 0", text: "Un clip, un court-métrage, une pub, un reel : Moby repère les plans, ce qu'il y a à l'image, et propose les sons."})));
    drop.addEventListener("click", async () => { const p = await call("sd_pick"); if (p) open(p); });
    drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); drop.click(); } });
    body.appendChild(drop);
    const models = await call("sd_models");
    const mc = models && modelsCard(models, drawPick);
    if (mc) body.appendChild(mc);
    body.appendChild(el("div", {class: "card col", style: "gap:6px"}, el("h2", {text: "Comment ça marche"}),
      el("p", {class: "muted", style: "margin:0", text: "1. Moby analyse la vidéo : coupes, mouvements, lieux et objets. 2. Tu vois chaque plan avec les sons proposés : garde, retire, ajoute. 3. L'IA crée chaque son, Moby les cale sur l'image, ajoute des whooshs sur les coupes, des impacts et des basses propres. 4. Tu écoutes, tu enregistres, ou tu règles tout piste par piste dans le Studio."})));
  }
  async function open(path) {
    S.video = path;
    body.textContent = "";
    body.appendChild(el("div", {class: "card row muted", style: "gap:10px"}, el("span", {class: "spin"}), el("span", {text: "Ouverture…"})));
    const r = await call("sd_open", path);
    if (!r || r.error) { toast((r && r.error) || "Impossible d'ouvrir cette vidéo.", true); drawPick(); return; }
    if (r.need) { body.textContent = ""; body.appendChild(modelsCard(r.need, () => open(path))); return; }
    S.sid = r.id; shownPhase = ""; start(r);
  }

  // ---------------------------------------------------------------- 2. suivi de la session
  function start(r) { show(r); clearInterval(poll); poll = setInterval(tick, 700); }
  async function tick() {
    if (!alive || !S.sid) return;
    const r = await call("sd_state", S.sid);
    if (!r) { clearInterval(poll); S.sid = null; drawPick(); return; }
    show(r);
  }
  function show(r) {
    st = r;
    if (r.phase === "error") { clearInterval(poll); body.textContent = ""; body.appendChild(el("div", {class: "card col", style: "gap:10px"}, el("b", {text: r.error}),
      el("div", null, btn("Choisir une autre vidéo", {cls: "sm"}, () => { S.sid = null; drawPick(); })))); return; }
    if (r.phase === "analyse") {
      if (shownPhase !== "analyse") { shownPhase = "analyse"; body.textContent = ""; ui.an = el("div", {class: "card col", style: "gap:10px"}); body.appendChild(ui.an); }
      ui.an.textContent = "";
      ui.an.append(el("div", {class: "row", style: "gap:10px"}, el("span", {class: "spin"}), el("b", {text: r.text || "Analyse…"})), el("div", {class: "bar"}, el("i", {style: `width:${r.pct}%`})),
        el("span", {class: "muted small", text: r.name}));
      return;
    }
    if (!plan || shownPhase === "analyse" || shownPhase === "") { plan = JSON.parse(JSON.stringify(r.plan)); drawPlan(); }
    shownPhase = r.phase;
    updateRun();
  }

  // ---------------------------------------------------------------- 3. le plan modifiable
  function send() { clearTimeout(sendT); sendT = setTimeout(() => call("sd_set", S.sid, plan).then((r) => r && (st = r) && updateRun()), 250); }
  function drawPlan() {
    body.textContent = "";
    ui = {};
    // lecteur : la vidéo d'origine, puis l'aperçu avec le nouveau son
    ui.vid = el("video", {controls: "", preload: "metadata", style: "width:100%;max-height:52vh;border-radius:14px;background:#000"});
    ui.vid.src = st.preview_url || st.video_url;
    ui.which = seg([["new", "Nouveau son"], ["orig", "Son d'origine"]], st.preview_url ? "new" : "orig", (v) => swapVideo(v));
    ui.which.classList.add("sm");
    ui.res = el("div", {class: "col", style: "gap:10px"});
    body.appendChild(el("div", {class: "card col", style: "gap:10px"}, el("div", {class: "row"}, el("h2", {text: st.name}), el("div", {class: "spacer"}), ui.which,
      btn("Recommencer à zéro", {cls: "sm ghost", icon: "undo"}, async () => {
        if (st.phase === "generate") return toast("Attends la fin de la création, ou arrête-la.", true);
        if (!confirmBox("Revenir aux propositions de départ ? Tes choix de sons et le son créé sont oubliés (rien n'est effacé de ton disque).")) return;
        const r = await call("sd_reset", S.sid); if (r) { st = r; plan = JSON.parse(JSON.stringify(r.plan)); drawPlan(); toast("C'est reparti de zéro."); }
      }),
      btn("Autre vidéo", {cls: "sm ghost", icon: "folder"}, async () => { await call("sd_close"); S.sid = null; plan = null; clearInterval(poll); drawPick(); })), ui.vid, ui.res));
    // options générales
    const o = plan.options;
    const opt = (k, label) => toggle(label, o[k], (v) => { o[k] = v; send(); });
    const amt = rangeField({label: "Présence des sons", min: 0, max: 100, step: 5}, Math.round(o.amount * 100), (v) => { o.amount = v / 100; send(); });
    body.appendChild(el("div", {class: "card col", style: "gap:12px"}, el("h2", {text: "Pour toute la vidéo"}),
      el("div", {class: "row", style: "gap:18px;flex-wrap:wrap"}, plan.has_audio ? opt("keep_orig", "Garder le son d'origine") : null,
        opt("transitions", "Whooshs sur les coupes"), opt("impacts", "Impacts sur les grosses coupes"), opt("sub", "Basses (sub) sous les impacts"), opt("drone", "Nappe grave de fond (ciné)")),
      amt, el("p", {class: "muted small", style: "margin:0", text: `${plan.cuts.length} coupe${plan.cuts.length > 1 ? "s" : ""} repérée${plan.cuts.length > 1 ? "s" : ""}. Les bruitages se calent sur les mouvements forts de chaque plan.`})));
    // les plans
    const list = el("div", {class: "col", style: "gap:10px"});
    plan.scenes.forEach((sc, k) => list.appendChild(sceneCard(sc, k)));
    body.appendChild(el("div", {class: "card col", style: "gap:12px"}, el("div", {class: "row"}, el("h2", {text: "Plan par plan"}), el("div", {class: "spacer"}),
      el("span", {class: "muted small", text: "Clique un son pour l'activer ou l'enlever"})), list));
    // lancer
    ui.go = btn("Créer le son", {cls: "primary", icon: "spark"}, async () => {
      clearTimeout(sendT); await call("sd_set", S.sid, plan);
      const r = await call("sd_start", S.sid);
      if (r && r.need) { body.prepend(modelsCard(r.need, () => ui.go.click())); return; }
      if (r) show(r);
    });
    ui.stop = btn("Arrêter", {cls: "sm ghost", icon: "cancel"}, () => call("sd_stop", S.sid));
    ui.prog = el("div", {class: "col", style: "gap:8px;flex:1"});
    body.appendChild(el("div", {class: "card col", style: "gap:10px"}, el("div", {class: "row", style: "gap:12px"}, ui.prog, ui.stop, ui.go),
      el("span", {class: "muted small", text: st.credit})));
    updateRun();
  }
  function swapVideo(v) {
    if (!ui.vid) return;
    const t = ui.vid.currentTime, playing = !ui.vid.paused;
    ui.vid.src = v === "new" && st.preview_url ? st.preview_url : st.video_url;
    ui.vid.addEventListener("loadedmetadata", () => { ui.vid.currentTime = t; if (playing) ui.vid.play().catch(() => {}); }, {once: true});
  }
  function sceneCard(sc, k) {
    const chips = el("div", {class: "row", style: "gap:6px;flex-wrap:wrap"});
    const drawChips = () => {
      chips.textContent = "";
      for (const it of sc.sounds) {
        const c = el("button", {type: "button", class: "sdchip" + (it.on ? " on" : "") + (it.kind === "amb" ? " amb" : ""), title: `${KIND[it.kind]} · ${it.prompt}`},
          el("span", {class: "k", text: it.kind === "amb" ? "Amb." : "Bruit."}), el("span", {text: it.label}));
        c.addEventListener("click", () => { it.on = !it.on; drawChips(); send(); });
        chips.appendChild(c);
        if (it.on && st.result) chips.appendChild(btn("", {cls: "sm iconbtn ghost", icon: "retry", title: "Une autre version de ce son (au prochain « Créer le son »)"}, () => { it.seed = (it.seed || 1) + 7; send(); toast(`« ${it.label} » : une autre version sera créée.`); }));
      }
      chips.appendChild(btn("Ajouter", {cls: "sm ghost", icon: "plus"}, () => addSound(sc, drawChips)));
    };
    drawChips();
    const img = el("img", {src: sc.thumb, alt: "", class: "sdthumb", title: "Voir ce plan"});
    img.addEventListener("click", () => { if (ui.vid) { ui.vid.currentTime = sc.a + 0.05; ui.vid.play().catch(() => {}); } });
    const mv = sc.events.length ? ` · ${sc.events.length} mouvement${sc.events.length > 1 ? "s" : ""}` : "";
    return el("div", {class: "sdscene"}, img, el("div", {class: "col", style: "gap:8px;min-width:0"},
      el("div", {class: "row", style: "gap:8px"}, el("b", {text: `Plan ${k + 1}`}), el("span", {class: "muted small", text: `${clock(sc.a)} – ${clock(sc.b)}${mv}`})), chips));
  }
  async function addSound(sc, redraw) {
    vocab = vocab || await call("sd_vocab");
    if (!vocab) return;
    const box = el("div", {class: "col", style: "gap:8px"});
    const kind = seg([["amb", "Ambiance"], ["fx", "Bruitage"]], "fx", (v) => { cur = v; fill(); });
    let cur = "fx";
    const pick = el("select", {class: "select"});
    const fill = () => { pick.textContent = ""; pick.appendChild(el("option", {value: "", text: "Choisir dans la liste…"})); for (const v of vocab[cur]) pick.appendChild(el("option", {value: v.id, text: v.label})); };
    fill();
    const txt = el("input", {type: "text", class: "input", placeholder: "…ou décris le son en anglais : glass breaking, heavy rain on a car roof", maxlength: 200});
    const ok = btn("Ajouter", {cls: "primary sm"}, () => {
      const v = vocab[cur].find((x) => x.id === pick.value);
      const t = txt.value.trim();
      if (!v && !t) { toast("Choisis un son ou décris-le.", true); return; }
      const item = v ? {id: v.id, kind: cur, label: v.label, prompt: v.prompt, score: 0, on: true, seed: 1}
        : {id: "libre", kind: cur, label: t.slice(0, 40), prompt: t + ", clean recording, no music", score: 0, on: true, seed: 1};
      sc.sounds.push(item); dlg.remove(); redraw(); send();
    });
    box.append(kind, pick, txt, el("span", {class: "muted small", text: "L'IA comprend mieux l'anglais. Une ambiance dure tout le plan, un bruitage se cale sur les mouvements."}),
      el("div", {class: "row"}, el("div", {class: "spacer"}), btn("Annuler", {cls: "sm ghost"}, () => dlg.remove()), ok));
    const dlg = el("div", {class: "sdadd card"}, el("h2", {text: `Ajouter un son au plan ${sc.i + 1}`}), box);
    document.body.appendChild(dlg);
    pick.focus();
  }
  function updateRun() {
    if (!ui.go || !st) return;
    const running = st.phase === "generate";
    ui.go.disabled = running;
    ui.stop.classList.toggle("hidden", !running);
    ui.prog.textContent = "";
    if (running) {
      ui.prog.append(el("div", {class: "row", style: "gap:10px"}, el("span", {class: "spin"}), el("b", {text: st.text || "Création…"}),
        st.device ? el("span", {class: "muted small", text: "sur la " + st.device}) : null), el("div", {class: "bar"}, el("i", {style: `width:${st.pct}%`})));
    } else {
      if (st.error) ui.prog.append(el("b", {style: "color:var(--bad)", text: st.error}));
      else if (st.text) ui.prog.append(el("span", {class: "muted", text: st.text}));
      else ui.prog.append(el("span", {class: "muted", text: st.todo ? `${st.todo} son${st.todo > 1 ? "s" : ""} à créer par l'IA (quelques secondes chacun sur la carte graphique).` : "Tout est déjà créé : seul le placement sera refait."}));
    }
    ui.go.lastChild.textContent = st.result ? "Refaire le son" : "Créer le son";
    // résultat
    const key = st.result ? st.preview_url : "";
    if (ui.res.dataset.k !== key) {
      ui.res.dataset.k = key;
      ui.res.textContent = "";
      if (st.result) {
        ui.which.setValue("new"); swapVideo("new");
        const saveB = btn("Enregistrer la vidéo et les pistes", {cls: "primary", icon: "save"}, async () => {
          const r = await call("sd_save", S.sid, true, true);
          if (!r || r.error) { toast((r && r.error) || "Enregistrement impossible.", true); return; }
          toast("Enregistré à côté de ta vidéo.");
          if (r.paths && r.paths[0]) call("reveal", r.paths[0]);
        });
        const stuB = btn("Régler dans le Studio", {cls: "", icon: "wave"}, async () => {
          const r = await call("sd_studio", S.sid);
          if (!r || r.error) { toast((r && r.error) || "Impossible d'ouvrir le Studio.", true); return; }
          const T = SAVED.studio || (SAVED.studio = {files: [], roles: {}, sid: null, fields: null, playing: false, ab: "moby"});
          if (T.sid) { await call("studio_close"); T.sid = null; }
          T.files = r.files.slice(); T.roles = Object.assign({}, r.roles); T.video = r.video; T.autoOpen = true;
          go("studio");
        });
        ui.res.append(el("div", {class: "row", style: "gap:8px;flex-wrap:wrap"}, saveB, stuB,
          el("span", {class: "muted small", text: `Pistes : ${st.result.stems.map((x) => x.name).join(", ")} · créé en ${String(st.result.secs).replace(".", ",")} s`})));
      }
    }
  }

  if (S.sid) call("sd_state", S.sid).then((r) => { if (r) { plan = null; start(r); } else { S.sid = null; drawPick(); } });
  else drawPick();
  return {
    leave() { alive = false; clearInterval(poll); clearInterval(modelWait); document.querySelectorAll(".sdadd").forEach((d) => d.remove()); if (ui.vid) ui.vid.pause(); },
    drop(paths) { if (paths && paths.length) { if (S.sid) call("sd_close"); S.sid = null; plan = null; open(paths[0]); } },
  };
};

PAGES.dictation = (root) => {
  root.appendChild(pageHead("audio", "Dictée partout", "Tiens une touche, parle, relâche : le texte s'écrit là où est ton curseur, dans n'importe quel logiciel.", "mic", btn("Audio", {cls: "sm ghost", icon: "back"}, () => go("fam:audio"))));
  const needs = needsBanner("dictation"); root.appendChild(needs);
  const cardL = el("div", {class: "card col", style: "gap:18px;align-self:start"}), cardR = el("div", {class: "card col", style: "gap:12px;align-self:start"});
  root.appendChild(el("div", {class: "grid2 toolgrid"}, cardL, cardR));
  const state = el("span", {class: "pill wait"}), how = el("p", {style: "margin:0;font-size:16px;font-weight:600"}), hist = el("div", {class: "list"});
  let D = null, seen = -1, vt = null;
  const set = async (p) => { D = await call("dictee_set", p) || D; draw(); };
  const cleanNeeds = needsBanner("dictation_clean", "Conseillé : il comprend les phrases reprises (« mardi, non pardon, mercredi »). Sans lui, Moby retire seulement les « euh », les tics et les mots répétés.");
  const keyName = () => D.key_name || "la touche";
  // choix libre de la touche : on écoute la prochaine combinaison tapée dans cette page
  let grab = null;
  const stopGrab = () => { if (grab) { document.removeEventListener("keydown", grab, true); grab = null; } };
  function pickKey(b) {
    if (grab) { stopGrab(); draw(); return; }
    b.lastChild.textContent = "Appuie sur la touche…"; b.classList.add("primary");
    grab = async (e) => {
      e.preventDefault(); e.stopPropagation();
      if (e.key === "Escape") { stopGrab(); draw(); return; }
      if (["Shift", "Alt", "Meta", "AltGraph"].includes(e.key) || (e.key === "Control" && e.location !== 2)) return;
      const key = e.key === "Control" ? "ctrl_r" : `c:${(e.ctrlKey ? 2 : 0) + (e.altKey ? 1 : 0) + (e.shiftKey ? 4 : 0)}:${e.keyCode}`;
      stopGrab(); await set({key});
      if (D.cfg.key !== key) toast("Cette touche sert déjà à écrire ou à un raccourci courant. Essaie F8, ou Ctrl + Espace.", "bad");
    };
    document.addEventListener("keydown", grab, true);
  }
  function draw() {
    cardL.textContent = "";
    if (!D.supported) { cardL.appendChild(el("p", {text: "La dictée partout fonctionne sous Windows pour l'instant. Elle arrivera sur Mac dans une prochaine version."})); return; }
    const c = D.cfg;
    how.textContent = c.mode === "hold" ? `Tiens « ${keyName()} », parle, puis relâche.` : `Appuie sur « ${keyName()} », parle, puis appuie encore.`;
    const seg2 = (o, k) => { const s = seg(o, c[k], (v) => set({[k]: v})); s.classList.add("wrap"); return s; };
    const voc = el("textarea", {class: "input", rows: 2, style: "height:auto;padding:12px 14px;resize:vertical", placeholder: "Volyma, Moby, DaVinci Resolve, façonnage, Pantone…"});
    voc.value = c.vocab; voc.addEventListener("input", () => { clearTimeout(vt); vt = setTimeout(async () => { D = await call("dictee_set", {vocab: voc.value}) || D; }, 1200); });
    cardL.append(el("div", {class: "row"}, toggle("Dictée activée", c.on, (v) => set({on: v})), el("div", {class: "spacer"}), state), how);
    if (D.error) cardL.appendChild(el("p", {style: "margin:0;color:var(--bad);font-weight:600", text: D.error}));
    const other = btn(BOOT.dictee.keys.some((k) => k[0] === c.key) ? "Une autre touche…" : D.key_name, {cls: "sm " + (BOOT.dictee.keys.some((k) => k[0] === c.key) ? "ghost" : "primary"), icon: "plus", title: "Clique, puis appuie sur la touche ou la combinaison voulue"}, () => pickKey(other));
    const cleanBox = el("div", {class: "col", style: "gap:10px"}, toggle("Reformater : retirer les « euh », les répétitions et ce qui ne sert à rien", c.clean, (v) => set({clean: v})));
    if (c.clean) { cleanBox.appendChild(cleanNeeds); if (D.clean_ready) cleanBox.appendChild(el("p", {class: "muted small", style: "margin:0", text: "Tes mots et ton ton sont gardés. Si le résultat s'éloigne de ce que tu as dit, Moby ne garde que les retraits sûrs. Le texte d'origine reste visible à droite."})); }
    cardL.append(field("Touche", el("div", {class: "col", style: "gap:8px;align-items:flex-start"}, seg2(BOOT.dictee.keys, "key"), other)), field("Façon de faire", seg2([["hold", "Tenir pour parler"], ["toggle", "Appuyer pour commencer et finir"]], "mode")),
      field("Micro", select([["", "Celui par défaut"], ...D.mics.map((m) => [m, m])], c.mic, (v) => set({mic: v}))), field("Langue parlée", select(BOOT.dictee.langs, c.lang, (v) => set({lang: v}))),
      cleanBox, toggle("Seulement quand le curseur est dans une zone de texte", c.field, (v) => set({field: v})),
      field("Mots à bien écrire (noms, marques, métier)", voc), toggle("Comprendre « à la ligne », « nouveau paragraphe », « ouvre les guillemets »", c.commands, (v) => set({commands: v})),
      field("Écriture", seg2([["type", "Comme au clavier"], ["paste", "Par copier-coller"]], "insert")),
      el("p", {class: "muted small", style: "margin:0", text: "Le point, le « ? » et le « ! » sont choisis d'après ta voix : mets le ton. Le micro n'est ouvert que pendant que tu parles, et rien n'est envoyé sur Internet. Moby doit rester ouvert (tu peux le réduire). Si un logiciel perd des lettres, passe en « Par copier-coller »."}));
  }
  const tryT = el("textarea", {class: "input", rows: 5, style: "height:auto;padding:12px 14px;resize:vertical", placeholder: "Clique ici, puis dicte pour essayer."});
  cardR.append(el("h2", {text: "Essayer"}), tryT, el("h2", {text: "Dernières dictées", style: "margin-top:8px"}), hist, el("span", {class: "muted small", text: "Gardées en mémoire jusqu'à la fermeture de Moby, jamais sur le disque."}));
  async function load() {
    const r = await call("dictee_state"); if (!r) return;
    const first = !D, err = D && D.error !== r.error;
    D = r; if (first || err) draw();
    hist.textContent = "";
    if (!r.last.length) hist.appendChild(el("div", {class: "empty", text: "Rien pour l'instant."}));
    for (const x of r.last) hist.appendChild(el("div", {class: "li"}, el("div", {class: "grow"}, el("b", {text: x.text, style: "white-space:normal"}), el("span", {text: x.t}), x.raw ? el("span", {class: "muted small", style: "display:block;white-space:normal;margin-top:2px", text: "Dit : " + x.raw}) : null), btn("", {cls: "sm iconbtn ghost", icon: "copy", title: "Copier"}, () => { call("clipboard_copy", x.text); toast("Texte copié."); })));
  }
  load();
  return {leave: stopGrab, update: (st) => {
    needs.refresh(); cleanNeeds.refresh();
    const p = st.dictee.phase;
    state.className = "pill " + ({ready: "ok", listen: "run", busy: "run"}[p] || "wait"); state.textContent = {ready: "Prête", listen: "J'écoute…", busy: "J'écris…"}[p] || "Arrêtée";
    const k = st.dictee.n + p.replace("listen", "ready"); if (seen !== -1 && k !== seen) load(); seen = k;
  }};
};

/* ---------------------------------------------------------------- recettes */
function optsForm(fields, opts, onchange) {
  // réglages d'un outil (même rendu que la page de l'outil), sans les champs de fichier
  const box = el("div", {class: "col", style: "gap:14px"});
  const draw = () => {
    box.textContent = "";
    for (const f of fields) {
      if (["file", "dir", "password"].includes(f.type) || !fieldVisible(f, opts)) continue;
      const set = (v) => { opts[f.key] = v; onchange && onchange(); if (fields.some((x) => x.show && f.key in x.show)) draw(); };
      const v = opts[f.key];
      let c;
      if (f.type === "seg") { c = seg(f.options, v, set); c.classList.add("wrap"); }
      else if (f.type === "select") c = select(f.options, v, set);
      else if (f.type === "toggle") { box.appendChild(toggle(f.label, v, set)); continue; }
      else if (f.type === "range") { box.appendChild(rangeField(f, v, (x) => { opts[f.key] = x; onchange && onchange(); })); continue; }
      else if (f.type === "number") {
        const inp = el("input", {class: "input", type: "number", min: f.min, max: f.max, step: f.step || 1, value: v, style: "width:140px"});
        inp.addEventListener("input", () => { opts[f.key] = inp.value; });
        c = el("div", {class: "row"}, inp, f.unit ? el("span", {class: "muted", text: f.unit}) : null);
      } else if (f.type === "color") {
        c = el("input", {type: "color", value: v, class: "colorin"});
        c.addEventListener("input", () => { opts[f.key] = c.value; });
      } else {
        c = el(f.type === "textarea" ? "textarea" : "input", {class: "input", placeholder: f.placeholder || "", autocomplete: "off"});
        c.value = v || ""; c.addEventListener("input", () => { opts[f.key] = c.value; });
      }
      box.appendChild(field(f.label, c));
    }
  };
  draw();
  return box;
}

const RECIPE_EXAMPLES = [
  {name: "Podcast propre", steps: ["denoise", "audio_silence", "audio_normalize"], hint: "Débruiter → couper les silences → volume standard"},
  {name: "Photo boutique", steps: ["remove_bg", "image_compress"], hint: "Détourer → alléger l'image"},
  {name: "Vieille photo", steps: ["face_restore", "upscale_image"], hint: "Restaurer les visages → agrandir"},
  {name: "Vidéo à envoyer", steps: ["stabilize", "video_compress"], hint: "Stabiliser → compresser"},
];

PAGES.recipes = (root) => {
  setAccent("utils");
  const dot = el("div", {class: "ticon", style: "background:" + famColor("utils")}); dot.appendChild(icon("spark", 22));
  root.appendChild(el("div", {class: "head"}, el("div", {class: "row", style: "gap:14px"}, dot,
    el("div", null, el("h1", {text: "Recettes"}), el("p", {class: "sub", text: "Enchaîne plusieurs outils : le résultat de chaque étape passe à la suivante."}))),
    btn("Utilitaires", {cls: "sm ghost", icon: "back"}, () => go("fam:utils"))));
  const body = el("div", {class: "col", style: "gap:18px"});
  root.appendChild(body);
  let DATA = {recipes: [], tools: []};
  const toolName = (tid) => (TOOL[tid] ? TOOL[tid].name : tid);
  const toolOptions = () => {
    const out = [];
    for (const f of BOOT.catalog) for (const tid of DATA.tools) if (TOOL[tid] && TOOL[tid].family === f.id && !out.some((o) => o[0] === tid)) out.push([tid, famName(f.id) + " · " + TOOL[tid].name]);
    for (const tid of DATA.tools) if (TOOL[tid] && !out.some((o) => o[0] === tid)) out.push([tid, TOOL[tid].name]);
    return out;
  };
  const defaults = (tid) => { const o = {}; for (const f of (TOOL[tid] || {fields: []}).fields) o[f.key] = f.default; return o; };
  const refreshSpecs = (specs) => { if (!specs) return; for (const k of Object.keys(TOOL)) if (k.startsWith("r_")) delete TOOL[k]; for (const t of specs) TOOL[t.id] = t; };

  function editor(rec) {
    body.textContent = "";
    const R = JSON.parse(JSON.stringify(rec || {name: "", keep: false, steps: []}));
    if (!R.steps.length && DATA.tools.length) R.steps.push({tid: DATA.tools[0], opts: defaults(DATA.tools[0])});
    const name = el("input", {class: "input", placeholder: "Nom de la recette (ex. Podcast propre)", value: R.name || ""});
    name.addEventListener("input", () => { R.name = name.value; });
    const stepsBox = el("div", {class: "col", style: "gap:14px"});
    const draw = () => {
      stepsBox.textContent = "";
      R.steps.forEach((st, i) => {
        const sel = select(toolOptions(), st.tid, (v) => { st.tid = v; st.opts = defaults(v); draw(); });
        sel.style.flex = "1";
        const head = el("div", {class: "row", style: "gap:10px"},
          el("span", {style: "background:" + famColor((TOOL[st.tid] || {}).family) + ";color:#fff;font-weight:800;font-size:14px;width:32px;height:32px;border-radius:999px;display:flex;align-items:center;justify-content:center;flex:none", text: String(i + 1)}),
          sel,
          btn("", {cls: "sm iconbtn ghost", icon: "up", title: "Monter", disabled: i === 0}, () => { R.steps.splice(i - 1, 0, R.steps.splice(i, 1)[0]); draw(); }),
          btn("", {cls: "sm iconbtn ghost", icon: "down", title: "Descendre", disabled: i === R.steps.length - 1}, () => { R.steps.splice(i + 1, 0, R.steps.splice(i, 1)[0]); draw(); }),
          btn("", {cls: "sm iconbtn danger", icon: "trash", title: "Retirer l'étape"}, () => { R.steps.splice(i, 1); draw(); }));
        const t = TOOL[st.tid];
        stepsBox.appendChild(el("div", {class: "card col", style: "gap:14px"}, head,
          t ? el("p", {class: "muted small", style: "margin:0", text: t.desc + " · prend : " + t.accept_label}) : null,
          t ? optsForm(t.fields, st.opts) : null));
        if (i < R.steps.length - 1) stepsBox.appendChild(el("div", {class: "muted", style: "text-align:center;font-size:20px;line-height:1", text: "↓"}));
      });
    };
    draw();
    const add = btn("Ajouter une étape", {icon: "plus"}, () => { const tid = DATA.tools[0]; R.steps.push({tid, opts: defaults(tid)}); draw(); });
    const keep = toggle("Garder aussi les fichiers des étapes intermédiaires", R.keep, (v) => { R.keep = v; });
    const save = btn("Enregistrer la recette", {cls: "primary", icon: "check"}, async () => {
      const r = await call("recipe_save", R);
      if (!r) return;
      if (!r.ok) return toast(r.text, true);
      refreshSpecs(r.specs); toast("Recette enregistrée."); load();
    });
    body.append(el("div", {class: "card col", style: "gap:14px"}, el("h2", {text: rec && rec.id ? "Modifier la recette" : "Nouvelle recette"}), field("Nom", name), keep),
      stepsBox, el("div", {class: "row"}, add, el("div", {class: "spacer"}), btn("Annuler", {cls: "ghost"}, load), save));
  }

  async function load() {
    DATA = (await call("recipe_list")) || DATA;
    body.textContent = "";
    const list = el("div", {class: "famgrid"});
    for (const r of DATA.recipes) {
      const steps = r.steps.map((s) => toolName(s.tid)).join(" → ");
      const card = el("div", {class: "card col", style: "gap:10px"},
        el("b", {style: "font-size:16px", text: r.name}), el("span", {class: "muted small", text: steps || "aucune étape"}),
        el("div", {class: "row", style: "gap:8px;margin-top:4px"},
          btn("Lancer", {cls: "primary sm", icon: "resume"}, () => go("tool:r_" + r.id)),
          btn("Modifier", {cls: "sm"}, () => editor(r)),
          btn("", {cls: "sm iconbtn danger", icon: "trash", title: "Supprimer"}, async () => {
            if (!confirmBox(`Supprimer la recette « ${r.name} » ?`)) return;
            const x = await call("recipe_delete", r.id); refreshSpecs(x && x.specs); load(); })));
      list.appendChild(card);
    }
    const newB = btn("Nouvelle recette", {cls: "primary", icon: "plus"}, () => editor(null));
    body.append(el("div", {class: "row"}, el("h2", {text: DATA.recipes.length ? "Mes recettes" : "Aucune recette pour l'instant"}), el("div", {class: "spacer"}), newB));
    if (DATA.recipes.length) body.appendChild(list);
    const ex = el("div", {class: "famgrid"});
    for (const e of RECIPE_EXAMPLES) {
      if (!e.steps.every((t) => DATA.tools.includes(t))) continue;
      const b = el("button", {class: "bigtool", type: "button", style: `--fc:${famSoft("utils")};--fi:${famInk("utils")}`},
        el("b", {text: e.name}), el("span", {text: e.hint}));
      b.addEventListener("click", () => editor({name: e.name, keep: false, steps: e.steps.map((t) => ({tid: t, opts: defaults(t)}))}));
      ex.appendChild(b);
    }
    if (ex.children.length) body.append(el("h2", {style: "margin-top:8px", text: "Pour démarrer"}), ex);
  }
  load();
  return {};
};

/* ---------------------------------------------------------------- thème clair / sombre */
const darkMQ = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
function applyTheme() {
  const pref = (BOOT && BOOT.theme) || "auto";
  const dark = pref === "dark" || (pref === "auto" && darkMQ && darkMQ.matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  setAccent(PAGE_FAM[PAGE] || "download");
}
if (darkMQ && darkMQ.addEventListener) darkMQ.addEventListener("change", applyTheme);

/* ---------------------------------------------------------------- mise à jour de Moby */
function updateBanner(u) {
  let bar = document.getElementById("appUpdate");
  const show = ["available", "downloading", "ready"].includes(u.state) && !SAVED.hideUpdate;
  if (!show) { if (bar) bar.remove(); return; }
  if (!bar) {
    bar = el("div", {id: "appUpdate", class: "dockbar", style: "position:static;background:#6a45f5;box-shadow:none"});
    document.getElementById("page").prepend(bar);
  }
  const key = u.state + u.latest + (u.state === "downloading" ? Math.round(u.progress) : "") + u.error;
  if (bar.dataset.k === key) return;
  bar.dataset.k = key; bar.textContent = "";
  const mark = el("div", {class: "ticon", style: "background:#ffffff22;width:38px;height:38px"}); mark.appendChild(icon("download", 18));
  const txt = u.state === "ready" ? (u.installed ? `Moby ${u.latest} est prêt : redémarre pour l'installer. Tes tâches en cours seront reprises.` : "Prêt : Moby va se fermer, s'installer et se rouvrir.")
    : u.state === "downloading" ? `Téléchargement de Moby ${u.latest}… ${Math.round(u.progress)} %`
    : !u.installed ? "Installe Moby sur ce PC : raccourcis sur le Bureau et dans le menu Démarrer, mises à jour automatiques, jamais en double."
    : `Moby ${u.latest} est disponible (tu as la ${u.current}).`;
  bar.append(mark, el("div", {class: "grow"}, el("b", {text: txt}), u.error ? el("div", {class: "small", text: u.error}) : null));
  if (u.state === "available") {
    if (u.frozen) bar.appendChild(btn(u.installed ? "Mettre à jour" : "Installer", {cls: "sm", icon: "download"}, async () => { await call("app_update_install"); poll(); }));
    else bar.appendChild(el("span", {class: "small", text: "Version de développement : mets à jour avec git."}));
  }
  if (u.state === "ready") bar.appendChild(btn("Redémarrer maintenant", {cls: "sm", icon: "retry"}, () => call("app_update_restart")));
  if (u.state !== "downloading") bar.appendChild(btn("", {cls: "sm iconbtn ghost", icon: "cancel", title: "Plus tard"}, () => { SAVED.hideUpdate = true; bar.remove(); }));
}

/* ---------------------------------------------------------------- premier lancement : écran d'installation */
function firstRun(st) {
  let ov = document.getElementById("firstrun");
  const missing = !st.env.ffmpeg || !st.env.ytdlp;
  const show = missing && (st.updating || /Vérification|Installation|Téléchargement|Démarrage/.test(st.status || ""));
  if (!show) { if (ov) { ov.classList.add("fade"); setTimeout(() => ov.remove(), 400); } return; }
  if (!ov) {
    const mark = el("div", {class: "fr-logo"}); mark.appendChild(logo(96, "#ffffff"));
    ov = el("div", {id: "firstrun"}, el("div", {class: "fr-box"}, mark, el("h1", {text: "Bienvenue dans Moby"}),
      el("p", {class: "fr-sub", text: "Installation des composants (FFmpeg, yt-dlp)… Ça ne se fait qu'une fois, ça prend environ une minute."}),
      el("div", {class: "bar fr-bar"}, el("i")), el("p", {class: "fr-status", id: "frStatus"})));
    document.body.appendChild(ov);
  }
  document.getElementById("frStatus").textContent = st.status || "";
}

/* ---------------------------------------------------------------- boucle */
let polling = false;
async function poll() {
  if (polling) return;
  polling = true;
  try {
    const st = await API.state();
    ST = st;
    const n = st.stats.running + st.stats.waiting;
    const badge = document.getElementById("taskBadge");
    if (badge) { badge.textContent = n; badge.classList.toggle("hidden", !n); }
    const ss = document.getElementById("sideStatus");
    if (ss) ss.textContent = st.updating ? "Mise à jour des composants…" : st.status;
    const se = document.getElementById("sideEnv");
    if (se) se.textContent = st.env.ytdlp ? "yt-dlp " + st.env.ytdlp : "";
    if (st.drop.seq !== LAST_DROP) {
      const first = LAST_DROP === 0 && st.drop.seq > 0 && !st.drop.paths.length;
      LAST_DROP = st.drop.seq;
      if (!first && st.drop.paths.length) {
        if (!(VIEW && VIEW.drop)) go("convert");
        if (VIEW && VIEW.drop) Promise.resolve(VIEW.drop(st.drop.paths)).finally(busyDone); else busyDone();
      }
    }
    if (VIEW && VIEW.update) VIEW.update(st);
    if (st.ia && st.ia.error && st.ia.error !== SAVED.iaErr) { SAVED.iaErr = st.ia.error; toast("Installation impossible — " + st.ia.error, true); }
    if (st.app_update.state === "ready" && SAVED.updState !== "ready") SAVED.hideUpdate = false;
    SAVED.updState = st.app_update.state;
    updateBanner(st.app_update);
    firstRun(st);
  } catch (e) { console.error(e); }
  polling = false;
}

// Accès au moteur. Sur Mac (WebKit), la page interdit eval() pour la sécurité : pywebview ne peut alors pas fabriquer
// ses fonctions window.pywebview.api.* (il le fait avec new Function) et ne lance jamais « pywebviewready ».
// On passe dans ce cas directement par son canal d'appel, qui n'a pas besoin d'eval.
function bridge(waited) {
  const pw = window.pywebview;
  if (!pw) return null;
  if (pw.api && typeof pw.api.boot === "function") return pw.api;
  if (typeof pw._jsApiCallback !== "function" || typeof pw._checkValue !== "function" || !pw._returnValuesCallbacks) return null;
  if (!["cocoa", "gtkwebkit2"].includes(pw.platform) && waited < 2000) return null;
  const cache = {};
  return new Proxy({}, {get: (t, name) => {
    if (typeof name !== "string" || name === "then") return undefined;
    return cache[name] || (cache[name] = (...args) => new Promise((resolve, reject) => {
      const id = (Math.random() + "").substring(2);
      pw._returnValuesCallbacks[name] = pw._returnValuesCallbacks[name] || {};
      pw._checkValue(name, resolve, reject, id);
      pw._jsApiCallback(name, args, id);
    }));
  }});
}

function fatal(e) {
  const msg = (e && (e.message || e)) + "";
  const bootMsg = document.getElementById("boot"); if (bootMsg) bootMsg.remove();
  try { if (API && API.js_error) API.js_error(msg + "\n" + ((e && e.stack) || "")); } catch (_) { /* rien */ }
  const page = document.getElementById("page");
  if (page && !page.children.length) {
    const box = el("div", {class: "card", style: "margin:40px;max-width:640px"});
    box.append(el("h2", {}, "Moby n'a pas pu démarrer"), el("p", {class: "muted"}, "Ferme et relance l'appli. Si ça recommence, envoie ce message :"),
      el("pre", {style: "white-space:pre-wrap;font-size:12px"}, msg));
    page.append(box);
  }
}

async function start() {
  BOOT = await API.boot();
  for (const t of BOOT.tools) TOOL[t.id] = t;
  applyTheme();
  const st = await API.state();
  ST = st; LAST_DROP = st.drop.seq;
  renderSide();
  const bootMsg = document.getElementById("boot"); if (bootMsg) bootMsg.remove();
  go("home");
  setInterval(poll, 700);
  // glisser-déposer : on montre tout de suite que les fichiers sont pris (le chemin arrive par le moteur juste après)
  let depth = 0;
  const hasFiles = (e) => e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files");
  document.addEventListener("dragenter", (e) => { if (!hasFiles(e)) return; depth++; document.body.classList.add("dragging"); });
  document.addEventListener("dragleave", () => { depth = Math.max(0, depth - 1); if (!depth) document.body.classList.remove("dragging"); });
  document.addEventListener("dragover", (e) => e.preventDefault());
  document.addEventListener("drop", (e) => {
    e.preventDefault(); depth = 0; document.body.classList.remove("dragging");
    if (!hasFiles(e)) return;
    const n = e.dataTransfer.files ? e.dataTransfer.files.length : 0;
    busy(n > 1 ? `Ajout de ${n} fichiers…` : "Ajout du fichier…");
    for (const ms of [120, 350, 800, 1500]) setTimeout(poll, ms);
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !document.getElementById("overlay").hidden) { document.getElementById("overlay").hidden = true; document.getElementById("overlay").textContent = ""; } });
}
let started = false;
const t0 = Date.now();
function tryStart() {
  if (started) return;
  const api = bridge(Date.now() - t0);
  if (!api) return;
  started = true; API = api;
  start().catch(fatal);
}
window.addEventListener("pywebviewready", tryStart);
window.addEventListener("error", (e) => { if (started && API && API.js_error) API.js_error(`${e.message} (${e.lineno}:${e.colno})`); });
const waitApi = setInterval(() => { tryStart(); if (started) clearInterval(waitApi); }, 80);
tryStart();
})();
