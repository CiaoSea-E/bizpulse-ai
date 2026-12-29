import { detectMetricType, formatAxisCompact, formatDateVi, getCssVar, getFriendlyColName, isIsoDateString } from "./utils.js?v=2.7";

let chartInstances = {};

function isDarkTheme() {
  return document.documentElement.getAttribute("data-theme") === "dark";
}

export function destroyAllCharts() {
  Object.values(chartInstances).forEach((chart) => {
    if (chart && typeof chart.destroy === "function") chart.destroy();
  });
  chartInstances = {};
}

export function updateAllChartsTheme() {
  const tickColor = getCssVar("--chart-tick") || "#71717A";
  const gridColor = getCssVar("--chart-grid") || "rgba(24, 24, 27, 0.07)";
  const barColor = getCssVar("--chart-bar") || "rgba(13, 148, 136, 0.85)";
  const lineColor = getCssVar("--chart-line") || "#2563EB";
  const isDark = isDarkTheme();

  for (const chart of Object.values(chartInstances)) {
    if (!chart) continue;
    const type = chart.config.type;
    if (type !== "pie" && chart.options.scales) {
      if (chart.options.scales.x) {
        chart.options.scales.x.ticks.color = tickColor;
        if (chart.options.scales.x.grid) chart.options.scales.x.grid.color = gridColor;
      }
      if (chart.options.scales.y) {
        chart.options.scales.y.ticks.color = tickColor;
        if (chart.options.scales.y.grid) chart.options.scales.y.grid.color = gridColor;
      }
    }
    if (chart.options.plugins?.legend?.labels) {
      chart.options.plugins.legend.labels.color = tickColor;
    }
    if (chart.options.plugins?.tooltip) {
      chart.options.plugins.tooltip.backgroundColor = isDark ? "#18181B" : "#09090B";
      chart.options.plugins.tooltip.titleColor = "#FAFAFA";
      chart.options.plugins.tooltip.bodyColor = "#E4E4E7";
      chart.options.plugins.tooltip.borderColor = isDark ? "#3F3F46" : "#27272A";
      chart.options.plugins.tooltip.borderWidth = 1;
    }
    if (type === "bar" && chart.data?.datasets?.[0]) {
      chart.data.datasets[0].backgroundColor = barColor;
    } else if (type === "line" && chart.data?.datasets?.[0]) {
      chart.data.datasets[0].borderColor = lineColor;
      chart.data.datasets[0].pointBackgroundColor = lineColor;
    }
    chart.update();
  }
}

