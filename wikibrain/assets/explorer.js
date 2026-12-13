"use strict";

(() => {
  const one = (selector, root = document) => root.querySelector(selector);
  const all = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const byId = new Map();
  const nodes = new Map();
  const connections = new Map();
  const dateLabel = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" });
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  let indexRequest;
  const collectionKey = "wikibrain:context-collection";

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function anchor(text, href) {
    const link = element("a", text);
    link.href = href;
    return link;
  }

  async function readJson(href) {
    const response = await fetch(href, { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error("Could not read archive data.");
    return response.json();
  }

  function index() {
    if (!indexRequest) {
      indexRequest = readJson("/v1/explorer").then((data) => {
        for (const node of data.nodes) {
          nodes.set(node.id, node);
          connections.set(node.id, new Map());
        }
        for (const record of data.records) {
          byId.set(record.id, record);
          for (let i = 0; i < record.entries.length; i++) {
            for (const other of record.entries.slice(i + 1)) {
              const current = record.entries[i];
              if (!connections.get(current).has(other)) {
                const shared = [];
                connections.get(current).set(other, shared);
                connections.get(other).set(current, shared);
              }
              connections.get(current).get(other).push(record.id);
            }
          }
        }
        return data;
      }).catch((error) => { indexRequest = undefined; throw error; });
    }
    return indexRequest;
  }

  function notice(text) {
    const toast = one("[data-toast]");
    if (!toast) return;
    toast.textContent = text;
    toast.hidden = false;
    clearTimeout(notice.timeout);
    notice.timeout = setTimeout(() => { toast.hidden = true; }, 2400);
  }

  function collected() {
    try {
      const value = JSON.parse(localStorage.getItem(collectionKey));
      return Array.isArray(value) ? value.filter((id) => typeof id === "string" && /^[a-f0-9]{64}$/.test(id)) : [];
    } catch { return []; }
  }

  function save(ids) {
    try {
      localStorage.setItem(collectionKey, JSON.stringify([...new Set(ids)]));
      document.dispatchEvent(new CustomEvent("wikibrain:collection"));
      return true;
    } catch {
      notice("Browser storage unavailable.");
      return false;
    }
  }

  function collect(ids) {
    if (!ids.length) return;
    const old = collected();
    const next = new Set([...old, ...ids]);
    if (save([...next])) {
      const added = next.size - old.length;
      notice(added ? added + (added === 1 ? " record collected" : " records collected") : "Already in your collection");
    }
  }

  document.addEventListener("wikibrain:collect-many", (event) => collect(event.detail));

  document.addEventListener("click", ({ target }) => {
    const button = target.closest("[data-collect]");
    if (button) collect([button.dataset.collect]);
  });

  function recordHref(record) {
    return "/entries/" + encodeURIComponent(record.entry) + "?revision=" + record.revision + "#revision-" + record.revision;
  }

  function recordCard(record, onRemove) {
    const card = element("article", undefined, "visual-record");
    const text = element("div");
    const name = nodes.get(record.entry)?.title || record.entry;
    text.append(element("small", name), anchor(record.title, recordHref(record)));
    const meta = [];
    if (record.event) meta.push("Event " + record.event.slice(0, 10));
    if (record.report) meta.push("Report " + record.report.slice(0, 10));
    text.append(element("span", meta.join(" · "), "metadata"));
    const button = element("button", onRemove ? "×" : "＋", "button record-button");
    button.type = "button";
    button.setAttribute("aria-label", (onRemove ? "Remove " : "Collect ") + record.title);
    button.addEventListener("click", onRemove || (() => collect([record.id])));
    card.append(text, button);
    return card;
  }

  function iso(value) {
    return typeof value === "string" && /^\d{4}-\d{2}-\d{2}/.test(value) ? value.slice(0, 10) : null;
  }

  function timeline(root, data) {
    const range = one("[data-time-range]", root);
    const prev = one("[data-time-prev]", root);
    const next = one("[data-time-next]", root);
    const play = one("[data-time-play]", root);
    const filter = one("[data-time-filter]", root);
    const bars = one("[data-time-bars]", root);
    const home = one("[data-home-time-picks]", root);
    let selected = 0;
    let days = [];
    let timer;
    let batches = new Map();

    function stop() {
      clearInterval(timer);
      timer = undefined;
      play.textContent = "Play";
      play.setAttribute("aria-pressed", "false");
    }

    function show(value) {
      selected = Math.max(0, Math.min(value, days.length - 1));
      range.value = selected;
      prev.disabled = !days.length || selected === 0;
      next.disabled = !days.length || selected === days.length - 1;
      play.disabled = days.length < 2;
      if (!days.length) {
        one("[data-time-date]", root).textContent = "No dated records";
        return;
      }
      const date = days[selected];
      const day = batches.get(date);
      range.setAttribute("aria-valuetext", date);
      one("[data-time-date]", root).textContent = dateLabel.format(new Date(date + "T00:00:00Z"));
      if (bars) all("button", bars).forEach((button, i) => button.setAttribute("aria-pressed", String(i === selected)));
      for (const lane of ["event", "report"]) {
        const output = one("[data-time-lane=" + lane + "]", root);
        if (output) output.replaceChildren(...(day[lane].length ?
          day[lane].map((record) => recordCard(record)) : [element("p", "No " + lane + " records on this date.", "metadata")]));
      }
      if (home) {
        const records = [...new Map([...day.event, ...day.report].map((record) => [record.id, record])).values()];
        home.replaceChildren(...records.slice(0, 3).map((record) => recordCard(record)));
        if (records.length > 3) {
          home.append(anchor("Show all " + records.length + " records", "/explore?date=" + date));
        }
      }
    }

    function load(requested) {
      stop();
      batches = new Map();
      for (const record of data.records) {
        if (filter?.value && !record.entries.includes(filter.value)) continue;
        for (const lane of ["event", "report"]) {
          const date = iso(record[lane]);
          if (!date) continue;
          if (!batches.has(date)) batches.set(date, { event: [], report: [] });
          batches.get(date)[lane].push(record);
        }
      }
      days = [...batches.keys()].sort();
      range.max = Math.max(days.length - 1, 0);
      range.disabled = !days.length;
      if (bars) {
        const max = Math.max(1, ...Array.from(batches.values()).flatMap((day) => [day.event.length, day.report.length]));
        bars.replaceChildren(...days.map((date, i) => {
          const day = batches.get(date);
          const button = element("button", undefined, "date-bin");
          button.type = "button";
          button.setAttribute("aria-label", date + ", " + day.event.length + " events, " + day.report.length + " reports");
          const columns = element("span", undefined, "date-columns");
          for (const kind of ["event", "report"]) {
            const line = element("span", undefined, "date-" + kind);
            line.style.setProperty("--height", Math.round(100 * day[kind].length / max) + "%");
            columns.append(line);
          }
          button.append(columns, element("span", date.slice(5), "date-tick"));
          button.addEventListener("click", () => { stop(); show(i); });
          return button;
        }));
      }
      if (!days.length) {
        for (const output of all("[data-time-lane]", root)) output.replaceChildren(element("p", "No dated records.", "metadata"));
      }
      const focus = requested && days.includes(requested) ? days.indexOf(requested) : Math.max(0, days.length - 2);
      show(focus);
    }

    if (filter) {
      for (const node of data.nodes) filter.add(new Option(node.title, node.id));
      filter.addEventListener("change", () => load(days[selected]));
    }
    range.addEventListener("input", () => { stop(); show(Number(range.value)); });
    prev.addEventListener("click", () => { stop(); show(selected - 1); });
    next.addEventListener("click", () => { stop(); show(selected + 1); });
    play.addEventListener("click", () => {
      if (timer) { stop(); return; }
      if (selected >= days.length - 1) show(0);
      play.textContent = "Pause";
      play.setAttribute("aria-pressed", "true");
      timer = setInterval(() => {
        show(selected + 1);
        if (selected >= days.length - 1) stop();
      }, 1050);
    });
    document.addEventListener("wikibrain:motion-off", stop);
    document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); });
    load(new URLSearchParams(location.search).get("date"));
  }

  function shortest(from, to) {
    if (!from || !to || !connections.has(from) || !connections.has(to)) return [];
    const queue = [from];
    const parents = new Map([[from, null]]);
    for (const current of queue) {
      if (current === to) {
        const path = [];
        for (let step = to; step !== null; step = parents.get(step)) path.unshift(step);
        return path;
      }
      const neighbors = [...connections.get(current)].sort((a,b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
      for (const [next] of neighbors) {
        if (parents.has(next)) continue;
        parents.set(next, current);
        queue.push(next);
      }
    }
    return [];
  }

  function pathView(root, data) {
    const from = one("[data-path-from]", root);
    const to = one("[data-path-to]", root);
    const output = one("[data-path-stops]", root);
    const evidence = one("[data-path-evidence]", root);
    const pin = one("[data-path-pin]", root);
    let pathRecords = [];
    for (const node of data.nodes) {
      from.add(new Option(node.title, node.id));
      to.add(new Option(node.title, node.id));
    }
    from.value = nodes.has("cold-white") ? "cold-white" : (data.nodes[0]?.id || "");
    to.value = nodes.has("great-reread") ? "great-reread" : (data.nodes.at(-1)?.id || "");

    function run() {
      const path = shortest(from.value, to.value);
      output.replaceChildren();
      evidence.replaceChildren();
      pathRecords = [];
      pin.disabled = true;
      const status = one("[data-path-status]", root);
      if (!path.length) { status.textContent = "No shared-record path between these entries."; return; }
      if (path.length === 1) { status.textContent = "Choose two different entries."; return; }
      status.textContent = (path.length - 1) + (path.length === 2 ? " connection" : " connections");
      for (let i = 0; i < path.length; i++) {
        const id = path[i];
        const card = anchor(nodes.get(id).title, "/entries/" + encodeURIComponent(id));
        card.className = "path-stop";
        card.style.setProperty("--i", i);
        card.prepend(element("small", nodes.get(id).kind));
        output.append(card);
        if (!path[i + 1]) continue;
        const other = path[i + 1];
        const shared = connections.get(id).get(other);
        pathRecords.push(...shared);
        const arrow = element("button", shared.length + (shared.length === 1 ? " record" : " records"), "path-hop");
        const edgeId = "path-edge-" + i;
        arrow.type = "button";
        arrow.addEventListener("click", () => {
          const edge = document.getElementById(edgeId);
          edge.open = true;
          edge.scrollIntoView({ behavior: reduced.matches || motionPaused() ? "instant" : "smooth", block: "nearest" });
          edge.querySelector("summary").focus({ preventScroll: true });
        });
        output.append(arrow);
        const section = element("details", undefined, "panel padded path-edge");
        section.id = edgeId;
        section.open = i === 0;
        section.append(element("summary", nodes.get(id).title + " ↔ " + nodes.get(other).title));
        section.append(...shared.map((id) => recordCard(byId.get(id))));
        evidence.append(section);
      }
      pin.disabled = !pathRecords.length;
    }
    one("[data-path-run]", root).addEventListener("click", run);
    one("[data-path-flip]", root).addEventListener("click", () => {
      [from.value, to.value] = [to.value, from.value];
      run();
    });
    pin.addEventListener("click", () => collect(pathRecords));
    run();
  }

  function collectionView(root, data) {
    const picker = one("[data-collection-entry]", root);
    const list = one("[data-collection-list]", root);
    const count = one("[data-collection-count]", root);
    const status = one("[data-context-status]", root);
    for (const node of data.nodes) picker.add(new Option(node.title, node.id));
    function render() {
      const records = collected().map((id) => byId.get(id)).filter(Boolean);
      count.textContent = records.length;
      list.replaceChildren(...(records.length ?
        records.map((record) => recordCard(record, () => save(collected().filter((id) => id !== record.id)))) :
        [element("p", "Collect records from the time slider, a path, or any article.", "metadata")]));
      for (const control of all("[data-context-copy],[data-context-download],[data-collection-clear]", root)) {
        control.disabled = !records.length;
      }
    }
    async function pack() {
      const ids = collected().filter((id) => byId.has(id));
      const packets = await Promise.all(ids.map((id) => readJson("/v1/packets/" + id)));
      return JSON.stringify({
        format: "wikibrain-context", version: 1,
        task: one("[data-context-task]", root).value,
        records: packets,
      }, null, 2);
    }
    function handle(button, action, message) {
      button.addEventListener("click", async () => {
        button.disabled = true;
        status.textContent = "Preparing context…";
        try { await action(pack); status.textContent = message; }
        catch { status.textContent = "Could not complete the export. Try downloading JSON if clipboard access is blocked."; }
        finally { render(); }
      });
    }
    one("[data-collection-add]", root).addEventListener("click", () => collect(
      data.records.filter((record) => record.entries.includes(picker.value)).map((record) => record.id)));
    one("[data-collection-clear]", root).addEventListener("click", () => { save([]); status.textContent = ""; });
    handle(one("[data-context-copy]", root), async (data) => {
      if (typeof ClipboardItem === "function" && navigator.clipboard.write) {
        await navigator.clipboard.write([new ClipboardItem({ "text/plain": data().then((text) => new Blob([text], { type: "text/plain" })) })]);
      } else { await navigator.clipboard.writeText(await data()); }
    }, "Context copied.");
    handle(one("[data-context-download]", root), async (data) => {
      const url = URL.createObjectURL(new Blob([await data()], { type: "application/json" }));
      const link = anchor("", url);
      link.download = "wikibrain-context.json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }, "Download ready.");
    document.addEventListener("wikibrain:collection", render);
    render();
  }

  const tools = [["Time slider", "/explore"], ["Trace a path", "/explore?view=paths"],
    ["Context collection", "/explore?view=collection"], ["Timeline", "/timeline"], ["Connections", "/graph"],
    ["Source archive", "/sources"], ["Compare sources", "/evidence"], ["Artwork", "/artwork"]];

  function matches(value) {
    const query = value.trim().toLowerCase();
    const results = [];
    for (const node of nodes.values()) {
      if (!query || node.title.toLowerCase().includes(query)) results.push([node.title, "/entries/" + node.id, node.kind]);
    }
    if (query) {
      for (const record of byId.values()) {
        if (record.title.toLowerCase().includes(query)) results.push([record.title, recordHref(record), "record"]);
      }
    }
    return results;
  }

  function jump() {
    const dialog = one("[data-command-dialog]");
    if (!dialog) return;
    const input = one("[data-command-input]", dialog);
    const output = one("[data-command-results]", dialog);
    let active = 0;
    function highlight(rows) {
      rows.forEach((link, i) => link.classList.toggle("active", active === i));
      if (rows[active]) rows[active].scrollIntoView({ block: "nearest" });
    }
    function render() {
      const value = input.value.trim();
      const directions = tools.filter(([label]) => !value || label.toLowerCase().includes(value.toLowerCase()))
        .map(([label, url]) => [label, url, "tool"]);
      const rows = [...directions, ...matches(value)].slice(0, 12);
      rows.push(["Search archived sources" + (value ? " for “" + value + "”" : ""),
        value ? "/search?q=" + encodeURIComponent(value) : "/sources", "search"]);
      active = 0;
      output.replaceChildren(...rows.map(([title, url, kind]) => {
        const row = anchor(title, url);
        row.append(element("small", kind));
        return row;
      }));
      highlight(all("a", output));
    }
    function open() {
      if (dialog.open) return;
      dialog.showModal();
      input.value = "";
      input.focus();
      render();
      index().then(render).catch(() => {});
    }
    one("[data-command-open]").addEventListener("click", open);
    document.addEventListener("keydown", (event) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        open();
      }
    });
    input.addEventListener("input", render);
    input.addEventListener("keydown", (event) => {
      const rows = all("a", output);
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (!rows.length) return;
        active = (active + rows.length + (event.key === "ArrowDown" ? 1 : -1)) % rows.length;
        highlight(rows);
      } else if (event.key === "Enter") {
        event.preventDefault();
        rows[active]?.click();
      }
    });
  }

  function motionPaused() {
    return document.documentElement.dataset.motion === "off";
  }

  function motion() {
    const toggle = one("[data-motion-toggle]");
    const appearance = document.documentElement;
    try { if (localStorage.getItem("wikibrain:motion") === "off") appearance.dataset.motion = "off"; } catch {}
    function reflect() {
      if (!toggle) return;
      toggle.textContent = motionPaused() ? "Resume motion" : "Pause motion";
      toggle.setAttribute("aria-pressed", String(motionPaused()));
    }
    toggle?.addEventListener("click", () => {
      appearance.dataset.motion = motionPaused() ? "on" : "off";
      try { localStorage.setItem("wikibrain:motion", appearance.dataset.motion); } catch {}
      if (motionPaused()) document.dispatchEvent(new CustomEvent("wikibrain:motion-off"));
      document.dispatchEvent(new CustomEvent("wikibrain:motion"));
      reflect();
    });
    reflect();
  }

  function home() {
    const hero = one("[data-reactive-hero]");
    const player = one("[data-home-player]");
    if (!hero || !player) return;
    const field = one("[data-hero-input]", hero);
    const results = one("[data-hero-results]", hero);
    let last = 0;
    field.addEventListener("input", async () => {
      const sequence = ++last;
      const value = field.value.trim();
      if (value.length < 2) { results.hidden = true; return; }
      try { await index(); } catch { return; }
      if (sequence !== last) return;
      const items = matches(value).slice(0, 4);
      results.replaceChildren(...items.map(([title, url, kind]) => {
        const tile = anchor(title, url);
        tile.append(element("small", kind));
        return tile;
      }), anchor("Search all sources →", "/search?q=" + encodeURIComponent(value)));
      results.hidden = false;
    });
    hero.addEventListener("focusout", () => setTimeout(() => {
      if (!hero.contains(document.activeElement)) results.hidden = true;
    }, 0));
    field.addEventListener("keydown", (event) => {
      if (event.key === "Escape") results.hidden = true;
      if (event.key === "ArrowDown" && !results.hidden) {
        event.preventDefault();
        one("a", results)?.focus();
      }
    });
    for (const tile of [hero, ...all(".entry-card, .metric")]) {
      tile.addEventListener("pointermove", (event) => {
        if (motionPaused() || reduced.matches) return;
        const box = tile.getBoundingClientRect();
        const x = Math.max(0, Math.min(1, (event.clientX - box.left) / box.width));
        const y = Math.max(0, Math.min(1, (event.clientY - box.top) / box.height));
        tile.style.setProperty("--pointer-x", (x * 100) + "%");
        tile.style.setProperty("--pointer-y", (y * 100) + "%");
        tile.style.setProperty("--shift-x", ((x - .5) * 14) + "px");
        tile.style.setProperty("--shift-y", ((y - .5) * 14) + "px");
      });
      tile.addEventListener("pointerleave", () => {
        tile.style.setProperty("--shift-x", "0px");
        tile.style.setProperty("--shift-y", "0px");
      });
    }
    if ("IntersectionObserver" in window) {
      const reveal = new IntersectionObserver((entries, observer) => {
        for (const item of entries) {
          if (!item.isIntersecting) continue;
          item.target.classList.add("in-view");
          observer.unobserve(item.target);
        }
      }, { threshold: .14 });
      for (const item of all(".metrics, .home-player, .section-heading, .entry-card, .art-banner")) {
        item.classList.add("reveal");
        reveal.observe(item);
      }
    }
    index().then((data) => timeline(player, data)).catch(() => {
      one("[data-time-date]", player).textContent = "Timeline unavailable";
    });
  }

  motion();
  jump();
  home();
  const workspace = one("[data-explorer]");
  if (workspace) {
    index().then((data) => {
      const mode = workspace.dataset.mode;
      const panel = one("[data-explore-view=" + mode + "]", workspace);
      if (mode === "timeline") timeline(panel, data);
      if (mode === "paths") pathView(panel, data);
      if (mode === "collection") collectionView(panel, data);
    }).catch(() => {
      const error = one("[data-explorer-error]", workspace);
      error.hidden = false;
      error.textContent = "Could not load archive metadata.";
    });
  }
})();
