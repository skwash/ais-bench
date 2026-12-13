// Draws the charts of a page with Observable Plot. The page holds the chart data as inline JSON.
(() => {
  const dataElement = document.getElementById("page-data");
  const specs = dataElement ? JSON.parse(dataElement.textContent).charts : {};
  const schemeQuery = matchMedia("(prefers-color-scheme: dark)");
  const NARROW_WIDTH = 560;
  const CHAR_WIDTH = 6.6;

  const colorMode = () => (schemeQuery.matches ? "dark" : "light");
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

  schemeQuery.addEventListener("change", (event) => {
    document.documentElement.dataset.bsTheme = event.matches ? "dark" : "light";
    charts.forEach(draw);
  });

  document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach((element) => new bootstrap.Tooltip(element));
})();