export function renderChart(canvasId, chartCfg, rows, titleElId = "") {
  const ctx = document.getElementById(canvasId);
  if (!ctx || !window.Chart) return;

  const palette = ["#0D9488", "#2563EB", "#6366F1", "#D97706", "#EC4899", "#10B981", "#8B5CF6"];
  const tickColor = getCssVar("--chart-tick") || "#71717A";
  const gridColor = getCssVar("--chart-grid") || "rgba(24, 24, 27, 0.07)";
  const barColor = getCssVar("--chart-bar") || "rgba(13, 148, 136, 0.85)";
  const lineColor = getCssVar("--chart-line") || "#2563EB";
  const isDark = isDarkTheme();
  const chartType = chartCfg.type === "pie" ? "pie" : chartCfg.type === "line" ? "line" : "bar";
  const friendlyMetric = getFriendlyColName(chartCfg.value_col);

  const colNameStr = String(chartCfg.value_col || "");
  const metricType = detectMetricType(colNameStr);
  const isPctMetric = metricType === "percent";
  const isMoneyMetric = metricType === "money";
  const useAverageOnDup =
    metricType === "percent" || /(^|_)(avg|mean|unit_price|cost_price)(_|$)|stock/i.test(colNameStr);

  // Format date labels consistently for time series / ISO dates; preserve null/invalid as null (never coerce to 0)
  const rawPairs = rows.map((r) => {
    const rawLbl = r[chartCfg.label_col];
    const lblStr = isIsoDateString(rawLbl) ? formatDateVi(rawLbl) : String(rawLbl ?? "");
    const rawVal = r[chartCfg.value_col];
    const numVal = rawVal === null || rawVal === undefined || rawVal === "" ? null : Number(rawVal);
    return {
      rawLabel: String(rawLbl ?? ""),
      label: lblStr,
      value: numVal !== null && Number.isFinite(numVal) ? numVal : null,
    };
  });

  const hasDuplicates = new Set(rawPairs.map((p) => p.label)).size < rawPairs.length;
  let points;
  if (hasDuplicates) {
    const aggMap = new Map();
    for (const p of rawPairs) {
      const prev = aggMap.get(p.label) || { sum: 0, count: 0 };
      if (p.value !== null && Number.isFinite(p.value)) {
        prev.sum += p.value;
        prev.count += 1;
      }
      aggMap.set(p.label, prev);
    }
    points = Array.from(aggMap.entries()).map(([label, agg]) => ({
      label,
      value: agg.count === 0 ? null : useAverageOnDup ? agg.sum / agg.count : agg.sum,
    }));
  } else {
    points = rawPairs.map((p) => ({ label: p.label, value: p.value }));
  }

  const totalUnique = points.length;
  const isTimeSeries =
    chartType === "line" ||
    /(day|date|month|year|quarter|week|ngay|thang|nam|quy|tuan)/i.test(String(chartCfg.label_col || "")) ||
    rawPairs.every((p) => isIsoDateString(p.rawLabel));
  const hasPinnedView = points.some((p) => p.label.includes("[Đang xem]"));

  let titleSuffix = "";
  if (chartType === "line") {
    if (points.length > 90) {
      points = points.slice(0, 90);
      titleSuffix = ` • 90 / ${totalUnique} điểm`;
    }
  } else if (chartType === "bar") {
    if (!isTimeSeries && !hasPinnedView) {
      points.sort((a, b) => (b.value ?? -Infinity) - (a.value ?? -Infinity));
    }
    if (points.length > 15) {
      points = points.slice(0, 15);
      titleSuffix = ` • Top 15 / ${totalUnique} mục`;
    }
  } else {
    points = points.filter((p) => p.value !== null && p.value > 0);
    const totalPieValid = points.length;
    points.sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
    if (points.length > 15) {
      const top14 = points.slice(0, 14);
      const restSum = points.slice(14).reduce((acc, p) => acc + (p.value ?? 0), 0);
      points = restSum > 0 ? [...top14, { label: "Khác", value: restSum }] : top14;
      titleSuffix = ` • Top 14 + Khác / ${totalPieValid} mục`;
    }
  }

  if (titleElId && titleSuffix) {
    const titleEl = document.getElementById(titleElId);
    if (titleEl) {
      titleEl.textContent = `${chartCfg.title || "Biểu đồ trực quan"}${titleSuffix}`;
    }
  }

  const fullLabels = points.map((p) => p.label);
  const useHorizontalBar = chartType === "bar" && fullLabels.some((lbl) => lbl.length > 12);
  const maxLabelLen = useHorizontalBar ? 36 : 22;
  const labels = fullLabels.map((lbl) =>
    lbl.length > maxLabelLen ? lbl.slice(0, maxLabelLen - 2) + "…" : lbl
  );
  const values = points.map((p) => p.value);

  if (useHorizontalBar && ctx.parentElement) {
    ctx.parentElement.style.height = `${Math.max(260, points.length * 30 + 50)}px`;
  } else if (ctx.parentElement) {
    ctx.parentElement.style.height = "256px";
  }

  chartInstances[canvasId] = new window.Chart(ctx, {
    type: chartType,
    data: {
      labels,
      datasets: [
        {
          label: friendlyMetric,
          data: values,
          backgroundColor: chartType === "pie" ? palette : chartType === "line" ? "transparent" : barColor,
          borderColor: chartType === "pie" ? "transparent" : chartType === "line" ? lineColor : "transparent",
          borderWidth: chartType === "line" ? 2.5 : 0,
          borderRadius: chartType === "bar" ? 6 : 0,
          borderSkipped: false,
          pointBackgroundColor: lineColor,
          tension: 0.3,
        },
      ],
    },
    options: {
      indexAxis: useHorizontalBar ? "y" : "x",
      responsive: true,
      maintainAspectRatio: false,
      layout: {
        padding: { bottom: useHorizontalBar ? 8 : 14, left: 4, right: 12 },
      },
      plugins: {
        legend: {
          display: chartType === "pie",
          labels: { color: tickColor, font: { size: 11 } },
        },
        tooltip: {
          backgroundColor: isDark ? "#18181B" : "#09090B",
          titleColor: "#FAFAFA",
          bodyColor: "#E4E4E7",
          borderColor: isDark ? "#3F3F46" : "#27272A",
          borderWidth: 1,
          padding: 10,
          callbacks: {
            title: (items) => {
              if (!items || !items.length) return "";
              const idx = items[0].dataIndex;
              return fullLabels[idx] ?? items[0].label ?? "";
            },
            label: (ctxItem) => {
              if (ctxItem.raw === null || ctxItem.raw === undefined) return `${friendlyMetric}: —`;
              const raw = Number(ctxItem.raw);
              const formatted = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(raw);
              const unit = isPctMetric ? "%" : isMoneyMetric ? " ₫" : "";
              return `${friendlyMetric}: ${formatted}${unit}`;
            },
          },
        },
      },
      scales:
        chartType === "pie"
          ? {}
          : useHorizontalBar
            ? {
                x: {
                  border: { display: false },
                  grid: { color: gridColor },
                  ticks: {
                    color: tickColor,
                    font: { size: 11 },
                    callback: (v) =>
                      isPctMetric
                        ? `${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(Number(v))}%`
                        : formatAxisCompact(v),
                  },
                },
                y: {
                  grid: { display: false },
                  ticks: {
                    color: tickColor,
                    font: { size: 11 },
                    autoSkip: false,
                  },
                },
              }
            : {
                x: {
                  grid: { display: false },
                  ticks: {
                    color: tickColor,
                    font: { size: 11 },
                    maxRotation: 40,
                    minRotation: 0,
                    autoSkip: isTimeSeries,
                  },
                },
                y: {
                  border: { display: false },
                  grid: { color: gridColor },
                  ticks: {
                    color: tickColor,
                    font: { size: 11 },
                    callback: (v) =>
                      isPctMetric
                        ? `${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(Number(v))}%`
                        : formatAxisCompact(v),
                  },
                },
              },
    },
  });
}
