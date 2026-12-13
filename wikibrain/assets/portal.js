"use strict";

const find = (selector, root = document) => root.querySelector(selector);
const findAll = (selector, root = document) => [...root.querySelectorAll(selector)];
const prefix = "wikibrain:";
const session = document.documentElement;
let toastTimer;

function read(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(prefix + key)) ?? fallback;
  } catch {
    return fallback;
  }
}

function write(key, value) {
  try {
    localStorage.setItem(prefix + key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

function notify(message) {
  const toast = find("[data-toast]");
  if (!toast) return;
  toast.textContent = message;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, 2600);
}

function setTheme(theme) {
  session.dataset.theme = theme === "dark" ? "dark" : "light";
  const button = find("button[data-theme]");
  if (button) {
    const next = session.dataset.theme === "dark" ? "light" : "dark";
    button.setAttribute("aria-label", "Use " + next + " appearance");
    button.title = "Use " + next + " appearance";
  }
}

setTheme(read("theme", "dark"));
find("button[data-theme]")?.addEventListener("click", () => {
  const theme = session.dataset.theme === "dark" ? "light" : "dark";
  setTheme(theme);
  write("theme", theme);
});

const menu = find("#navigation");
const menuButton = find("[data-nav]");
function toggleMenu(open) {
  if (!menu || !menuButton) return;
  menu.classList.toggle("open", open);
  menuButton.setAttribute("aria-expanded", String(open));
  menuButton.setAttribute("aria-label", open ? "Close navigation" : "Open navigation");
}
menuButton?.addEventListener("click", () => {
  const open = menuButton.getAttribute("aria-expanded") !== "true";
  toggleMenu(open);
  if (open) find("nav a", menu)?.focus();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && menuButton?.getAttribute("aria-expanded") === "true") {
    toggleMenu(false);
    menuButton.focus();
  }
  if (event.key !== "/" || event.metaKey || event.altKey || event.ctrlKey || event.shiftKey) return;
  if (event.target instanceof Element && event.target.closest("input,textarea,select,[contenteditable]")) return;
  const search = find("[data-quick-search]");
  if (search) {
    event.preventDefault();
    search.focus();
    search.select();
  }
});

for (const button of findAll("[data-copy-url]")) {
  button.addEventListener("click", async () => {
    const url = new URL(button.dataset.copyUrl, window.location.origin);
    try {
      await navigator.clipboard.writeText(url.href);
      notify("Link copied");
    } catch {
      notify("Clipboard unavailable in this browser");
    }
  });
}

function list(key) {
  const values = read(key, []);
  if (!Array.isArray(values)) return [];
  return values.filter((item) => item &&
    typeof item.id === "string" && /^[a-z0-9][a-z0-9-]{0,127}$/.test(item.id) &&
    typeof item.title === "string");
}

function refreshLibrary() {
  for (const ul of findAll("[data-library]")) {
    const key = ul.dataset.library;
    ul.replaceChildren();
    const values = list(key);
    for (const item of values) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = "/entries/" + encodeURIComponent(item.id);
      a.textContent = item.title;
      li.append(a);
      if (key === "saved") {
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "button secondary";
        remove.textContent = "Remove";
        remove.setAttribute("aria-label", "Remove " + item.title + " from reading list");
        remove.addEventListener("click", () => {
          if (!write(key, list(key).filter((value) => value.id !== item.id))) {
            notify("Browser storage unavailable");
            return;
          }
          refreshLibrary();
        });
        li.append(" ", remove);
      }
      ul.append(li);
    }
    if (!values.length) {
      const nothing = document.createElement("li");
      nothing.textContent = key === "saved" ? "No saved entries yet." : "No recent entries.";
      ul.append(nothing);
    }
  }
}

const entry = { id: document.body.dataset.entry, title: document.body.dataset.title };
if (entry.id && entry.title) {
  const recently = [entry, ...list("recent").filter((item) => item.id !== entry.id)].slice(0, 20);
  write("recent", recently);
  const save = find("[data-save]");
  const update = () => {
    const saved = list("saved").some((item) => item.id === entry.id);
    if (save) {
      save.setAttribute("aria-pressed", String(saved));
      save.textContent = saved ? "◆ Saved" : "◇ Save entry";
    }
  };
  save?.addEventListener("click", () => {
    const values = list("saved");
    const saved = values.some((item) => item.id === entry.id);
    const next = saved ? values.filter((item) => item.id !== entry.id) : [entry, ...values];
    if (!write("saved", next)) {
      notify("Browser storage unavailable");
      return;
    }
    update();
    notify(saved ? "Entry removed from reading list" : "Entry saved");
  });
  update();
}
find("[data-clear]")?.addEventListener("click", () => {
  if (!write("recent", [])) {
    notify("Browser storage unavailable");
    return;
  }
  refreshLibrary();
});
refreshLibrary();

function hash(value) {
  let n = 2166136261;
  for (const c of value) n = Math.imul(n ^ c.charCodeAt(0), 16777619);
  return n >>> 0;
}

