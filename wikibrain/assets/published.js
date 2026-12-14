"use strict";

(() => {
  const one = (query) => document.querySelector(query);
  const base = document.documentElement.dataset.base;
  const menu = one("[data-public-menu]");
  const sidebar = one("#navigation");
  const theme = one("[data-public-theme]");
  const motion = one("[data-public-motion]");
  function stored(key) {
    try { return localStorage.getItem(key); } catch { return null; }
  }
  function remember(key, value) {
    try { localStorage.setItem(key, value); } catch {}
  }
  menu?.addEventListener("click", () => menu.setAttribute("aria-expanded", String(sidebar.classList.toggle("open"))));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && sidebar?.classList.contains("open")) {
      sidebar.classList.remove("open");
      menu.setAttribute("aria-expanded", "false");
      menu.focus();
    }
    if (event.key === "/" && !event.ctrlKey && !event.metaKey && !event.altKey &&
        !(event.target instanceof Element && event.target.closest("input,textarea,select,[contenteditable]"))) {
      const search = one(".quick-search input");
      if (search) { event.preventDefault(); search.focus(); }
    }
  });
  document.documentElement.dataset.theme = stored("wikibrain:theme") === "light" ? "light" : "dark";
  theme?.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = next;
    remember("wikibrain:theme", next);
  });
  const reflectMotion = () => {
    const disabled = stored("wikibrain:motion") === "off";
    document.documentElement.dataset.motion = disabled ? "off" : "on";
    if (motion) {
      motion.textContent = disabled ? "Resume motion" : "Pause motion";
      motion.setAttribute("aria-pressed", String(disabled));
    }
  };
  reflectMotion();
  motion?.addEventListener("click", () => {
    remember("wikibrain:motion", document.documentElement.dataset.motion === "off" ? "on" : "off");
    reflectMotion();
  });
  one("[data-public-hero]")?.addEventListener("pointermove", (event) => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches || document.documentElement.dataset.motion === "off") return;
    const hero = event.currentTarget;
    const rect = hero.getBoundingClientRect();
    const x = (event.clientX - rect.left) / rect.width;
    const y = (event.clientY - rect.top) / rect.height;
    hero.style.setProperty("--pointer-x", (x * 100) + "%");
    hero.style.setProperty("--pointer-y", (y * 100) + "%");
    hero.style.setProperty("--shift-x", ((x - .5) * 16) + "px");
    hero.style.setProperty("--shift-y", ((y - .5) * 16) + "px");
  });

  const form = one("[data-public-query]");
  if (!form) return;
  const output = one("[data-public-results]");
  const fields = ["q", "person", "event", "topic", "evidence"];
  for (const field of fields) {
    const initial = new URLSearchParams(location.search).get(field);
    if (initial) form.elements[field].value = initial;
  }
  let archive;
  async function json(url) {
    const reply = await fetch(url);
    if (!reply.ok) throw new Error("Published snapshot unavailable");
    return reply.json();
  }
  async function load() {
    const manifest = await json(base + "agent/manifest.json");
    const batches = [];
    for (let start = 0; start < manifest.record_pages.length; start += 8) {
      const group = await Promise.all(manifest.record_pages.slice(start, start + 8).map(json));
      if (group.some((page) => page.snapshot !== manifest.snapshot)) throw new Error("Snapshot mismatch");
      batches.push(...group);
    }
    return { records: [...new Map(batches.flatMap((page) => page.records).map((record) => [record.id, record])).values()],
             terms: new Map(manifest.terms.map((term) => [term.id, term])) };
  }
  function normalize(text) { return text.normalize("NFKC").toLocaleLowerCase().trim(); }
  let limit = 40;
  function render() {
    const q = normalize(form.elements.q.value);
    const chosen = ["person", "event", "topic"].map((name) => form.elements[name].value).filter(Boolean);
    const factors = form.elements.evidence.value === "factors";
    const records = archive.records.filter((record) => {
      const tags = record.tags;
      if (!chosen.every((key) => tags.some((tag) => tag.term === key))) return false;
      if (factors && !tags.some((tag) => ["reported_factor", "disputed_factor"].includes(tag.role) &&
          (!form.elements.event.value || form.elements.event.value === tag.term))) return false;
      const words = [record.title, record.text, ...tags.flatMap((tag) => {
        const term = archive.terms.get(tag.term);
        return term ? [term.label, ...term.aliases] : [];
      })];
      return !q || words.some((value) => normalize(value).includes(q));
    });
    const message = document.createElement("p");
    message.textContent = records.length ? records.length + " distinct published records" : "No matching records in this published snapshot.";
    const rows = document.createElement("ol");
    for (const record of records.slice(0, limit)) {
      const item = document.createElement("li");
      const heading = document.createElement("a");
      heading.textContent = record.title;
      heading.href = record.entries[0].url;
      const explanation = document.createElement("p");
      explanation.textContent = record.text.length > 420 ? record.text.slice(0, 420) + "…" : record.text;
      item.append(heading, explanation);
      rows.append(item);
    }
    output.replaceChildren(message, rows);
    if (records.length > limit) {
      const more = document.createElement("button");
      more.type = "button";
      more.className = "button secondary";
      more.textContent = "Show more results";
      more.addEventListener("click", () => {
        limit += 40;
        render();
        output.querySelector("li:nth-child(" + (limit - 39) + ") a")?.focus();
      });
      output.append(more);
    }
  }
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    limit = 40;
    const params = new URLSearchParams();
    for (const name of fields) if (form.elements[name].value) params.set(name, form.elements[name].value);
    history.replaceState({}, "", location.pathname + (params.size ? "?" + params.toString() : ""));
    if (archive) render();
  });
  load().then((result) => { archive = result; render(); }).catch(() => {
    output.textContent = "Could not load this snapshot. Open the agent manifest to retry.";
  });
})();
