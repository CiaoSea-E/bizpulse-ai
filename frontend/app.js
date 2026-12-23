const TOKEN_KEY = "bizpulse_access_token";
const USER_KEY = "bizpulse_user";
const THEME_KEY = "bizpulse_theme";

let currentUser = null;
let sessionId = "sess-" + Math.random().toString(36).slice(2, 10);
let chartInstances = {};
let pipelineIntervalId = null;
let pipelineTimeoutId = null;
let lastUserQuestion = "";
const hitlSnapshotMap = {};

const BASE_PIPELINE_STEPS = [
  { step_id: "classify_intent", title: "1. Phân loại ý định (LangGraph)" },
  { step_id: "hybrid_rag", title: "2. Truy xuất ngữ cảnh (Hybrid RAG)" },
  { step_id: "generate_sql", title: "3. Sinh câu lệnh SQL (LLM)" },
  { step_id: "sql_guard", title: "4. Kiểm duyệt bảo mật (sqlglot AST)" },
  { step_id: "pg_explain", title: "5. Ước lượng truy vấn (EXPLAIN)" },
  { step_id: "hitl_gate", title: "6. Cổng duyệt con người (HITL)" },
  { step_id: "db_execute", title: "7. Thực thi chỉ đọc (PostgreSQL)" },
  { step_id: "pii_and_ai", title: "8. Che PII & Phân tích AI" },
];

const FRIENDLY_COLUMN_MAP = {
  customer_id: "Mã KH",
  full_name: "Khách hàng",
  customer_name: "Khách hàng",
  ten_kh: "Khách hàng",
  email: "Email",
  phone: "SĐT",
  sdt: "SĐT",
  segment: "Phân khúc",
  city: "Thành phố",
  product_id: "Mã SP",
  sku: "Mã SKU",
  product_name: "Sản phẩm",
  category: "Danh mục",
  cost_price: "Giá vốn",
  unit_price: "Đơn giá",
  stock_quantity: "Tồn kho",
  total_stock: "Tổng tồn kho",
  reorder_point: "Ngưỡng đặt lại",
  warehouse_location: "Kho hàng",
  order_id: "Mã ĐH",
  order_code: "Số đơn hàng",
  order_date: "Ngày đặt",
  order_day: "Ngày",
  channel: "Kênh bán",
  status: "Trạng thái",
  discount_amount: "Giảm giá",
  total_amount: "Tổng tiền",
  net_revenue: "Doanh thu thuần",
  doanh_thu: "Doanh thu",
  revenue: "Doanh thu",
  nov_revenue: "Doanh thu T11",
  oct_revenue: "Doanh thu T10",
  q4_revenue: "Doanh thu Q4",
  gross_profit: "Lợi nhuận gộp",
  gross_margin_pct: "Biên LN (%)",
  bien_loi_nhuan_pct: "Biên LN (%)",
  total_spent: "Tổng chi tiêu",
  net_spent: "Tổng chi tiêu",
  lifetime_spend: "Chi tiêu tích lũy",
  order_count: "Số đơn",
  completed_orders: "Đơn hoàn tất",
  total_orders: "Tổng số đơn",
  units_sold: "SL đã bán",
  total_units_sold: "Tổng SL bán",
  avg_order_value: "Giá trị TB đơn",
  mom_growth_pct: "Tăng trưởng MoM (%)",
};

let currentPipelineSteps = BASE_PIPELINE_STEPS.map((s) => ({
  ...s,
  status: "idle",
  duration_ms: 0,
  detail: "",
}));

function refreshIcons() {
  if (window.lucide && typeof window.lucide.createIcons === "function") {
    window.lucide.createIcons();
  }
}

function getFriendlyColName(col) {
  if (!col) return "";
  const lower = String(col).toLowerCase();
  return FRIENDLY_COLUMN_MAP[lower] || col;
}

