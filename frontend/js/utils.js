import { FRIENDLY_COLUMN_MAP } from "./config.js?v=2.7";

export function refreshIcons() {
  if (window.lucide && typeof window.lucide.createIcons === "function") {
    window.lucide.createIcons();
  }
}

const COL_TOKEN_VI_MAP = {
  median: "Trung vị",
  q1: "Q1",
  q3: "Q3",
  iqr: "IQR",
  stddev: "Độ lệch chuẩn",
  std: "Độ lệch chuẩn",
  variance: "Phương sai",
  corr: "Tương quan",
  avg: "TB",
  mean: "TB",
  min: "Nhỏ nhất",
  max: "Lớn nhất",
  sum: "Tổng",
  total: "Tổng",
  count: "Số lượng",
  num: "Số lượng",
  rank: "Hạng",
  volatility: "biến động",
  growth: "tăng trưởng",
  pct: "(%)",
  percent: "(%)",
  rate: "tỷ lệ",
  ratio: "tỷ lệ",
  margin: "biên LN",
  daily: "theo ngày",
  monthly: "theo tháng",
  yearly: "theo năm",
  revenue: "doanh thu",
  rev: "doanh thu",
  profit: "lợi nhuận",
  amount: "tiền",
  spent: "chi tiêu",
  spend: "chi tiêu",
  discount: "chiết khấu",
  qty: "SL",
  quantity: "SL",
  sold: "đã bán",
  stock: "tồn kho",
  price: "giá",
  cost: "giá vốn",
  order: "đơn hàng",
  orders: "đơn hàng",
  product: "sản phẩm",
  products: "sản phẩm",
  customer: "khách hàng",
  customers: "khách hàng",
  category: "danh mục",
  channel: "kênh bán",
  date: "ngày",
  day: "ngày",
  month: "tháng",
  year: "năm",
  quarter: "quý",
  week: "tuần",
  jan: "T1",
  feb: "T2",
  mar: "T3",
  apr: "T4",
  may: "T5",
  jun: "T6",
  jul: "T7",
  aug: "T8",
  sep: "T9",
  oct: "T10",
  nov: "T11",
  dec: "T12",
};

function autoTranslateColName(col) {
  const tokens = String(col).toLowerCase().split("_").filter(Boolean);
  if (!tokens.length) return col;
  const translated = tokens.map((t) => COL_TOKEN_VI_MAP[t] || t);
  // Chỉ dùng bản dịch tự động nếu ít nhất một nửa số từ đã được ánh xạ sang tiếng Việt
  const matchedCount = tokens.filter((t) => t in COL_TOKEN_VI_MAP).length;
  if (matchedCount / tokens.length < 0.5) return col;
  const label = translated.join(" ").replace(/\s+\(%\)/g, " (%)");
  return label.charAt(0).toUpperCase() + label.slice(1);
}

