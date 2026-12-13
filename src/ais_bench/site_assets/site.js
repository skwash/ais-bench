// Draws the charts of a page with Observable Plot. The page holds the chart data as inline JSON.
(() => {
  const dataElement = document.getElementById("page-data");
  const specs = dataElement ? JSON.parse(dataElement.textContent).charts : {};
  const schemeQuery = matchMedia("(prefers-color-scheme: dark)");
  const NARROW_WIDTH = 560;
  const CHAR_WIDTH = 6.6;

  const colorMode = () => (document.documentElement.dataset.bsTheme === "dark" ? "dark" : "light");
  const cssValue = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const plotStyle = { background: "var(--bs-body-bg)", color: "var(--bs-body-color)", fontSize: "12px", fontFamily: "inherit" };
  const formatCount = (value) => value.toLocaleString("en-US");

  function layout(labels, width) {
    const narrow = width < NARROW_WIDTH;
    const longest = Math.max(...labels.map((label) => label.length));
    return { narrow, marginLeft: narrow ? 8 : Math.ceil(longest * CHAR_WIDTH) + 10, step: narrow ? 44 : 28 };
  }

  function nameAbove(rows) {
    return Plot.text(rows, { x: 0, y: "label", text: "label", textAnchor: "start", dy: -16, fill: "currentColor", fontWeight: 600 });
  }

  function barChart(element, spec) {
    const width = element.clientWidth;
    const labels = spec.rows.map((row) => row.label);
    const { narrow, marginLeft, step } = layout(labels, width);
    element.replaceChildren(
      Plot.plot({
        width,
        height: spec.rows.length * step + 56,
        marginBottom: 42,
        marginLeft,
        marginRight: 64,
        marginTop: narrow ? 14 : 6,
        style: plotStyle,
        x: {
          label: spec.unit,
          labelAnchor: "center",
          grid: true,
          tickFormat: (value) => d3.format("~s")(value).replace("G", "B"),
          ticks: narrow ? 4 : 6,
        },
        y: { label: null, domain: labels, axis: narrow ? null : "left", padding: narrow ? 0.55 : 0.3 },
        color: { type: "categorical", domain: labels, range: spec.rows.map((row) => row.color) },
        marks: [
          Plot.barX(spec.rows, { x: "value", y: "label", fill: "label", rx: 3, tip: true, title: "tip" }),
          Plot.text(spec.rows, { x: "value", y: "label", text: (row) => d3.format(".3~s")(row.value), dx: 5, textAnchor: "start", fill: "currentColor" }),
          narrow ? nameAbove(spec.rows) : null,
          Plot.ruleX([0]),
        ],
      }),
    );
  }

  function stackChart(element, spec) {
    const colors = spec.colors[colorMode()];
    const names = spec.names.map((entry) => entry.name);
    const texts = Object.fromEntries(spec.names.map((entry) => [entry.name, entry.text]));
    const labels = spec.rows.map((row) => row.label);
    const width = element.clientWidth;
    const { narrow, marginLeft, step } = layout(labels, width);
    const cells = spec.rows.flatMap((row) => {
      const total = row.parts.reduce((sum, part) => sum + part.count, 0);
      return row.parts.map((part) => ({
        label: row.label,
        outcome: texts[part.name],
        count: part.count,
        tip: `${row.label}\n${texts[part.name]}: ${formatCount(part.count)} of ${formatCount(total)} (${((part.count / total) * 100).toFixed(2)}%)`,
      }));
    });
    const legend = document.querySelector(`[data-legend="${element.dataset.chart}"]`);
    if (legend) {
      legend.replaceChildren(
        ...names.map((name) => {
          const item = document.createElement("span");
          const swatch = document.createElement("i");
          swatch.style.background = colors[name];
          item.append(swatch, texts[name]);
          return item;
        }),
      );
    }
    element.replaceChildren(
      Plot.plot({
        width,
        height: spec.rows.length * step + 56,
        marginBottom: 42,
        marginLeft,
        marginRight: 12,
        marginTop: narrow ? 14 : 6,
        style: plotStyle,
        x: { label: "share of the total (%)", labelAnchor: "center", percent: true, grid: true },
        y: { label: null, domain: labels, axis: narrow ? null : "left", padding: narrow ? 0.55 : 0.3 },
        color: { domain: names.map((name) => texts[name]), range: names.map((name) => colors[name]) },
        marks: [
          Plot.barX(
            cells,
            Plot.stackX({ x: "count", y: "label", fill: "outcome", offset: "normalize", stroke: cssValue("--bs-body-bg"), strokeWidth: 2, tip: true, title: "tip" }),
          ),
          narrow ? nameAbove(spec.rows) : null,
          Plot.ruleX([0]),
        ],
      }),
    );
  }

  const drawers = { bar: barChart, stack: stackChart };
  const widths = new Map();

  function draw(element) {
    if (!window.Plot || !element.clientWidth) return;
    const spec = specs[element.dataset.chart];
    drawers[spec.kind](element, spec);
    widths.set(element, element.clientWidth);
  }

  const charts = [...document.querySelectorAll(".chart[data-chart]")];
  const observer = new ResizeObserver((entries) => {
    for (const entry of entries) {
      if (Math.round(entry.contentRect.width) !== Math.round(widths.get(entry.target) ?? -1)) draw(entry.target);
    }
  });
  charts.forEach((element) => {
    draw(element);
    observer.observe(element);
  });

  // ---- Theme: Light, Dark, or System. The head script sets the first value before the first paint.
  const THEME_KEY = "ais-bench-theme";
  const THEME_LABELS = { light: "Light", dark: "Dark", system: "System" };
  const root = document.documentElement;

  function storedTheme() {
    try {
      const value = localStorage.getItem(THEME_KEY);
      return value === "light" || value === "dark" ? value : "system";
    } catch {
      return "system";
    }
  }

  function applyTheme(choice) {
    const theme = choice === "system" ? (schemeQuery.matches ? "dark" : "light") : choice;
    const changed = root.dataset.bsTheme !== theme;
    root.dataset.themeChoice = choice;
    root.dataset.bsTheme = theme;
    document.querySelectorAll("[data-theme-choice]").forEach((item) => {
      const active = item.dataset.themeChoice === choice;
      item.classList.toggle("active", active);
      item.setAttribute("aria-pressed", String(active));
    });
    document.querySelectorAll("[data-theme-icon]").forEach((icon) => {
      icon.hidden = icon.dataset.themeIcon !== choice;
    });
    document.querySelectorAll("[data-theme-label]").forEach((label) => {
      label.textContent = THEME_LABELS[choice];
    });
    document.querySelectorAll("[data-theme-button]").forEach((button) => {
      button.setAttribute("aria-label", `Color theme: ${THEME_LABELS[choice]}`);
    });
    if (changed) charts.forEach(draw);
  }

  function chooseTheme(choice) {
    try {
      if (choice === "system") localStorage.removeItem(THEME_KEY);
      else localStorage.setItem(THEME_KEY, choice);
    } catch {
      // The storage is blocked. The choice holds for this page only.
    }
    applyTheme(choice);
  }

  applyTheme(storedTheme());
  document.querySelectorAll("[data-theme-choice]").forEach((item) => {
    item.addEventListener("click", () => chooseTheme(item.dataset.themeChoice));
  });
  schemeQuery.addEventListener("change", () => {
    if (storedTheme() === "system") applyTheme("system");
  });
  window.addEventListener("storage", (event) => {
    if (event.key === THEME_KEY) applyTheme(storedTheme());
  });

  // ---- Tooltips and popovers. A popover takes its content from the hidden text in its trigger.
  document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach((element) => new bootstrap.Tooltip(element));

  function popoverContent(trigger) {
    const body = document.createElement("div");
    const source = trigger.querySelector("[data-popover-source]");
    if (source) [...source.children].forEach((part) => body.append(part.cloneNode(true)));
    return body;
  }

  const popovers = [...document.querySelectorAll("[data-popover]")].map(
    (trigger) =>
      new bootstrap.Popover(trigger, {
        trigger: "hover focus",
        html: true,
        container: "body",
        placement: "auto",
        fallbackPlacements: ["top", "bottom", "left", "right"],
        title: trigger.dataset.popoverTitle,
        content: () => popoverContent(trigger),
        customClass: "ais-popover",
      }),
  );
  const hidePopovers = () => popovers.forEach((popover) => popover.hide());
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") hidePopovers();
  });

  // ---- Filters: the library selection (and, on the Overview, the category selection and the view) in the URL hash.
  const filterBar = document.querySelector("[data-filter-bar]");
  if (filterBar) initFilters(filterBar);

  function initFilters(bar) {
    const buttons = (attribute) => [...bar.querySelectorAll(`[${attribute}]`)];
    const allLibs = buttons("data-filter-lib").map((button) => button.dataset.filterLib);
    const allCats = buttons("data-filter-cat").map((button) => button.dataset.filterCat);
    const groupLibs = {};
    buttons("data-filter-lib").forEach((button) => {
      (groupLibs[button.dataset.group] ||= []).push(button.dataset.filterLib);
    });
    const status = bar.querySelector("[data-filter-status]");
    const state = { libs: new Set(allLibs), cats: new Set(allCats), view: "cards" };

    function readHash() {
      const values = Object.fromEntries(
        location.hash
          .slice(1)
          .split("&")
          .filter((part) => part.includes("="))
          .map((part) => part.split("=")),
      );
      const pick = (text, all) => {
        const chosen = (text || "").split(",").filter((name) => all.includes(name));
        return new Set(chosen.length ? chosen : all);
      };
      state.libs = pick(values.libs, allLibs);
      state.cats = pick(values.cats, allCats);
      state.view = values.view === "matrix" ? "matrix" : "cards";
    }

    function writeHash() {
      const parts = [];
      if (state.libs.size < allLibs.length) parts.push(`libs=${allLibs.filter((n) => state.libs.has(n)).join(",")}`);
      if (state.cats.size < allCats.length) parts.push(`cats=${allCats.filter((n) => state.cats.has(n)).join(",")}`);
      if (state.view === "matrix") parts.push("view=matrix");
      history.replaceState(null, "", parts.length ? `#${parts.join("&")}` : location.pathname + location.search);
    }

    const sameSet = (set, names) => set.size === names.length && names.every((name) => set.has(name));

    function setPressed(button, pressed) {
      button.classList.toggle("active", pressed);
      button.setAttribute("aria-pressed", String(pressed));
    }

    function render() {
      hidePopovers();
      const libsAll = state.libs.size === allLibs.length;
      const catsAll = state.cats.size === allCats.length;
      buttons("data-filter-lib").forEach((b) => setPressed(b, !libsAll && state.libs.has(b.dataset.filterLib)));
      buttons("data-filter-cat").forEach((b) => setPressed(b, !catsAll && state.cats.has(b.dataset.filterCat)));
      buttons("data-filter-group").forEach((b) => {
        setPressed(b, !libsAll && sameSet(state.libs, groupLibs[b.dataset.filterGroup] || []));
      });
      buttons("data-filter-all").forEach((b) => setPressed(b, b.dataset.filterAll === "libs" ? libsAll : catsAll));
      buttons("data-view-choice").forEach((b) => setPressed(b, b.dataset.viewChoice === state.view));
      document.querySelectorAll("[data-lib]").forEach((element) => {
        element.hidden = !state.libs.has(element.dataset.lib);
      });
      document.querySelectorAll("[data-cat]").forEach((element) => {
        element.hidden = !state.cats.has(element.dataset.cat);
      });
      document.querySelectorAll("[data-view-panel]").forEach((panel) => {
        panel.hidden = panel.dataset.viewPanel !== state.view;
      });
      document.querySelectorAll("[data-lib-section]").forEach((section) => {
        section.hidden = !section.querySelector("[data-lib]:not([hidden])");
      });
      document.querySelectorAll("[data-group-head]").forEach((cell) => {
        const table = cell.closest("table");
        const visible = [...table.querySelectorAll(`thead th[data-lib]:not([hidden])`)].filter(
          (th) => groupOfLib(th.dataset.lib) === cell.dataset.groupHead,
        ).length;
        cell.colSpan = Math.max(visible, 1);
        cell.hidden = visible === 0;
      });
      document.querySelectorAll("[data-span-visible]").forEach((cell) => {
        const header = cell.closest("table").tHead.rows[cell.closest("table").tHead.rows.length - 1];
        cell.colSpan = [...header.cells].filter((th) => !th.hidden).length;
      });
      if (status) {
        const text = `Showing ${state.libs.size} of ${allLibs.length} libraries`;
        status.textContent = allCats.length ? `${text} and ${state.cats.size} of ${allCats.length} categories.` : `${text}.`;
      }
    }

    function groupOfLib(name) {
      return bar.querySelector(`[data-filter-lib="${name}"]`)?.dataset.group;
    }

    function update() {
      writeHash();
      render();
    }

    function toggle(set, name, all) {
      if (set.size === all.length) return new Set([name]);
      const next = new Set(set);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next.size ? next : new Set(all);
    }

    bar.addEventListener("click", (event) => {
      const button = event.target.closest("button");
      if (!button || !bar.contains(button)) return;
      const data = button.dataset;
      if (data.filterLib) state.libs = toggle(state.libs, data.filterLib, allLibs);
      else if (data.filterCat) state.cats = toggle(state.cats, data.filterCat, allCats);
      else if (data.filterGroup) state.libs = new Set(groupLibs[data.filterGroup]);
      else if (data.filterAll === "libs") state.libs = new Set(allLibs);
      else if (data.filterAll === "cats") state.cats = new Set(allCats);
      else if (data.viewChoice) state.view = data.viewChoice;
      else return;
      update();
    });
    window.addEventListener("hashchange", () => {
      if (/(^#|&)(libs|cats|view)=/.test(location.hash)) {
        readHash();
        render();
      }
    });
    readHash();
    render();
  }
})();