function formatSqlPretty(sql) {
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

function getCssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function getCurrentTheme() {
  return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
}

function applyTheme(theme) {
  if (theme === "dark") {
    document.documentElement.setAttribute("data-theme", "dark");
  } else {
    document.documentElement.removeAttribute("data-theme");
  }
  localStorage.setItem(THEME_KEY, theme);

  const themeBtn = document.getElementById("btnThemeToggle");
  if (themeBtn) {
    themeBtn.innerHTML = `<i id="themeIcon" data-lucide="${theme === "dark" ? "sun" : "moon"}" class="w-4 h-4"></i>`;
  }
  refreshIcons();
  updateAllChartsTheme();
}

function toggleTheme() {
  applyTheme(getCurrentTheme() === "dark" ? "light" : "dark");
}

function updateAllChartsTheme() {
  const tickColor = getCssVar("--chart-tick") || "#71717A";
  const gridColor = getCssVar("--chart-grid") || "rgba(24, 24, 27, 0.07)";
  const barColor = getCssVar("--chart-bar") || "rgba(13, 148, 136, 0.85)";
  const lineColor = getCssVar("--chart-line") || "#2563EB";
  const isDark = getCurrentTheme() === "dark";

  for (const chart of Object.values(chartInstances)) {
    if (!chart) continue;
    const type = chart.config.type;
    if (type !== "pie" && chart.options.scales) {
      if (chart.options.scales.x) {
        chart.options.scales.x.ticks.color = tickColor;
      }
      if (chart.options.scales.y) {
        chart.options.scales.y.ticks.color = tickColor;
        chart.options.scales.y.grid.color = gridColor;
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

function getToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

function setSessionAuth(token, user) {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
  currentUser = user;
  renderUserSidebar();
}

function clearSessionAuth() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
  currentUser = null;
  renderUserSidebar();
}

function openLoginModal(message = "") {
  const modal = document.getElementById("loginModal");
  const errEl = document.getElementById("loginError");
  if (message) {
    errEl.textContent = message;
    errEl.classList.remove("hidden");
  } else {
    errEl.classList.add("hidden");
    errEl.textContent = "";
  }
  modal.classList.remove("hidden");
  refreshIcons();
}

function closeLoginModal() {
  document.getElementById("loginModal").classList.add("hidden");
}

function renderUserSidebar() {
  const nameEl = document.getElementById("userFullName");
  const emailEl = document.getElementById("userEmail");
  const badgeEl = document.getElementById("roleBadge");
  const secEl = document.getElementById("pipelineSecurityMode");

  if (!currentUser) {
    nameEl.textContent = "Chưa đăng nhập";
    emailEl.textContent = "Vui lòng đăng nhập";
    badgeEl.className = "text-[11px] font-semibold px-2 py-0.5 rounded-full surface-subtle border border-token text-muted";
    badgeEl.textContent = "Khách";
    if (secEl) secEl.textContent = "Read-Only + sqlglot + JWT";
    return;
  }

  nameEl.textContent = currentUser.full_name || currentUser.email;
  emailEl.textContent = currentUser.email;
  if (currentUser.role === "admin") {
    badgeEl.className = "text-[11px] font-semibold px-2 py-0.5 rounded-full badge-ok";
    badgeEl.textContent = "Admin";
    if (secEl) secEl.textContent = "Read-Only + sqlglot + Admin";
  } else {
    badgeEl.className = "text-[11px] font-semibold px-2 py-0.5 rounded-full badge-warn";
    badgeEl.textContent = "Analyst • Che PII";
    if (secEl) secEl.textContent = "Read-Only + sqlglot + Analyst";
  }
}

async function authFetch(url, options = {}) {
  const token = getToken();
  const headers = { ...(options.headers || {}) };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  const res = await fetch(url, { ...options, headers });
  if (res.status === 401) {
    clearSessionAuth();
    openLoginModal("Phiên đăng nhập đã hết hạn hoặc không hợp lệ. Vui lòng đăng nhập lại.");
  }
  return res;
}

async function performLogin(email, password) {
  const errEl = document.getElementById("loginError");
  const btn = document.getElementById("btnLoginSubmit");
  errEl.classList.add("hidden");
  btn.disabled = true;

  try {
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    const data = await res.json();
    if (!res.ok) {
      errEl.textContent = data.detail || "Đăng nhập thất bại.";
      errEl.classList.remove("hidden");
      return;
    }
    setSessionAuth(data.access_token, data.user);
    closeLoginModal();
    await fetchHealth();
  } catch (err) {
    errEl.textContent = "Không thể kết nối máy chủ xác thực.";
    errEl.classList.remove("hidden");
  } finally {
    btn.disabled = false;
  }
}

function handleLoginSubmit(e) {
  e.preventDefault();
  const email = document.getElementById("loginEmail").value.trim();
  const password = document.getElementById("loginPassword").value;
  performLogin(email, password);
}

function quickLogin(email, password) {
  document.getElementById("loginEmail").value = email;
  document.getElementById("loginPassword").value = password;
  performLogin(email, password);
}

function logout() {
  clearSessionAuth();
  resetPipelineToIdle();
  hidePipelinePanel();
  openLoginModal("");
}

async function initAuth() {
  const token = getToken();
  if (!token) {
    openLoginModal("");
    return;
  }
  try {
    const res = await authFetch("/api/auth/me");
    if (!res.ok) {
      return;
    }
    const user = await res.json();
    currentUser = user;
    localStorage.setItem(USER_KEY, JSON.stringify(user));
    renderUserSidebar();
    closeLoginModal();
  } catch (err) {
    openLoginModal("");
  }
}

function openPipelinePanel() {
  const panel = document.getElementById("pipelinePanel");
  if (panel) panel.classList.remove("hidden");
}

function hidePipelinePanel() {
  const panel = document.getElementById("pipelinePanel");
  if (panel) panel.classList.add("hidden");
}

function togglePipelinePanel() {
  const panel = document.getElementById("pipelinePanel");
  if (panel) panel.classList.toggle("hidden");
}

function stopPipelineAnimation() {
  if (pipelineIntervalId !== null) {
    clearInterval(pipelineIntervalId);
    pipelineIntervalId = null;
  }
  if (pipelineTimeoutId !== null) {
    clearTimeout(pipelineTimeoutId);
    pipelineTimeoutId = null;
  }
}

function markRunningStepAsError(errMsg) {
  stopPipelineAnimation();
  let updated = false;
  for (const step of currentPipelineSteps) {
    if (step.status === "running") {
      step.status = "error";
      step.detail = errMsg || "Xử lý thất bại";
      updated = true;
    }
  }
  if (!updated && currentPipelineSteps[0]) {
    currentPipelineSteps[0].status = "error";
    currentPipelineSteps[0].detail = errMsg || "Xử lý thất bại";
  }
  renderPipeline(currentPipelineSteps, 0);
}

function startPhaseAAnimation() {
  openPipelinePanel();
  stopPipelineAnimation();
  currentPipelineSteps = BASE_PIPELINE_STEPS.map((s, idx) => ({
    ...s,
    status: idx === 0 ? "running" : "idle",
    duration_ms: 0,
    detail: idx === 0 ? "Đang chạy..." : "",
  }));
  renderPipeline(currentPipelineSteps, 0);

  let activeIdx = 0;
  pipelineIntervalId = setInterval(() => {
    if (activeIdx < 4) {
      currentPipelineSteps[activeIdx].status = "done";
      currentPipelineSteps[activeIdx].detail = "Hoàn tất";
      activeIdx += 1;
      currentPipelineSteps[activeIdx].status = "running";
      currentPipelineSteps[activeIdx].detail = "Đang chạy...";
      renderPipeline(currentPipelineSteps, 0);
    }
  }, 450);
}

function startPhaseBAnimation() {
  openPipelinePanel();
  stopPipelineAnimation();
  if (currentPipelineSteps[5]) {
    currentPipelineSteps[5].status = "done";
    currentPipelineSteps[5].detail = "Người dùng đã phê duyệt SQL";
  }
  if (currentPipelineSteps[6]) {
    currentPipelineSteps[6].status = "running";
    currentPipelineSteps[6].detail = "Đang chạy truy vấn...";
  }
  if (currentPipelineSteps[7]) {
    currentPipelineSteps[7].status = "idle";
    currentPipelineSteps[7].detail = "";
  }
  renderPipeline(currentPipelineSteps, 0);

  pipelineTimeoutId = setTimeout(() => {
    if (currentPipelineSteps[6] && currentPipelineSteps[6].status === "running") {
      currentPipelineSteps[6].status = "done";
      currentPipelineSteps[7].status = "running";
      currentPipelineSteps[7].detail = "Đang che PII & tổng hợp AI...";
      renderPipeline(currentPipelineSteps, 0);
    }
  }, 350);
}

function resetPipelineToIdle() {
  stopPipelineAnimation();
  currentPipelineSteps = BASE_PIPELINE_STEPS.map((s) => ({
    ...s,
    status: "idle",
    duration_ms: 0,
    detail: "",
  }));
  renderPipeline(currentPipelineSteps, 0);
}

function _stepStatusMeta(status) {
  switch (status) {
    case "running":
      return {
        icon: `<i data-lucide="loader-2" class="w-3.5 h-3.5 text-accent animate-spin"></i>`,
        badge: `<span class="px-1.5 py-0.5 rounded badge-accent text-[10px] font-medium">Đang chạy</span>`,
        textCls: "text-main",
      };
    case "done":
      return {
        icon: `<i data-lucide="check" class="w-3.5 h-3.5 text-accent"></i>`,
        badge: "",
        textCls: "text-main",
      };
    case "waiting":
      return {
        icon: `<span class="w-2 h-2 rounded-full bg-amber-500 dot-pulse inline-block"></span>`,
        badge: `<span class="px-1.5 py-0.5 rounded badge-warn text-[10px] font-medium">Chờ duyệt</span>`,
        textCls: "text-main",
      };
    case "clarify":
      return {
        icon: `<i data-lucide="help-circle" class="w-3.5 h-3.5 text-amber-500"></i>`,
        badge: `<span class="px-1.5 py-0.5 rounded badge-warn text-[10px] font-medium">Hỏi lại</span>`,
        textCls: "text-main",
      };
    case "blocked":
    case "error":
      return {
        icon: `<i data-lucide="shield-alert" class="w-3.5 h-3.5 text-rose-500"></i>`,
        badge: `<span class="px-1.5 py-0.5 rounded badge-danger text-[10px] font-medium">${status === "error" ? "Lỗi" : "Đã chặn"}</span>`,
        textCls: "text-main",
      };
    case "skipped":
      return {
        icon: `<i data-lucide="minus" class="w-3.5 h-3.5 text-muted"></i>`,
        badge: `<span class="px-1.5 py-0.5 rounded surface-subtle border border-token text-muted text-[10px]">Bỏ qua</span>`,
        textCls: "text-muted",
      };
    default:
      return {
        icon: `<span class="w-2 h-2 rounded-full bg-zinc-400/60 inline-block"></span>`,
        badge: "",
        textCls: "text-muted",
      };
  }
}

function renderPipeline(steps, totalMs = 0) {
  stopPipelineAnimationIfNeeded(steps);
  currentPipelineSteps = steps;
  const container = document.getElementById("pipelineSteps");
  const totalEl = document.getElementById("pipelineTotalMs");
  if (!container) return;

  if (totalEl) {
    totalEl.textContent = `${formatNumber(totalMs || 0)} ms`;
  }

  container.innerHTML = steps
    .map((s) => {
      const meta = _stepStatusMeta(s.status);
      const msPill =
        s.status === "done" || (s.duration_ms && s.duration_ms > 0)
          ? `<span class="px-1.5 py-0.5 rounded badge-ok font-mono text-[10px] font-medium tabular-nums">${formatNumber(s.duration_ms || 0)} ms</span>`
          : "";
      const detailHtml = s.detail
        ? `<p class="text-[11px] text-muted mt-0.5 leading-snug" title="${escapeHtml(s.detail)}">${escapeHtml(s.detail)}</p>`
        : "";
      return `
        <div class="relative z-10 flex items-start gap-2.5">
          <div class="w-6 h-6 rounded-full surface-card border border-token flex items-center justify-center shrink-0 mt-0.5">
            ${meta.icon}
          </div>
          <div class="flex-1 min-w-0 py-0.5">
            <div class="flex items-start justify-between gap-1.5">
              <span class="text-xs font-medium ${meta.textCls} leading-snug">${escapeHtml(s.title)}</span>
              <div class="flex items-center gap-1 shrink-0">${msPill}${meta.badge}</div>
            </div>
            ${detailHtml}
          </div>
        </div>
      `;
    })
    .join("");
  refreshIcons();
}

function stopPipelineAnimationIfNeeded(steps) {
  if (!Array.isArray(steps)) return;
  const anyRunning = steps.some((s) => s.status === "running");
  if (!anyRunning) {
    stopPipelineAnimation();
  }
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatNumber(val) {
  if (typeof val !== "number") return escapeHtml(val);
  return new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(val);
}

function formatBytesVi(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1).replace(".", ",")} KB`;
  return `${(n / (1024 * 1024)).toFixed(1).replace(".", ",")} MB`;
}

function formatAxisCompact(val) {
  const num = Number(val);
  if (!Number.isFinite(num)) return val;
  const abs = Math.abs(num);
  if (abs >= 1e9) return `${(num / 1e9).toFixed(1).replace(/\.0$/, "").replace(".", ",")} tỷ`;
  if (abs >= 1e6) return `${(num / 1e6).toFixed(1).replace(/\.0$/, "").replace(".", ",")} tr`;
  if (abs >= 1e3) return `${(num / 1e3).toFixed(0)} k`;
  return new Intl.NumberFormat("vi-VN").format(num);
}

function formatKpiShort(val, colName = "") {
  if (typeof val !== "number" || !Number.isFinite(val)) return escapeHtml(val);
  const lowerCol = String(colName).toLowerCase();
  const isPct = /(rate|margin|pct|percent|ty_le|ty_suat|bien)/.test(lowerCol);
  if (isPct) {
    return `${val.toFixed(1).replace(".", ",")}%`;
  }
  const isMoney = /(revenue|profit|amount|total|cost|price|spend|doanh_thu|loi_nhuan|chi_tieu|gia)/.test(lowerCol);
  const suffix = isMoney ? " ₫" : "";
  const abs = Math.abs(val);
  if (abs >= 1e9) {
    return `${(val / 1e9).toFixed(2).replace(".", ",")} tỷ${suffix}`;
  }
  if (abs >= 1e6) {
    return `${(val / 1e6).toFixed(1).replace(".", ",")} tr${suffix}`;
  }
  return `${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(val)}${suffix}`;
}

async function fetchHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    document.getElementById("healthRows").textContent = `${formatNumber(data.retail_rows)} dòng`;
    document.getElementById("healthRag").textContent = `${data.rag_docs} tài liệu`;
    document.getElementById("healthModel").textContent = data.groq_model || "--";
    document.getElementById("healthDot").innerHTML =
      `<span class="w-1.5 h-1.5 rounded-full bg-current dot-pulse"></span> Sẵn sàng`;
  } catch (err) {
    document.getElementById("healthDot").innerHTML =
      `<span class="w-1.5 h-1.5 rounded-full bg-rose-500"></span> Mất kết nối`;
  }
}

function hideEmptyState() {
  const el = document.getElementById("emptyState");
  if (el) el.classList.add("hidden");
}

function showEmptyState() {
  const el = document.getElementById("emptyState");
  if (el) el.classList.remove("hidden");
}

function appendUserMessage(text) {
  hideEmptyState();
  const container = document.getElementById("chatContainer");
  const div = document.createElement("div");
  div.className = "max-w-3xl mx-auto flex justify-end";
  div.innerHTML = `
    <div class="btn-primary px-4 py-2.5 rounded-2xl rounded-tr-sm text-sm max-w-2xl">
      ${escapeHtml(text)}
    </div>
  `;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function appendLoading() {
  const container = document.getElementById("chatContainer");
  const id = "loading-" + Date.now();
  const div = document.createElement("div");
  div.id = id;
  div.className = "max-w-3xl mx-auto flex items-center gap-2.5 text-xs text-muted surface-card border border-token rounded-xl px-4 py-3";
  div.innerHTML = `
    <i data-lucide="loader-2" class="w-4 h-4 text-accent animate-spin shrink-0"></i>
    <span>AI Agent đang phân tích ý định, truy xuất Hybrid RAG &amp; kiểm tra an toàn SQL...</span>
  `;
  container.appendChild(div);
  refreshIcons();
  container.scrollTop = container.scrollHeight;
  return id;
}

function appendSystemMessage(text, tone = "info") {
  const container = document.getElementById("chatContainer");
  const styles = {
    info: "surface-card border border-token text-main",
    clarify: "badge-warn border",
    blocked: "badge-danger border",
  };
  const iconName = tone === "clarify" ? "help-circle" : tone === "blocked" ? "shield-alert" : "info";
  const cls = styles[tone] || styles.info;
  const div = document.createElement("div");
  div.className = `max-w-3xl mx-auto rounded-xl p-4 text-sm flex items-start gap-2.5 ${cls}`;
  div.innerHTML = `
    <i data-lucide="${iconName}" class="w-4 h-4 shrink-0 mt-0.5"></i>
    <p class="font-medium leading-relaxed">${escapeHtml(text)}</p>
  `;
  container.appendChild(div);
  refreshIcons();
  container.scrollTop = container.scrollHeight;
}

function copySqlById(textareaId, btnEl) {
  const el = document.getElementById(textareaId);
  const text = el ? el.value : "";
  copyText(text, btnEl);
}

function copyText(text, btnEl) {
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

function appendHitlCard(data) {
  const container = document.getElementById("chatContainer");
  const cardId = "hitl-" + data.approval_id;
  const estBytesStr = formatBytesVi(data.estimated_bytes || 0);
  const prettySql = formatSqlPretty(data.sql);
  hitlSnapshotMap[data.approval_id] = {
    estimated_rows: data.estimated_rows || 0,
    estimated_bytes: data.estimated_bytes || 0,
  };

  const sources = data.retrieved_sources || [];
  const sourcesHtml = sources
    .map((s) => `<li class="text-[11px] text-muted flex items-center gap-1.5"><i data-lucide="file-text" class="w-3 h-3 shrink-0"></i><span>${escapeHtml(s)}</span></li>`)
    .join("");

  const ragDetailsHtml = sources.length
    ? `<details class="text-xs text-muted">
         <summary class="cursor-pointer inline-flex items-center gap-1.5 hover:text-main font-medium select-none">
           <i data-lucide="layers" class="w-3.5 h-3.5 text-accent"></i>
           <span>Đã tham chiếu ${sources.length} nguồn ngữ cảnh</span>
         </summary>
         <ul class="mt-2 pl-4 space-y-1 border-l border-token">${sourcesHtml}</ul>
       </details>`
    : "";

  const costBannerHtml =
    data.cost_status === "warning" || data.cost_warning_vi
      ? `<div class="px-3.5 py-2.5 rounded-xl badge-warn text-xs font-medium flex items-start gap-2">
           <i data-lucide="alert-triangle" class="w-4 h-4 shrink-0 mt-0.5"></i>
           <span>${escapeHtml(data.cost_warning_vi || "Cảnh báo: truy vấn dự kiến quét lượng dữ liệu lớn.")}</span>
         </div>`
      : "";

  const div = document.createElement("div");
  div.id = cardId;
  div.className = "max-w-3xl mx-auto surface-card border border-token rounded-2xl p-5 space-y-3.5";
  div.innerHTML = `
    <div id="hitl-collapsed-${data.approval_id}" class="hidden flex items-center justify-between gap-3 text-xs">
      <div class="flex items-center gap-2 font-medium text-main">
        <i data-lucide="check-circle-2" class="w-4 h-4 text-accent"></i>
        <span>Đã duyệt SQL</span>
        <span class="text-muted font-normal tabular-nums">• ~${formatNumber(data.estimated_rows)} dòng • ~${estBytesStr}</span>
      </div>
      <button type="button" onclick="toggleHitlDetails('${data.approval_id}')"
        class="cursor-pointer px-2.5 py-1 rounded-lg btn-ghost text-xs font-medium">
        Xem chi tiết
      </button>
    </div>

    <div id="hitl-body-${data.approval_id}" class="space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <span class="px-2.5 py-0.5 rounded-full badge-accent text-[11px] font-semibold inline-flex items-center gap-1.5">
            <i data-lucide="shield-check" class="w-3.5 h-3.5"></i>
            <span>HITL • Chờ phê duyệt</span>
          </span>
          <span class="text-xs text-muted tabular-nums">
            Ước tính: <strong class="text-main">~${formatNumber(data.estimated_rows)} dòng • ~${estBytesStr}</strong>
          </span>
        </div>
        <span class="text-[11px] font-mono text-muted">${escapeHtml(data.provider_used || "")}</span>
      </div>

      ${costBannerHtml}

      <p class="text-sm text-main leading-relaxed">
        <span class="font-semibold">Giải thích:</span> ${escapeHtml(data.explanation_vi)}
      </p>

      <div class="rounded-xl border border-token overflow-hidden">
        <div class="px-3 py-2 surface-subtle border-b border-token flex items-center justify-between">
          <span class="text-[11px] font-medium text-muted">Câu lệnh SQL đề xuất (có thể chỉnh sửa)</span>
          <button type="button" onclick="copySqlById('sql-${data.approval_id}', this)"
            class="cursor-pointer px-2 py-1 rounded-md btn-ghost text-[11px] font-medium inline-flex items-center gap-1">
            <i data-lucide="copy" class="w-3 h-3"></i>
            <span>Copy</span>
          </button>
        </div>
        <textarea id="sql-${data.approval_id}" rows="${Math.min(Math.max(prettySql.split("\n").length, 4), 10)}"
          class="w-full p-3.5 surface-code sql-editor focus:outline-none block resize-y">${escapeHtml(prettySql)}</textarea>
      </div>

      ${ragDetailsHtml}

      <div id="hitl-actions-${data.approval_id}" class="flex items-center gap-2.5 pt-1">
        <button onclick="approveQuery('${data.approval_id}', true)"
          class="cursor-pointer px-4 py-2 rounded-xl btn-primary text-xs font-semibold inline-flex items-center gap-1.5">
          <i data-lucide="play" class="w-3.5 h-3.5"></i>
          <span>Duyệt &amp; Chạy SQL</span>
        </button>
        <button onclick="approveQuery('${data.approval_id}', false)"
          class="cursor-pointer px-4 py-2 rounded-xl btn-ghost text-xs font-medium inline-flex items-center gap-1.5">
          <i data-lucide="x" class="w-3.5 h-3.5"></i>
          <span>Hủy</span>
        </button>
      </div>
    </div>
  `;
  container.appendChild(div);
  refreshIcons();
  container.scrollTop = container.scrollHeight;
}

function toggleHitlDetails(approvalId) {
  const bodyEl = document.getElementById(`hitl-body-${approvalId}`);
  const collapsedEl = document.getElementById(`hitl-collapsed-${approvalId}`);
  if (!bodyEl || !collapsedEl) return;
  const isHidden = bodyEl.classList.contains("hidden");
  if (isHidden) {
    bodyEl.classList.remove("hidden");
    const btn = collapsedEl.querySelector("button");
    if (btn) btn.textContent = "Thu gọn";
  } else {
    bodyEl.classList.add("hidden");
    const btn = collapsedEl.querySelector("button");
    if (btn) btn.textContent = "Xem chi tiết";
  }
}

function collapseHitlCard(approvalId) {
  const card = document.getElementById(`hitl-${approvalId}`);
  const bodyEl = document.getElementById(`hitl-body-${approvalId}`);
  const collapsedEl = document.getElementById(`hitl-collapsed-${approvalId}`);
  const actionsEl = document.getElementById(`hitl-actions-${approvalId}`);
  if (!card || !bodyEl || !collapsedEl) return;
  card.className = "max-w-3xl mx-auto surface-card border border-token rounded-xl px-4 py-2.5 space-y-3";
  if (actionsEl) actionsEl.classList.add("hidden");
  bodyEl.classList.add("hidden");
  collapsedEl.classList.remove("hidden");
}

async function approveQuery(approvalId, approved) {
  const sqlEl = document.getElementById(`sql-${approvalId}`);
  const sql = sqlEl ? sqlEl.value : "";
  const card = document.getElementById(`hitl-${approvalId}`);
  if (card) {
    card.querySelectorAll("button").forEach((b) => (b.disabled = true));
  }

  const loadingId = appendLoading();
  if (approved) {
    startPhaseBAnimation();
  }
  try {
    const res = await authFetch("/api/approve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approval_id: approvalId, sql, approved }),
    });
    const data = await res.json().catch(() => ({}));
    document.getElementById(loadingId)?.remove();

    if (!res.ok) {
      const errMsg = data.detail || "Bị chặn bởi SQL Guardrail";
      markRunningStepAsError(errMsg);
      if (card) {
        card.querySelectorAll("button").forEach((b) => (b.disabled = false));
      }
      appendSystemMessage(`Bị chặn / Lỗi: ${errMsg}`, "blocked");
      return;
    }

    if (Array.isArray(data.trace)) {
      renderPipeline(data.trace, data.total_ms || 0);
    }
    if (data.status === "cancelled") {
      appendSystemMessage(data.message, "info");
      return;
    }

    collapseHitlCard(approvalId);
    if (card) {
      card.querySelectorAll("button").forEach((b) => (b.disabled = false));
    }
    appendResultCard(data);
  } catch (err) {
    document.getElementById(loadingId)?.remove();
    markRunningStepAsError("Lỗi kết nối server khi thực thi SQL.");
    if (card) {
      card.querySelectorAll("button").forEach((b) => (b.disabled = false));
    }
    appendSystemMessage("Lỗi kết nối server khi thực thi SQL.", "blocked");
  }
}

function buildKpiCardsHtml(columns, rows) {
  if (!Array.isArray(rows) || rows.length !== 1) return "";
  const row = rows[0];
  const numericCols = columns.filter(
    (c) => typeof row[c] === "number" && Number.isFinite(row[c]) && !/_id$|^id$/i.test(c)
  );
  if (numericCols.length === 0) return "";

  const colsClass =
    numericCols.length === 1
      ? "grid-cols-1 sm:grid-cols-2"
      : numericCols.length === 2
      ? "grid-cols-1 sm:grid-cols-2"
      : "grid-cols-1 sm:grid-cols-2 lg:grid-cols-3";

  const cards = numericCols
    .slice(0, 6)
    .map((c) => {
      const rawVal = row[c];
      const exactStr = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 4 }).format(rawVal);
      const shortStr = formatKpiShort(rawVal, c);
      return `
        <div title="Giá trị chính xác: ${escapeHtml(exactStr)}"
          class="p-4 rounded-xl surface-subtle border border-token">
          <p class="text-[11px] font-semibold uppercase tracking-wider text-muted truncate">${escapeHtml(getFriendlyColName(c))}</p>
          <p class="text-2xl font-semibold tracking-tight text-main tabular-nums mt-1">${shortStr}</p>
          <p class="text-[11px] text-muted font-mono tabular-nums mt-0.5">${escapeHtml(exactStr)}</p>
        </div>
      `;
    })
    .join("");

  return `<div class="grid ${colsClass} gap-3">${cards}</div>`;
}

function appendResultCard(data) {
  const container = document.getElementById("chatContainer");
  const uid = "res-" + Date.now() + "-" + Math.random().toString(36).slice(2, 6);
  const questionText = data.question || lastUserQuestion || "Truy vấn dữ liệu";

  const piiBadge = data.pii_masked
    ? `<span class="px-2.5 py-0.5 rounded-full badge-warn text-[11px] font-semibold inline-flex items-center gap-1">
         <i data-lucide="lock" class="w-3 h-3"></i><span>Đã che PII (Analyst)</span>
       </span>`
    : `<span class="px-2.5 py-0.5 rounded-full badge-ok text-[11px] font-semibold inline-flex items-center gap-1">
         <i data-lucide="unlock" class="w-3 h-3"></i><span>Dữ liệu đầy đủ</span>
       </span>`;

  const cols = data.columns || [];
  const rows = data.rows || [];
  const kpiCardsHtml = buildKpiCardsHtml(cols, rows);
  const prettySql = formatSqlPretty(data.sql);

  const numericColSet = new Set(
    cols.filter((c) => rows.some((r) => typeof r[c] === "number" && Number.isFinite(r[c])))
  );

  const insightsHtml = (data.insights || [])
    .map(
      (item) =>
        `<li class="flex items-start gap-2"><span class="w-1.5 h-1.5 rounded-full bg-current text-accent mt-2 shrink-0"></span><span>${escapeHtml(item)}</span></li>`
    )
    .join("");

  const hasChart = data.chart && data.chart.type && data.chart.type !== "none" && rows.length >= 2;

  const theadHtml = cols
    .map((c) => {
      const align = numericColSet.has(c) ? "text-right" : "text-left";
      return `<th class="px-3.5 py-2.5 ${align} text-[11px] font-semibold uppercase tracking-wider text-muted surface-subtle border-b border-token whitespace-nowrap">${escapeHtml(getFriendlyColName(c))}</th>`;
    })
    .join("");

  const tbodyHtml = rows
    .map(
      (r) =>
        `<tr class="table-row-hover border-b border-token">${cols
          .map((c) => {
            const isNum = typeof r[c] === "number";
            const align = isNum || numericColSet.has(c) ? "text-right tabular-nums font-medium" : "text-left";
            return `<td class="px-3.5 py-2.5 text-xs text-main ${align} whitespace-nowrap">${formatNumber(r[c])}</td>`;
          })
          .join("")}</tr>`
    )
    .join("");

  const followUps = Array.isArray(data.follow_ups) ? data.follow_ups.slice(0, 3) : [];
  const followUpsHtml = followUps.length
    ? `<div class="pt-1 space-y-2">
         <p class="text-[11px] font-semibold uppercase tracking-wider text-muted">Gợi ý hỏi tiếp</p>
         <div class="flex flex-wrap gap-2" id="followups-${uid}"></div>
       </div>`
    : "";

  const isAdmin = currentUser && currentUser.role === "admin";
  const promoteBtnHtml = isAdmin
    ? `<button id="fb-promote-${uid}" type="button"
         class="cursor-pointer px-2.5 py-1 rounded-lg badge-accent text-xs font-medium inline-flex items-center gap-1.5">
         <i data-lucide="bookmark-plus" class="w-3.5 h-3.5"></i><span>Lưu làm mẫu RAG</span>
       </button>`
    : "";

  const div = document.createElement("div");
  div.className = "max-w-3xl mx-auto surface-card border border-token rounded-2xl p-5 space-y-4";
  div.innerHTML = `
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex flex-wrap items-center gap-2">
        <span class="text-sm font-semibold text-main tabular-nums">Kết quả phân tích (${formatNumber(data.row_count)} dòng)</span>
        ${piiBadge}
      </div>
      <button id="csv-${uid}" class="cursor-pointer px-3 py-1.5 rounded-lg btn-ghost text-xs font-medium inline-flex items-center gap-1.5">
        <i data-lucide="download" class="w-3.5 h-3.5"></i><span>Tải CSV</span>
      </button>
    </div>

    ${kpiCardsHtml}

    <div class="surface-subtle border border-token rounded-xl p-4">
      <p class="text-[11px] font-semibold uppercase tracking-wider text-accent mb-2 flex items-center gap-1.5">
        <i data-lucide="sparkles" class="w-3.5 h-3.5"></i><span>Nhận xét AI</span>
      </p>
      <ul class="space-y-1.5 text-sm text-main leading-relaxed">${insightsHtml}</ul>
    </div>

    ${
      hasChart
        ? `<div class="border border-token rounded-xl p-4 surface-card">
             <p class="text-xs font-semibold text-main mb-3">${escapeHtml(data.chart.title || "Biểu đồ trực quan")}</p>
             <div class="h-64"><canvas id="chart-${uid}"></canvas></div>
           </div>`
        : ""
    }

    <div class="border border-token rounded-xl overflow-hidden">
      <div class="max-h-72 overflow-auto custom-scroll">
        <table class="w-full border-collapse">
          <thead><tr>${theadHtml}</tr></thead>
          <tbody>${tbodyHtml || `<tr><td colspan="${Math.max(cols.length, 1)}" class="p-4 text-xs text-muted text-center">Không có dòng dữ liệu nào.</td></tr>`}</tbody>
        </table>
      </div>
    </div>

    <div class="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-token">
      <div class="flex flex-wrap items-center gap-2">
        <button id="fb-up-${uid}" type="button"
          class="cursor-pointer px-2.5 py-1 rounded-lg btn-ghost text-xs font-medium inline-flex items-center gap-1.5">
          <i data-lucide="thumbs-up" class="w-3.5 h-3.5"></i><span>Hữu ích</span>
        </button>
        <button id="fb-down-${uid}" type="button"
          class="cursor-pointer px-2.5 py-1 rounded-lg btn-ghost text-xs font-medium inline-flex items-center gap-1.5">
          <i data-lucide="thumbs-down" class="w-3.5 h-3.5"></i><span>Chưa chuẩn</span>
        </button>
        ${promoteBtnHtml}
        <span id="fb-status-${uid}" class="text-xs text-muted"></span>
      </div>
    </div>

    ${followUpsHtml}

    <details class="text-xs text-muted">
      <summary class="cursor-pointer font-medium hover:text-main inline-flex items-center gap-1.5 select-none">
        <i data-lucide="code-2" class="w-3.5 h-3.5"></i><span>Xem câu lệnh SQL đã thực thi</span>
      </summary>
      <div class="mt-2 rounded-xl border border-token overflow-hidden">
        <div class="px-3 py-1.5 surface-subtle border-b border-token flex justify-end">
          <button type="button" id="copy-res-sql-${uid}"
            class="cursor-pointer px-2 py-0.5 rounded btn-ghost text-[11px] font-medium inline-flex items-center gap-1">
            <i data-lucide="copy" class="w-3 h-3"></i><span>Copy SQL</span>
          </button>
        </div>
        <pre class="p-3.5 surface-code sql-editor overflow-x-auto">${escapeHtml(prettySql)}</pre>
      </div>
    </details>
  `;

  container.appendChild(div);
  refreshIcons();

  document.getElementById(`csv-${uid}`).addEventListener("click", () => downloadCsv(cols, rows));
  document.getElementById(`copy-res-sql-${uid}`)?.addEventListener("click", (e) => {
    copyText(prettySql, e.currentTarget);
  });

  const followContainer = document.getElementById(`followups-${uid}`);
  if (followContainer) {
    followUps.forEach((fq) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cursor-pointer px-3 py-1.5 rounded-full btn-ghost text-xs font-medium text-left";
      btn.textContent = fq;
      btn.addEventListener("click", () => sendMessage(fq));
      followContainer.appendChild(btn);
    });
  }

  const sendFeedback = async (rating, promoteToRag) => {
    const statusEl = document.getElementById(`fb-status-${uid}`);
    const upBtn = document.getElementById(`fb-up-${uid}`);
    const downBtn = document.getElementById(`fb-down-${uid}`);
    const promBtn = document.getElementById(`fb-promote-${uid}`);
    if (upBtn) upBtn.disabled = true;
    if (downBtn) downBtn.disabled = true;
    if (promBtn) promBtn.disabled = true;
    if (statusEl) statusEl.textContent = "Đang gửi phản hồi...";

    try {
      const res = await authFetch("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          log_id: data.log_id || null,
          question: questionText,
          sql: data.sql || "",
          rating,
          promote_to_rag: promoteToRag,
        }),
      });
      const fbData = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (statusEl) statusEl.textContent = fbData.detail || "Lỗi gửi phản hồi.";
        if (upBtn) upBtn.disabled = false;
        if (downBtn) downBtn.disabled = false;
        if (promBtn) promBtn.disabled = false;
        return;
      }
      if (fbData.promoted_to_rag) {
        if (statusEl) statusEl.textContent = "Đã lưu vào Hybrid RAG.";
        if (typeof fbData.rag_docs === "number") {
          document.getElementById("healthRag").textContent = `${fbData.rag_docs} tài liệu`;
        }
      } else {
        if (statusEl) statusEl.textContent = rating === 1 ? "Đã ghi nhận đánh giá hữu ích." : "Đã ghi nhận góp ý.";
      }
    } catch (err) {
      if (statusEl) statusEl.textContent = "Lỗi kết nối khi gửi phản hồi.";
    }
  };

  document.getElementById(`fb-up-${uid}`)?.addEventListener("click", () => sendFeedback(1, false));
  document.getElementById(`fb-down-${uid}`)?.addEventListener("click", () => sendFeedback(-1, false));
  document.getElementById(`fb-promote-${uid}`)?.addEventListener("click", () => sendFeedback(1, true));

  if (hasChart) {
    renderChart(`chart-${uid}`, data.chart, rows);
  }
  container.scrollTop = container.scrollHeight;
}

function renderChart(canvasId, chartCfg, rows) {
  const ctx = document.getElementById(canvasId);
  if (!ctx) return;

  const labels = rows.slice(0, 20).map((r) => String(r[chartCfg.label_col] ?? ""));
  const values = rows.slice(0, 20).map((r) => Number(r[chartCfg.value_col] ?? 0));
  const palette = ["#0D9488", "#2563EB", "#6366F1", "#D97706", "#EC4899", "#10B981", "#8B5CF6"];

  const tickColor = getCssVar("--chart-tick") || "#71717A";
  const gridColor = getCssVar("--chart-grid") || "rgba(24, 24, 27, 0.07)";
  const barColor = getCssVar("--chart-bar") || "rgba(13, 148, 136, 0.85)";
  const lineColor = getCssVar("--chart-line") || "#2563EB";
  const isDark = getCurrentTheme() === "dark";
  const chartType = chartCfg.type === "pie" ? "pie" : chartCfg.type === "line" ? "line" : "bar";
  const friendlyMetric = getFriendlyColName(chartCfg.value_col);

  const isMoneyMetric = /(revenue|profit|amount|total|cost|price|spend|doanh_thu|loi_nhuan|chi_tieu|gia)/i.test(
    String(chartCfg.value_col)
  );
  const isPctMetric = /(rate|margin|pct|percent|ty_le|ty_suat|bien)/i.test(String(chartCfg.value_col));

  chartInstances[canvasId] = new Chart(ctx, {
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
      responsive: true,
      maintainAspectRatio: false,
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
            label: (ctxItem) => {
              const raw = Number(ctxItem.raw ?? 0);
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
          : {
              x: {
                grid: { display: false },
                ticks: { color: tickColor, font: { size: 11 } },
              },
              y: {
                border: { display: false },
                grid: { color: gridColor },
                ticks: {
                  color: tickColor,
                  font: { size: 11 },
                  callback: (v) => (isPctMetric ? `${v}%` : formatAxisCompact(v)),
                },
              },
            },
    },
  });
}

function downloadCsv(columns, rows) {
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

async function sendMessage(text) {
  const q = text.trim();
  if (!q) return;
  if (!getToken()) {
    openLoginModal("Vui lòng đăng nhập trước khi đặt câu hỏi.");
    return;
  }

  lastUserQuestion = q;
  appendUserMessage(q);
  const loadingId = appendLoading();
  document.getElementById("btnSend").disabled = true;
  startPhaseAAnimation();

  try {
    const res = await authFetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, message: q }),
    });
    const data = await res.json().catch(() => ({}));
    document.getElementById(loadingId)?.remove();

    if (!res.ok) {
      const errMsg = data.detail || "Không thể xử lý câu hỏi.";
      markRunningStepAsError(errMsg);
      appendSystemMessage(`Lỗi: ${errMsg}`, "blocked");
      return;
    }

    if (Array.isArray(data.trace)) {
      renderPipeline(data.trace, data.total_ms || 0);
    }

    if (data.status === "awaiting_approval") {
      appendHitlCard(data);
    } else if (data.status === "clarify") {
      appendSystemMessage(data.message, "clarify");
    } else if (data.status === "blocked" || data.status === "out_of_scope") {
      appendSystemMessage(data.message, "blocked");
    } else {
      appendSystemMessage(data.message || "Không thể xử lý yêu cầu.", "blocked");
    }
  } catch (err) {
    document.getElementById(loadingId)?.remove();
    markRunningStepAsError("Không thể kết nối đến backend FastAPI.");
    appendSystemMessage("Không thể kết nối đến backend FastAPI.", "blocked");
  } finally {
    document.getElementById("btnSend").disabled = false;
  }
}

function handleSubmit(e) {
  e.preventDefault();
  const input = document.getElementById("chatInput");
  const val = input.value;
  input.value = "";
  sendMessage(val);
}

function sendDemo(q) {
  sendMessage(q);
}

async function resetChat() {
  await authFetch(`/api/session/${sessionId}`, { method: "DELETE" }).catch(() => {});
  Object.values(chartInstances).forEach((chart) => {
    if (chart && typeof chart.destroy === "function") chart.destroy();
  });
  chartInstances = {};
  sessionId = "sess-" + Math.random().toString(36).slice(2, 10);
  const container = document.getElementById("chatContainer");
  const emptyState = document.getElementById("emptyState");
  Array.from(container.children).forEach((child) => {
    if (child !== emptyState) child.remove();
  });
  showEmptyState();
  resetPipelineToIdle();
  hidePipelinePanel();
  refreshIcons();
}

async function openGlossaryModal() {
  document.getElementById("glossaryModal").classList.remove("hidden");
  const adminForm = document.getElementById("glossaryAdminForm");
  if (currentUser && currentUser.role === "admin") {
    adminForm.classList.remove("hidden");
  } else {
    adminForm.classList.add("hidden");
  }
  await loadGlossary();
  refreshIcons();
}

function closeGlossaryModal() {
  document.getElementById("glossaryModal").classList.add("hidden");
}

async function loadGlossary() {
  const listEl = document.getElementById("glossaryList");
  listEl.innerHTML = `<p class="text-xs text-muted">Đang tải từ điển...</p>`;
  try {
    const res = await fetch("/api/glossary");
    const data = await res.json();
    listEl.innerHTML = (data.items || [])
      .map(
        (g) => `
        <div class="p-3.5 rounded-xl border border-token surface-card space-y-1.5">
          <div class="font-semibold text-sm text-main">${escapeHtml(g.term)}</div>
          <p class="text-xs text-muted">${escapeHtml(g.definition)}</p>
          <pre class="text-[11px] sql-editor surface-code p-2.5 rounded-lg whitespace-pre-wrap break-words">${escapeHtml(g.sql_formula)}</pre>
        </div>`
      )
      .join("");
  } catch (err) {
    listEl.innerHTML = `<p class="text-xs text-rose-500">Không thể tải từ điển.</p>`;
  }
}

async function saveGlossaryItem() {
  const term = document.getElementById("glTerm").value.trim();
  const definition = document.getElementById("glDef").value.trim();
  const sql_formula = document.getElementById("glFormula").value.trim();
  if (!term || !definition || !sql_formula) {
    alert("Vui lòng nhập đầy đủ thông tin!");
    return;
  }
  const res = await authFetch("/api/glossary", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ term, definition, sql_formula }),
  });
  if (res.ok) {
    document.getElementById("glTerm").value = "";
    document.getElementById("glDef").value = "";
    document.getElementById("glFormula").value = "";
    await loadGlossary();
    await fetchHealth();
  } else {
    const err = await res.json().catch(() => ({}));
    alert(err.detail || "Không thể lưu chỉ số.");
  }
}

async function openLogsModal() {
  if (!getToken()) {
    openLoginModal("Vui lòng đăng nhập để xem lịch sử truy vấn.");
    return;
  }
  document.getElementById("logsModal").classList.remove("hidden");
  const subEl = document.getElementById("logsModalSubtitle");
  if (subEl && currentUser) {
    subEl.textContent =
      currentUser.role === "admin"
        ? "Chế độ Admin: Hiển thị toàn bộ lịch sử truy vấn của tất cả người dùng"
        : `Chế độ Analyst: Hiển thị lịch sử truy vấn của ${currentUser.email}`;
  }
  await loadLogs();
  refreshIcons();
}

function closeLogsModal() {
  document.getElementById("logsModal").classList.add("hidden");
}

function _logStatusBadge(status) {
  const map = {
    completed: "badge-ok",
    blocked: "badge-danger",
    error: "badge-danger",
    clarify: "badge-warn",
    cancelled: "surface-subtle border border-token text-muted",
    out_of_scope: "surface-subtle border border-token text-muted",
  };
  const cls = map[status] || "surface-subtle border border-token text-muted";
  return `<span class="px-2 py-0.5 rounded-full text-[11px] font-medium ${cls}">${escapeHtml(status || "--")}</span>`;
}

async function loadLogs() {
  const bodyEl = document.getElementById("logsBody");
  const statusFilter = document.getElementById("logsStatusFilter")?.value || "";
  bodyEl.innerHTML = `<p class="text-xs text-muted">Đang tải lịch sử...</p>`;

  try {
    const qs = new URLSearchParams({ limit: "50" });
    if (statusFilter) qs.set("status", statusFilter);
    const res = await authFetch(`/api/logs?${qs.toString()}`);
    if (!res.ok) {
      bodyEl.innerHTML = `<p class="text-xs text-rose-500">Không thể tải lịch sử truy vấn.</p>`;
      return;
    }
    const data = await res.json();
    const items = data.items || [];
    if (!items.length) {
      bodyEl.innerHTML = `<p class="text-xs text-muted">Chưa có bản ghi lịch sử nào.</p>`;
      return;
    }

    const rowsHtml = items
      .map((item) => {
        const dt = item.created_at ? new Date(item.created_at).toLocaleString("vi-VN") : "--";
        const sqlHtml = item.generated_sql
          ? `<details class="mt-1">
               <summary class="cursor-pointer text-[11px] text-accent font-medium">Xem SQL</summary>
               <pre class="mt-1 p-2 rounded-lg surface-code text-[11px] sql-editor overflow-x-auto max-w-md">${escapeHtml(formatSqlPretty(item.generated_sql))}</pre>
             </details>`
          : "";
        return `
          <tr class="border-b border-token table-row-hover align-top">
            <td class="px-3 py-2.5 text-[11px] text-muted whitespace-nowrap tabular-nums">${escapeHtml(dt)}</td>
            <td class="px-3 py-2.5 text-xs whitespace-nowrap">
              <div class="font-medium text-main">${escapeHtml(item.user_email || "--")}</div>
              <div class="text-[10px] text-muted uppercase">${escapeHtml(item.role || "")}</div>
            </td>
            <td class="px-3 py-2.5 text-xs text-main max-w-sm">
              <div class="font-medium">${escapeHtml(item.question)}</div>
              ${sqlHtml}
            </td>
            <td class="px-3 py-2.5 whitespace-nowrap">${_logStatusBadge(item.status)}</td>
            <td class="px-3 py-2.5 text-xs text-muted whitespace-nowrap text-right tabular-nums">${formatBytesVi(item.estimated_bytes || 0)}</td>
            <td class="px-3 py-2.5 text-xs text-main whitespace-nowrap text-right tabular-nums">${formatNumber(item.row_count || 0)}</td>
            <td class="px-3 py-2.5 text-xs font-mono text-muted whitespace-nowrap text-right tabular-nums">${formatNumber(item.duration_ms || 0)} ms</td>
          </tr>
        `;
      })
      .join("");

    bodyEl.innerHTML = `
      <div class="border border-token rounded-xl overflow-hidden">
        <table class="w-full border-collapse text-left">
          <thead>
            <tr class="surface-subtle text-[11px] font-semibold text-muted border-b border-token">
              <th class="px-3 py-2">Thời gian</th>
              <th class="px-3 py-2">Người dùng</th>
              <th class="px-3 py-2">Câu hỏi &amp; SQL</th>
              <th class="px-3 py-2">Trạng thái</th>
              <th class="px-3 py-2 text-right">Quét</th>
              <th class="px-3 py-2 text-right">Dòng</th>
              <th class="px-3 py-2 text-right">Thời lượng</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    `;
  } catch (err) {
    bodyEl.innerHTML = `<p class="text-xs text-rose-500">Lỗi kết nối khi tải lịch sử.</p>`;
  }
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    closeGlossaryModal();
    closeLogsModal();
  }
});

applyTheme(getCurrentTheme());
resetPipelineToIdle();
renderUserSidebar();
initAuth();
fetchHealth();
setInterval(fetchHealth, 30000);
refreshIcons();