export function getFriendlyColName(col) {
  if (!col) return "";
  const lower = String(col).toLowerCase();
  return FRIENDLY_COLUMN_MAP[lower] || autoTranslateColName(col);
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
  const input = String(sql).trim();
  if (!input) return "";

  // Tách riêng literal '...' (kể cả escaped '') và comment -- / /* */ để KHÔNG BAO GIỜ làm hỏng dữ liệu SQL
  const tokens = [];
  let i = 0;
  let buf = "";
  const flushCode = () => {
    if (buf) {
      tokens.push({ type: "code", val: buf });
      buf = "";
    }
  };
  while (i < input.length) {
    const ch = input[i];
    const next = input[i + 1];
    if (ch === "'") {
      flushCode();
      let lit = ch;
      i += 1;
      while (i < input.length) {
        lit += input[i];
        if (input[i] === "'") {
          if (input[i + 1] === "'") {
            lit += input[i + 1];
            i += 2;
            continue;
          }
          i += 1;
          break;
        }
        i += 1;
      }
      tokens.push({ type: "literal", val: lit });
      continue;
    }
    if (ch === "-" && next === "-") {
      flushCode();
      let cmt = "";
      while (i < input.length && input[i] !== "\n") {
        cmt += input[i];
        i += 1;
      }
      tokens.push({ type: "comment", val: cmt });
      continue;
    }
    if (ch === "/" && next === "*") {
      flushCode();
      let cmt = "/*";
      i += 2;
      while (i < input.length) {
        cmt += input[i];
        if (input[i] === "*" && input[i + 1] === "/") {
          cmt += "/";
          i += 2;
          break;
        }
        i += 1;
      }
      tokens.push({ type: "comment", val: cmt });
      continue;
    }
    buf += ch;
    i += 1;
  }
  flushCode();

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
  let isStart = true;
  return tokens
    .map((tok) => {
      if (tok.type === "literal") {
        isStart = false;
        return tok.val;
      }
      if (tok.type === "comment") return tok.val;
      let part = tok.val.replace(/\s+/g, " ");
      for (const kw of keywords) {
        const re = new RegExp(`\\s+(${kw.replace(/ /g, "\\s+")})\\b`, "gi");
        part = part.replace(re, (_, matched) => `\n${matched.toUpperCase()}`);
      }
      if (isStart) {
        part = part.replace(/^\s*([a-z]+)/i, (m, w) => w.toUpperCase());
        isStart = false;
      }
      return part;
    })
    .join("")
    .trim();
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

const ID_METRIC_RE = /(^id$|_id$|^ma_|_code$|^sku$)/i;
const INDEX_OR_TIME_COL_RE = /^(year|month|quarter|week|nam|thang|quy|tuan|rank|stt)$/i;
const PERCENT_METRIC_RE = /(^|_)(rate|margin|pct|percent|ratio|ty_le|ty_suat|bien)(_|$)/i;
const MONEY_METRIC_RE =
  /(^|_)(revenue|profit|amount|cost|price|spend|spent|value|aov|doanh_thu|loi_nhuan|chi_tieu|don_gia|gia_von|tong_tien)(_|$)/i;
const QUANTITY_METRIC_RE =
  /(^|_)(qty|quantity|count|units|stock|sold|orders|products|customers|items|sl|so_luong|ton_kho|so_don)(_|$)/i;
const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})(?:[T\s]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?$/;

export function isNonFormattedNumberCol(colName = "") {
  const col = String(colName || "").trim();
  return ID_METRIC_RE.test(col) || INDEX_OR_TIME_COL_RE.test(col);
}

export function detectMetricType(colName = "") {
  const col = String(colName || "").trim();
  if (ID_METRIC_RE.test(col)) return "id";
  if (INDEX_OR_TIME_COL_RE.test(col)) return "index";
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

const copyTimers = new WeakMap();
const copyOrigHtml = new WeakMap();

function showCopyFeedback(btnEl, ok) {
  if (!btnEl) return;
  if (!copyOrigHtml.has(btnEl)) {
    copyOrigHtml.set(btnEl, btnEl.innerHTML);
  }
  const prevTimer = copyTimers.get(btnEl);
  if (prevTimer) clearTimeout(prevTimer);
  btnEl.innerHTML = ok
    ? `<i data-lucide="check" class="w-3.5 h-3.5 text-accent"></i><span>Đã chép</span>`
    : `<i data-lucide="alert-circle" class="w-3.5 h-3.5 text-rose-500"></i><span>Không chép được</span>`;
  refreshIcons();
  const tid = setTimeout(() => {
    btnEl.innerHTML = copyOrigHtml.get(btnEl) || "";
    copyOrigHtml.delete(btnEl);
    copyTimers.delete(btnEl);
    refreshIcons();
  }, 1500);
  copyTimers.set(btnEl, tid);
}

function fallbackExecCopy(text) {
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  ta.remove();
  return ok;
}

export function copyText(text, btnEl) {
  const payload = String(text || "");
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    navigator.clipboard
      .writeText(payload)
      .then(() => showCopyFeedback(btnEl, true))
      .catch(() => showCopyFeedback(btnEl, fallbackExecCopy(payload)));
    return;
  }
  showCopyFeedback(btnEl, fallbackExecCopy(payload));
}

export function copySqlById(textareaId, btnEl) {
  const el = document.getElementById(textareaId);
  copyText(el ? el.value : "", btnEl);
}

function sanitizeCsvFormula(raw) {
  const s = String(raw ?? "");
  if (/^[=+\-@\t\r]/.test(s)) return `'${s}`;
  return s;
}

export function downloadCsv(columns, rows) {
  const esc = (v) => {
    const val = typeof v === "number" ? String(v) : sanitizeCsvFormula(v);
    return `"${String(val).replace(/"/g, '""')}"`;
  };
  const lines = [columns.map((c) => esc(getFriendlyColName(c) || c)).join(",")];
  for (const r of rows) {
    lines.push(columns.map((c) => esc(r[c])).join(","));
  }
  const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `bizpulse_export_${Date.now()}.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
