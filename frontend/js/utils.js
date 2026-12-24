import { FRIENDLY_COLUMN_MAP } from "./config.js?v=2.3";

export function refreshIcons() {
  if (window.lucide && typeof window.lucide.createIcons === "function") {
    window.lucide.createIcons();
  }
}

export function getFriendlyColName(col) {
  if (!col) return "";
  const lower = String(col).toLowerCase();
  return FRIENDLY_COLUMN_MAP[lower] || col;
}

export function getCssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function formatSqlPretty(sql) {
  if (!sql) return "";
  let s = String(sql).trim().replace(/\s+/g, " ");
  const keywords = [
    "WITH",
    "SELECT",
    "FROM",
    "LEFT OUTER JOIN",
    "LEFT JOIN",
    "INNER JOIN",
    "RIGHT JOIN",
    "FULL JOIN",
    "JOIN",
    "WHERE",
    "GROUP BY",
    "HAVING",
    "ORDER BY",
    "UNION ALL",
    "UNION",
    "LIMIT",
  ];
  for (const kw of keywords) {
    const re = new RegExp(`\\s+(${kw.replace(/ /g, "\\s+")})\\b`, "gi");
    s = s.replace(re, (_, matched) => `\n${matched.toUpperCase()}`);
  }
  s = s.replace(/^([a-z]+)/i, (m) => m.toUpperCase());
  return s.trim();
}

export function formatNumber(val) {
  if (typeof val !== "number") return escapeHtml(val);
  return new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(val);
}

export function formatBytesVi(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1).replace(".", ",")} KB`;
  return `${(n / (1024 * 1024)).toFixed(1).replace(".", ",")} MB`;
}

export function formatAxisCompact(val) {
  const num = Number(val);
  if (!Number.isFinite(num)) return val;
  const abs = Math.abs(num);
  if (abs >= 1e9) return `${(num / 1e9).toFixed(1).replace(/\.0$/, "").replace(".", ",")} tỷ`;
  if (abs >= 1e6) return `${(num / 1e6).toFixed(1).replace(/\.0$/, "").replace(".", ",")} tr`;
  if (abs >= 1e3) return `${(num / 1e3).toFixed(0)} k`;
  return new Intl.NumberFormat("vi-VN").format(num);
}

const ID_METRIC_RE = /(^id$|_id$|^ma_|_code$|^sku$|^year$|^month$|^rank$|^stt$)/i;
const PERCENT_METRIC_RE = /(^|_)(rate|margin|pct|percent|ratio|ty_le|ty_suat|bien)(_|$)/i;
const MONEY_METRIC_RE =
  /(^|_)(revenue|profit|amount|cost|price|spend|spent|value|aov|doanh_thu|loi_nhuan|chi_tieu|don_gia|gia_von|tong_tien)(_|$)/i;
const QUANTITY_METRIC_RE =
  /(^|_)(qty|quantity|count|units|stock|sold|orders|products|customers|items|sl|so_luong|ton_kho|so_don)(_|$)/i;
const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})(?:[T\s]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?$/;

export function detectMetricType(colName = "") {
  const col = String(colName || "").trim();
  if (ID_METRIC_RE.test(col)) return "id";
  if (PERCENT_METRIC_RE.test(col)) return "percent";
  if (MONEY_METRIC_RE.test(col)) return "money";
  if (QUANTITY_METRIC_RE.test(col)) return "quantity";
  return "number";
}

export function formatDateVi(val) {
  if (val === null || val === undefined) return "";
  const s = String(val).trim();
  const m = s.match(ISO_DATE_RE);
  if (!m) return s;
  return `${m[3]}/${m[2]}/${m[1]}`;
}

export function isIsoDateString(val) {
  return typeof val === "string" && ISO_DATE_RE.test(val.trim());
}

export function formatKpiShort(val, colName = "") {
  if (typeof val !== "number" || !Number.isFinite(val)) return escapeHtml(val);
  const metricType = detectMetricType(colName);
  if (metricType === "percent") {
    const rounded = Number(val.toFixed(2));
    return `${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(rounded)}%`;
  }
  const suffix = metricType === "money" ? " ₫" : "";
  const abs = Math.abs(val);
  if (abs >= 1e9) return `${(val / 1e9).toFixed(2).replace(".", ",")} tỷ${suffix}`;
  if (abs >= 1e6) return `${(val / 1e6).toFixed(1).replace(".", ",")} tr${suffix}`;
  return `${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(val)}${suffix}`;
}

export function copyText(text, btnEl) {
  navigator.clipboard?.writeText(text || "").then(() => {
    if (!btnEl) return;
    const orig = btnEl.innerHTML;
    btnEl.innerHTML = `<i data-lucide="check" class="w-3.5 h-3.5 text-accent"></i><span>Đã chép</span>`;
    refreshIcons();
    setTimeout(() => {
      btnEl.innerHTML = orig;
      refreshIcons();
    }, 1500);
  });
}

export function copySqlById(textareaId, btnEl) {
  const el = document.getElementById(textareaId);
  copyText(el ? el.value : "", btnEl);
}

export function downloadCsv(columns, rows) {
  const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const lines = [columns.map(esc).join(",")];
  for (const r of rows) {
    lines.push(columns.map((c) => esc(r[c])).join(","));
  }
  const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `bizpulse_export_${Date.now()}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}