function paintGraph(region) {
  const graph = JSON.parse(region.dataset.graph);
  const canvas = find("canvas", region);
  const labels = find(".graph-labels", region);
  const ctx = canvas.getContext("2d");
  if (!ctx || !graph.nodes.length) return;
  const hero = region.classList.contains("hero-graph");
  const animated = Boolean(region.closest(".home-graph"));
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let frameTime = 0;
  let highlight = null;
  const labelsById = new Map();
  for (const node of graph.nodes) {
    const label = document.createElement("a");
    label.className = "graph-label";
    label.href = "/entries/" + encodeURIComponent(node.id);
    label.textContent = node.title;
    label.title = node.title;
    if (graph.center === node.id) label.dataset.center = "";
    label.addEventListener("mouseenter", () => { highlight = node.id; draw(); });
    label.addEventListener("mouseleave", () => { highlight = null; draw(); });
    label.addEventListener("focus", () => { highlight = node.id; draw(); });
    label.addEventListener("blur", () => { highlight = null; draw(); });
    labels.append(label);
    labelsById.set(node.id, label);
  }

  function draw() {
    const width = region.clientWidth;
    const height = region.clientHeight;
    if (!width || !height) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    const pixels = [Math.round(width * ratio), Math.round(height * ratio)];
    if (canvas.width !== pixels[0] || canvas.height !== pixels[1]) {
      canvas.width = pixels[0];
      canvas.height = pixels[1];
    }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const cx = width * (hero ? .51 : .50);
    const cy = height * (hero ? .48 : .46);
    const radiusX = Math.min(width * .34, hero ? 163 : 365);
    const radiusY = Math.min(height * .36, hero ? 136 : 170);

    ctx.fillStyle = "rgba(222,158,243,.20)";
    for (let x = 13; x < width; x += 17) {
      for (let y = 11; y < height; y += 17) {
        ctx.fillRect(x, y, 1, 1);
      }
    }
    for (const scale of [.54, .78, 1.02, 1.23]) {
      ctx.beginPath();
      ctx.strokeStyle = scale === 1.02 ? "#ca90e866" : "#c37bea39";
      ctx.setLineDash(scale === 1.02 ? [3, 6] : []);
      ctx.ellipse(cx, cy, radiusX * scale, radiusY * scale, -.14, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.setLineDash([]);
    ctx.strokeStyle = "#ce86f133";
    for (const point of [[cx - radiusX * 1.32, cy, cx + radiusX * 1.32, cy],
                         [cx, cy - radiusY * 1.26, cx, cy + radiusY * 1.26]]) {
      ctx.beginPath();
      ctx.moveTo(point[0], point[1]);
      ctx.lineTo(point[2], point[3]);
      ctx.stroke();
    }

    const other = graph.nodes.filter((node) => node.id !== graph.center);
    const coords = new Map([[graph.center, {x: cx, y: cy}]]);
    for (const [index, node] of other.entries()) {
      const angle = -Math.PI / 2 + (index + .25) * Math.PI * 2 / Math.max(1, other.length);
      const distance = .83 + (hash(node.id) % 15) / 100;
      coords.set(node.id, {x: cx + Math.cos(angle) * radiusX * distance,
                           y: cy + Math.sin(angle) * radiusY * distance});
    }
    for (const edge of graph.edges) {
      const a = coords.get(edge.a);
      const b = coords.get(edge.b);
      if (!a || !b) continue;
      const active = !highlight || edge.a === highlight || edge.b === highlight;
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.lineWidth = Math.min(2.2, .6 + edge.packets * .24);
      ctx.strokeStyle = active ? "#d78ee9b0" : "#a17cdd32";
      ctx.stroke();
      if (animated && frameTime && active) {
        const travel = ((frameTime / 2800) + (hash(edge.a + edge.b) % 100) / 100) % 1;
        const x = a.x + (b.x - a.x) * travel;
        const y = a.y + (b.y - a.y) * travel;
        ctx.beginPath();
        ctx.arc(x, y, 2.2, 0, Math.PI * 2);
        ctx.fillStyle = edge.packets > 2 ? "#ffd5f3" : "#96cfff";
        ctx.fill();
      }
    }
    for (const [id, position] of coords.entries()) {
      const main = id === graph.center;
      const strong = main || highlight === id;
      const radius = main ? 7 : 3.9;
      ctx.beginPath();
      ctx.arc(position.x, position.y, radius + (main ? 9 : 6), 0, Math.PI * 2);
      ctx.fillStyle = strong ? "#ff61da54" : "#79b9ff42";
      ctx.fill();
      ctx.beginPath();
      ctx.arc(position.x, position.y, radius, 0, Math.PI * 2);
      ctx.fillStyle = strong ? "#ffadee" : "#b0c9ff";
      ctx.fill();
      ctx.lineWidth = .8;
      ctx.strokeStyle = "#fff0fcb0";
      ctx.stroke();
      const label = labelsById.get(id);
      label.style.left = `${position.x}px`;
      label.style.top = `${position.y}px`;
    }
  }
  new ResizeObserver(draw).observe(region);
  if (animated && "IntersectionObserver" in window) {
    let ticket;
    let visible = false;
    function run(time) {
      ticket = undefined;
      if (visible && !document.hidden && !reduceMotion.matches && document.documentElement.dataset.motion !== "off") {
        if (time - frameTime >= 35) {
          frameTime = time;
          draw();
        }
        ticket = requestAnimationFrame(run);
      } else {
        frameTime = 0;
        draw();
      }
    }
    function refresh() {
      if (ticket !== undefined) cancelAnimationFrame(ticket);
      ticket = requestAnimationFrame(run);
    }
    new IntersectionObserver((entries) => {
      visible = entries[0].isIntersecting;
      refresh();
    }).observe(region);
    document.addEventListener("visibilitychange", refresh);
    document.addEventListener("wikibrain:motion", refresh);
    reduceMotion.addEventListener("change", refresh);
  }
  draw();
}

for (const node of findAll("[data-graph]")) paintGraph(node);
