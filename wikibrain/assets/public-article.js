"use strict";

(() => {
  const entry = document.querySelector("[data-wb-entry]");
  if (!entry) return;
  const one = (selector) => entry.querySelector(selector);
  const many = (selector) => [...entry.querySelectorAll(selector)];
  const sections = many("[data-wb-section]");
  const byId = new Map(sections.map((section) => [section.id, section]));
  const outline = new Map(many("[data-wb-outline]").map((a) => [a.dataset.wbOutline, a]));
  const map = new Map(many("[data-wb-map]").map((a) => [a.dataset.wbMap, a]));
  const progress = one(".wb-progress span");
  const storage = `wikibrain:article:${entry.dataset.wbEntry}:${entry.dataset.wbSnapshot}`;
  const feedback = one("[data-wb-feedback]");
  const status = one("[data-wb-status]");
  const search = one("[data-wb-find]");
  const type = one("[data-wb-type]");
  const coverage = one("[data-wb-coverage]");
  const previous = one("[data-wb-previous]");
  const next = one("[data-wb-next]");
  const resume = one("[data-wb-resume]");
  const focus = one("[data-wb-focus]");
  const scale = one("[data-wb-scale]");
  const hero = one(".wb-hero");
  const dialog = one("[data-wb-dialog]");
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  const local = {
    get(key) { try { return localStorage.getItem(key); } catch { return null; } },
    set(key, value) { try { localStorage.setItem(key, value); } catch {} },
  };

  let active, frame, feedbackTimer;
  let results = [];
  let resultIndex = -1;
  let userScrolled = false;
  let printState;
  const remembered = local.get(storage);

  entry.dataset.wbReady = "";
  one("[data-wb-tools]").hidden = false;
  many("[data-wb-copy], [data-wb-context]").forEach((button) => { button.hidden = false; });
  if (remembered && byId.has(remembered) && remembered !== sections[0]?.id) resume.hidden = false;
  if (matchMedia("(max-width: 640px)").matches) one(".wb-outline").open = false;

  function notice(text) {
    clearTimeout(feedbackTimer);
    feedback.textContent = text;
    feedbackTimer = setTimeout(() => { feedback.textContent = ""; }, 2600);
  }

  async function copy(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      const buffer = document.createElement("textarea");
      buffer.value = text;
      buffer.style.position = "fixed";
      buffer.style.opacity = "0";
      document.body.append(buffer);
      const focused = document.activeElement;
      buffer.select();
      try { return document.execCommand("copy"); }
      finally { buffer.remove(); focused?.focus(); }
    }
  }

  function showAppendix(section) {
    const details = section.querySelector("details");
    if (details) details.open = true;
  }

  function activate(id) {
    if (active === id) return;
    for (const index of [outline, map]) {
      index.get(active)?.removeAttribute("aria-current");
      index.get(id)?.setAttribute("aria-current", "location");
    }
    active = id;
    if (userScrolled && scrollY > hero.offsetHeight) local.set(storage, id);
  }

  function refresh() {
    frame = undefined;
    const lane = one("[data-wb-sections]");
    const bounds = lane.getBoundingClientRect();
    const span = Math.max(1, bounds.height - innerHeight * .58);
    const ratio = Math.min(1, Math.max(0, (innerHeight * .36 - bounds.top) / span));
    progress.style.transform = `scaleX(${ratio})`;
    const visible = sections.filter((section) => !section.hidden);
    if (!visible.length) return;
    const threshold = Math.min(280, innerHeight * .32);
    const current = visible.findLast((section) => section.getBoundingClientRect().top <= threshold) || visible[0];
    activate(current.id);
  }

  function queueUpdate() {
    if (!frame) frame = requestAnimationFrame(refresh);
  }

  function jump(id, {hash = true, smooth = true} = {}) {
    const section = byId.get(id);
    if (!section) return;
    if (section.hidden) {
      search.value = "";
      if (type) type.value = "";
      if (coverage) coverage.value = "";
      updateFilters();
    }
    showAppendix(section);
    if (hash && location.hash !== "#" + id) history.pushState(null, "", "#" + id);
    section.scrollIntoView({block: "start", behavior: smooth && !motion.matches ? "smooth" : "instant"});
    activate(id);
    queueUpdate();
  }

  function currentHash() {
    const id = location.hash.slice(1);
    if (byId.has(id)) jump(id, {hash: false, smooth: false});
  }

  function findRanges(kept, query) {
    if (!globalThis.Highlight || !globalThis.CSS?.highlights) return;
    CSS.highlights.delete("wb-active");
    CSS.highlights.delete("wb-find");
    if (!query) return;
    const highlight = new Highlight();
    const literal = new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
    for (const section of kept) {
      const walker = document.createTreeWalker(section.querySelector("[data-wb-prose]"), NodeFilter.SHOW_TEXT);
      while (walker.nextNode()) {
        const node = walker.currentNode;
        for (const match of node.data.matchAll(literal)) {
          const range = new Range();
          range.setStart(node, match.index);
          range.setEnd(node, match.index + match[0].length);
          highlight.add(range);
        }
      }
    }
    CSS.highlights.set("wb-find", highlight);
  }

  function updateFilters() {
    const query = search.value.trim().replace(/\s+/g, " ").toLocaleLowerCase();
    const selected = type?.value;
    const checked = coverage?.value;
    results = sections.filter((section) => {
      const formats = section.dataset.wbFormats.split(" ");
      const words = (section.dataset.wbTitle + " " + section.querySelector("[data-wb-prose]").textContent)
        .replace(/\s+/g, " ").toLocaleLowerCase();
      const show = (!selected || formats.includes(selected)) &&
        (!checked || section.dataset.wbCoverageValue === checked) && (!query || words.includes(query));
      section.hidden = !show;
      if (outline.has(section.id)) outline.get(section.id).closest("li").hidden = !show;
      if (map.has(section.id)) map.get(section.id).hidden = !show;
      return show;
    });
    resultIndex = -1;
    previous.disabled = next.disabled = !query || !results.length;
    status.textContent = query || selected || checked ?
      `${results.length} of ${sections.length} sections${query ? " match" : " shown"}` : "";
    findRanges(results, query);
    queueUpdate();
  }

  function visitResult(direction) {
    if (!results.length) return;
    resultIndex = resultIndex === -1 && direction < 0 ? results.length - 1 :
      (resultIndex + direction + results.length) % results.length;
    const match = results[resultIndex];
    const ranges = globalThis.CSS?.highlights?.get("wb-find");
    if (ranges) CSS.highlights.set("wb-active", new Highlight(...[...ranges].filter((range) =>
      match.contains(range.startContainer))));
    jump(match.id, {hash: false});
    status.textContent = `Match section ${resultIndex + 1} of ${results.length}`;
  }

  let debounce;
  search.addEventListener("input", () => {
    clearTimeout(debounce);
    debounce = setTimeout(updateFilters, 100);
  });
  search.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      if (!results.length || previous.disabled) updateFilters();
      visitResult(event.shiftKey ? -1 : 1);
    }
  });
  type?.addEventListener("change", updateFilters);
  coverage?.addEventListener("change", updateFilters);
  previous.addEventListener("click", () => visitResult(-1));
  next.addEventListener("click", () => visitResult(1));

  let size = Number(local.get("wikibrain:article-text-size")) || 0;
  function reflectSize() {
    entry.dataset.textSize = String(size);
    scale.textContent = ["Text size", "Text size +", "Text size ++"][size];
    queueUpdate();
  }
  if (size < 0 || size > 2 || !Number.isInteger(size)) size = 0;
  reflectSize();
  scale.addEventListener("click", () => {
    size = (size + 1) % 3;
    local.set("wikibrain:article-text-size", String(size));
    reflectSize();
  });
  focus.addEventListener("click", () => {
    const on = entry.toggleAttribute("data-wb-focus");
    focus.setAttribute("aria-pressed", String(on));
    queueUpdate();
  });
  resume.addEventListener("click", () => jump(remembered));
  hero.addEventListener("pointermove", (event) => {
    if (motion.matches || document.documentElement.dataset.motion === "off") return;
    const rect = hero.getBoundingClientRect();
    hero.style.setProperty("--wb-spot-x", `${(event.clientX - rect.left) / rect.width * 100}%`);
    hero.style.setProperty("--wb-spot-y", `${(event.clientY - rect.top) / rect.height * 100}%`);
  }, {passive: true});

  entry.addEventListener("click", async (event) => {
    const anchor = event.target.closest("a[href^='#']");
    if (anchor && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
      const id = anchor.hash.slice(1);
      if (anchor.dataset.wbCite && dialog.showModal) {
        const source = document.getElementById(id)?.querySelector("[data-wb-cite-content]");
        if (source) {
          event.preventDefault();
          const body = one("[data-wb-dialog-body]");
          body.replaceChildren(source.cloneNode(true));
          one("[data-wb-view-references]").href = anchor.hash;
          if (!dialog.open) dialog.showModal();
          return;
        }
      }
      if (anchor.hasAttribute("data-wb-view-references")) dialog.close();
      if (byId.has(id)) {
        event.preventDefault();
        jump(id);
        return;
      }
    }

    const button = event.target.closest("[data-wb-copy], [data-wb-context]");
    if (!button) return;
    const stable = new URL(one(".wb-kicker a").href);
    const section = byId.get(button.dataset.wbContext);
    let text;
    if (section) {
      stable.hash = section.id;
      const cites = [...section.querySelectorAll("[data-wb-cite]")].map((ref) =>
        document.getElementById(ref.hash.slice(1))?.querySelector("[data-wb-cite-content]")?.textContent.trim()).filter(Boolean);
      text = [section.dataset.wbTitle, section.querySelector("[data-wb-prose]").innerText,
        cites.length ? "Published citations\n" + cites.join("\n") : "", stable.href].filter(Boolean).join("\n\n");
    } else {
      text = stable.href;
    }
    try {
      notice(await copy(text) ? (section ? "Section context copied" : "Revision link copied") : "Clipboard unavailable");
    } catch { notice("Clipboard unavailable"); }
  });

  addEventListener("scroll", () => { userScrolled = true; queueUpdate(); }, {passive: true});
  addEventListener("resize", queueUpdate, {passive: true});
  addEventListener("hashchange", currentHash);
  addEventListener("popstate", currentHash);
  addEventListener("beforeprint", () => {
    printState = sections.map((section) => [section, section.hidden, section.querySelector("details")?.open]);
    for (const [section] of printState) {
      section.hidden = false;
      showAppendix(section);
    }
  });
  addEventListener("afterprint", () => {
    for (const [section, hidden, open] of printState || []) {
      section.hidden = hidden;
      const panel = section.querySelector("details");
      if (panel) panel.open = open;
    }
    printState = undefined;
  });
  currentHash();
  queueUpdate();
})();
