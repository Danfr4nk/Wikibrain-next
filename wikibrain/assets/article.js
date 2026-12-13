"use strict";

(() => {
  const select = (query, root = document) => root.querySelector(query);
  const list = (query, root = document) => Array.from(root.querySelectorAll(query));
  const media = matchMedia("(prefers-reduced-motion: reduce)");
  const mutedMotion = () => media.matches || document.documentElement.dataset.motion === "off";
  const mast = select("[data-article-mast]");
  const root = select("[data-article-reader]");

  function trackPointer(surface) {
    surface.addEventListener("pointermove", (event) => {
      if (event.pointerType === "touch" || mutedMotion()) return;
      const rect = surface.getBoundingClientRect();
      const x = (event.clientX - rect.left) / rect.width;
      const y = (event.clientY - rect.top) / rect.height;
      surface.style.setProperty("--light-x", (x * 100) + "%");
      surface.style.setProperty("--light-y", (y * 100) + "%");
      surface.style.setProperty("--tilt-x", ((0.5 - y) * 9) + "deg");
      surface.style.setProperty("--tilt-y", ((x - 0.5) * 12) + "deg");
    });
    surface.addEventListener("pointerleave", () => {
      surface.style.setProperty("--tilt-x", "0deg");
      surface.style.setProperty("--tilt-y", "0deg");
    });
  }

  if (mast) {
    trackPointer(mast);
    list("[data-orbit-number]", mast).forEach((node) => {
      const i = Number(node.dataset.orbitNumber);
      node.style.setProperty("--turn", (i * 137.5) + "deg");
      node.style.setProperty("--radius", (44 + (i % 4) * 21) + "px");
    });
  }

  function contentReader() {
    if (!root) return;
    const progress = select(".reader-progress span", root);
    const section = select("[data-article-text]", root);
    const panels = list("[data-article-record]", root);
    const matches = list("[data-outline-row]", root);
    const status = select("[data-article-filter-status]", root);
    const dateButtons = list("[data-map-date]", root);
    const placementButtons = list("[data-place-filter]", root);
    const mobileJump = select("[data-mobile-record-jump]", root);
    mobileJump?.addEventListener("change", () => {
      if (mobileJump.value) location.hash = mobileJump.value;
    });
    let date = null;
    let mode = null;
    let placement = "all";
    let scheduled;
    let active;
    let scrollable = panels;

    function measure() {
      scheduled = undefined;
      const start = section.getBoundingClientRect();
      const length = start.height - innerHeight * 0.60;
      const fraction = length > 0 ? Math.max(0, Math.min(1, (innerHeight * .22 - start.top) / length)) : 0;
      progress.style.transform = "scaleX(" + fraction + ")";
      const baseline = innerHeight * .33;
      let candidate = scrollable[0];
      for (const item of scrollable) {
        if (item.getBoundingClientRect().top <= baseline) candidate = item;
      }
      if (candidate?.id === active) return;
      active = candidate?.id;
      for (const item of matches) {
        const link = item.firstElementChild;
        if (link.hash === "#" + active) link.setAttribute("aria-current", "location");
        else link.removeAttribute("aria-current");
      }
    }

    function schedule() {
      if (scheduled === undefined) scheduled = requestAnimationFrame(measure);
    }
    function filters(announce = true) {
      scrollable = [];
      for (const panel of panels) {
        const show = (placement === "all" || panel.dataset.placing === placement) &&
          (!date || (mode === "event" ? panel.dataset.eventDate : panel.dataset.reportDate) === date);
        panel.hidden = !show;
        if (show) scrollable.push(panel);
      }
      const visible = new Set(scrollable.map((panel) => panel.id));
      for (const item of matches) item.hidden = !visible.has(item.firstElementChild.hash.slice(1));
      for (const button of dateButtons) {
        button.setAttribute("aria-pressed", String(button.dataset.mapDate === date && button.dataset.mapMode === mode));
      }
      for (const button of placementButtons) {
        button.setAttribute("aria-pressed", String(button.dataset.placeFilter === placement));
      }
      status.replaceChildren();
      if (announce && (date || placement !== "all")) {
        const message = document.createElement("span");
        const parts = [scrollable.length + (scrollable.length === 1 ? " matching record" : " matching records")];
        if (date) parts.push((mode === "event" ? "Event" : "Report") + " date " + date);
        message.textContent = parts.join(" · ");
        const reset = document.createElement("button");
        reset.className = "button secondary";
        reset.type = "button";
        reset.textContent = "Clear filters";
        reset.addEventListener("click", () => {
          date = mode = null;
          placement = "all";
          filters();
          (placementButtons[0] || select("[data-focus-article]", root)).focus();
        });
        status.append(message, reset);
      }
      schedule();
    }
    for (const button of dateButtons) {
      button.style.setProperty("--density", button.dataset.density);
      button.addEventListener("click", () => {
        if (date === button.dataset.mapDate && mode === button.dataset.mapMode) {
          date = mode = null;
        } else {
          date = button.dataset.mapDate;
          mode = button.dataset.mapMode;
        }
        filters();
      });
    }
    for (const button of placementButtons) {
      button.addEventListener("click", () => { placement = button.dataset.placeFilter; filters(); });
    }
    addEventListener("scroll", schedule, { passive: true });
    addEventListener("resize", schedule);
    addEventListener("hashchange", () => {
      if (!location.hash) return;
      const target = panels.find((item) => "#" + item.id === location.hash);
      if (target?.hidden) {
        date = mode = null;
        placement = "all";
        filters();
        target.scrollIntoView();
      }
    });
    select("[data-focus-article]", root).addEventListener("click", (event) => {
      const active = root.classList.toggle("focus-article");
      event.currentTarget.textContent = active ? "Exit focus" : "Focus reading";
      event.currentTarget.setAttribute("aria-pressed", String(active));
      schedule();
    });
    select("[data-collect-article]", root).addEventListener("click", (event) => {
      const ids = event.currentTarget.dataset.collectArticle.split(" ");
      document.dispatchEvent(new CustomEvent("wikibrain:collect-many", { detail: ids }));
    });
    filters(false);
  }

  function evidenceDrawer() {
    const dialog = select("[data-evidence-drawer]");
    if (!dialog) return;
    const heading = select("[data-evidence-title]", dialog);
    const body = select("[data-evidence-body]", dialog);
    const link = select("[data-evidence-link]", dialog);
    const copy = select("[data-evidence-copy]", dialog);
    let requestId = 0;
    for (const citation of list("[data-evidence-peek]")) {
      citation.addEventListener("click", async (event) => {
        if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        const mine = ++requestId;
        heading.textContent = "Source excerpt";
        body.textContent = "Loading archived lines…";
        link.href = citation.href;
        copy.textContent = "Copy citation";
        dialog.showModal();
        try {
          const response = await fetch(citation.dataset.evidencePeek);
          if (!response.ok) throw new Error("source");
          const record = await response.json();
          if (mine !== requestId || !dialog.open) return;
          heading.textContent = record.path;
          const description = document.createElement("p");
          description.className = "metadata";
          description.textContent = "Lines " + record.first + "–" + record.last + " · SHA-256 " + record.sha256;
          const lines = document.createElement("ol");
          lines.className = "source-lines";
          for (const passage of record.passages) {
            const line = document.createElement("li");
            line.value = passage.line_number;
            line.textContent = passage.text;
            lines.append(line);
          }
          body.replaceChildren(description, lines);
        } catch {
          if (mine === requestId) body.textContent = "Could not load the excerpt. Open the source to retry.";
        }
      });
    }
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(link.href); copy.textContent = "Citation copied"; }
      catch { copy.textContent = "Clipboard unavailable"; }
    });
  }

  function coverStudio() {
    const studio = select("[data-cover-studio]");
    const hero = select("[data-reactive-hero]");
    if (!studio || !hero) return;
    const artwork = [
      ["/assets/art/cold-white.png", "Cold White cover featuring the SNOB SQUAD pizza mascot"],
      ["/assets/art/cut-it-clean.png", "Cut It Clean cover featuring the SNOB SQUAD hot dog mascot"],
    ];
    const image = select("[data-studio-image]", studio);
    const stage = select("[data-studio-art]", studio);
    trackPointer(stage);
    select("[data-cover-open]").addEventListener("click", () => studio.showModal());
    const buttons = list("[data-cover-select]", studio);
    function show(index) {
      [image.src, image.alt] = artwork[index];
      buttons.forEach((button, i) => button.setAttribute("aria-pressed", String(i === index)));
      if (!mutedMotion()) image.animate(
        [{ opacity: .35, transform: "scale(.97)", filter: "blur(4px)" }, { opacity: 1, transform: "scale(1)", filter: "blur(0px)" }],
        { duration: 440, easing: "cubic-bezier(.2,.7,.3,1)" },
      );
      return index;
    }
    let selected = 0;
    buttons.forEach((button, index) => button.addEventListener("click", () => { selected = show(index); }));
    studio.addEventListener("keydown", (event) => {
      if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault();
        selected = show(1 - selected);
      }
    });
    for (const button of list("[data-hero-tone]", hero)) {
      button.addEventListener("click", () => {
        hero.dataset.tone = button.dataset.heroTone;
        for (const option of list("[data-hero-tone]", hero)) {
          option.setAttribute("aria-pressed", String(option === button));
        }
        if (!mutedMotion()) {
          hero.animate([{ filter: "brightness(1.14)" }, { filter: "brightness(1)" }], { duration: 560 });
        }
      });
    }
  }

  contentReader();
  evidenceDrawer();
  coverStudio();
})();
