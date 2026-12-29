import { authFetch, getCurrentUser, getToken, openLoginModal } from "./auth.js?v=2.7";
import { destroyAllCharts, renderChart } from "./charts.js?v=2.7";
import {
  applyLivePipelineStep,
  hidePipelinePanel,
  initPhaseAPipeline,
  markRunningStepAsError,
  readChatSseStream,
  renderPipeline,
  resetPipelineToIdle,
  startPhaseBAnimation,
} from "./pipeline.js?v=2.7";
import {
  copySqlById,
  copyText,
  detectMetricType,
  downloadCsv,
  escapeHtml,
  formatBytesVi,
  formatDateVi,
  formatKpiShort,
  formatNumber,
  formatSqlPretty,
  getFriendlyColName,
  isIsoDateString,
  isNonFormattedNumberCol,
  refreshIcons,
} from "./utils.js?v=2.7";

let sessionId = "sess-" + Math.random().toString(36).slice(2, 10);
let lastUserQuestion = "";
let isRequestBusy = false;
const hitlOriginalSql = new Map();

function setInteractionBusy(busy) {
  isRequestBusy = busy;
  const btnSend = document.getElementById("btnSend");
  const btnNew = document.getElementById("btnNewChat");
  if (btnSend) btnSend.disabled = busy;
  if (btnNew) btnNew.disabled = busy;
  document.querySelectorAll(".prompt-card[data-q], [data-followup-btn='true']").forEach((b) => {
    b.disabled = busy;
  });
}

export async function fetchHealth() {
  const dotEl = document.getElementById("healthDot");
  try {
    const res = await fetch("/api/health");
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const data = await res.json();
    document.getElementById("healthRows").textContent = `${formatNumber(data.retail_rows)} dòng`;
    document.getElementById("healthRag").textContent = `${data.rag_docs} tài liệu`;
    document.getElementById("healthModel").textContent = data.groq_model || "--";
    if (dotEl) {
      dotEl.className = "inline-flex items-center gap-1.5 text-[11px] font-medium text-accent";
      dotEl.innerHTML = `<span class="w-1.5 h-1.5 rounded-full bg-current dot-pulse"></span> Sẵn sàng`;
    }
  } catch {
    if (dotEl) {
      dotEl.className = "inline-flex items-center gap-1.5 text-[11px] font-medium text-rose-500";
      dotEl.innerHTML = `<span class="w-1.5 h-1.5 rounded-full bg-rose-500"></span> Mất kết nối`;
    }
  }
}

function hideEmptyState() {
  document.getElementById("emptyState")?.classList.add("hidden");
}

function showEmptyState() {
  document.getElementById("emptyState")?.classList.remove("hidden");
}

function appendUserMessage(text) {
  hideEmptyState();
  const container = document.getElementById("chatContainer");
  const div = document.createElement("div");
  div.className = "max-w-3xl mx-auto flex justify-end";
  div.innerHTML = `<div class="btn-primary px-4 py-2.5 rounded-2xl rounded-tr-sm text-sm max-w-2xl">${escapeHtml(text)}</div>`;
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
    <span>Hệ thống đang phân tích câu hỏi &amp; kiểm tra an toàn truy vấn...</span>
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
  const div = document.createElement("div");
  div.className = `max-w-3xl mx-auto rounded-xl p-4 text-sm flex items-start gap-2.5 ${styles[tone] || styles.info}`;
  div.innerHTML = `
    <i data-lucide="${iconName}" class="w-4 h-4 shrink-0 mt-0.5"></i>
    <p class="font-medium leading-relaxed">${escapeHtml(text)}</p>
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
  bodyEl.classList.toggle("hidden", !isHidden);
  const btn = collapsedEl.querySelector("button");
  if (btn) btn.textContent = isHidden ? "Thu gọn" : "Xem chi tiết";
}

function collapseHitlCard(approvalId, summaryText = "", tone = "ok") {
  const card = document.getElementById(`hitl-${approvalId}`);
  const bodyEl = document.getElementById(`hitl-body-${approvalId}`);
  const collapsedEl = document.getElementById(`hitl-collapsed-${approvalId}`);
  const actionsEl = document.getElementById(`hitl-actions-${approvalId}`);
  const summaryEl = document.getElementById(`hitl-summary-${approvalId}`);
  const badgeEl = document.getElementById(`hitl-status-badge-${approvalId}`);
  if (!card || !bodyEl || !collapsedEl) return;
  if (summaryEl && summaryText) {
    const iconName = tone === "cancelled" ? "x-circle" : "check-circle-2";
    const iconCls = tone === "cancelled" ? "text-muted" : "text-accent";
    summaryEl.innerHTML = `<i data-lucide="${iconName}" class="w-4 h-4 ${iconCls}"></i><span>${escapeHtml(summaryText)}</span>`;
  }
  if (badgeEl) {
    if (tone === "cancelled") {
      badgeEl.className = "px-2.5 py-0.5 rounded-full surface-subtle border border-token text-muted text-[11px] font-semibold inline-flex items-center gap-1.5";
      badgeEl.innerHTML = `<i data-lucide="x-circle" class="w-3.5 h-3.5"></i><span>Đã hủy</span>`;
    } else {
      badgeEl.className = "px-2.5 py-0.5 rounded-full badge-ok text-[11px] font-semibold inline-flex items-center gap-1.5";
      badgeEl.innerHTML = `<i data-lucide="check-circle-2" class="w-3.5 h-3.5"></i><span>Đã duyệt</span>`;
    }
  }
  card.className = "max-w-3xl mx-auto surface-card border border-token rounded-xl px-4 py-2.5 space-y-3";
  if (actionsEl) actionsEl.classList.add("hidden");
  bodyEl.classList.add("hidden");
  collapsedEl.classList.remove("hidden");
  refreshIcons();
}

function buildKpiCardsHtml(columns, rows) {
  if (!Array.isArray(rows) || rows.length !== 1) return "";
  const row = rows[0];
  const numericCols = columns.filter(
    (c) => typeof row[c] === "number" && Number.isFinite(row[c]) && !isNonFormattedNumberCol(c)
  );
  if (!numericCols.length) return "";
  const colsClass = numericCols.length <= 2 ? "grid-cols-1 sm:grid-cols-2" : "grid-cols-1 sm:grid-cols-2 lg:grid-cols-3";
  const cards = numericCols
    .slice(0, 6)
    .map((c) => {
      const rawVal = row[c];
      const exactStr = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 4 }).format(rawVal);
      const displayStr = formatKpiShort(rawVal, c);
      const showExactSub = String(displayStr).trim() !== exactStr.trim();
      return `
        <div title="Giá trị chính xác: ${escapeHtml(exactStr)}" class="p-4 rounded-xl surface-subtle border border-token">
          <p class="text-[11px] font-semibold uppercase tracking-wider text-muted truncate">${escapeHtml(getFriendlyColName(c))}</p>
          <p class="text-2xl font-semibold tracking-tight text-main tabular-nums mt-1">${displayStr}</p>
          ${showExactSub ? `<p class="text-[11px] text-muted font-mono tabular-nums mt-0.5">${escapeHtml(exactStr)}</p>` : ""}
        </div>
      `;
    })
    .join("");
  return `<div class="grid ${colsClass} gap-3">${cards}</div>`;
}

const READABLE_COL_PRIORITY = ["product_name", "full_name", "customer_name", "order_code", "category", "channel"];

function orderTableColumns(columns) {
  const rank = (col) => {
    const lower = String(col).toLowerCase();
    const pIdx = READABLE_COL_PRIORITY.indexOf(lower);
    if (pIdx !== -1) return pIdx;
    const mType = detectMetricType(col);
    if (mType === "index") return 50;
    if (mType === "id") return 200;
    return 100;
  };
  return columns
    .map((c, i) => ({ c, i, r: rank(c) }))
    .sort((a, b) => a.r - b.r || a.i - b.i)
    .map((x) => x.c);
}

function formatTableCell(val, colName) {
  if (val === null || val === undefined) return "";
  if (isIsoDateString(val)) return escapeHtml(formatDateVi(val));
  if (isNonFormattedNumberCol(colName)) return escapeHtml(val);
  return formatNumber(val);
}

function appendResultCard(data) {
  const container = document.getElementById("chatContainer");
  const uid = "res-" + Date.now() + "-" + Math.random().toString(36).slice(2, 6);
  const questionText = data.question || lastUserQuestion || "Truy vấn dữ liệu";
  const user = getCurrentUser();
  const isAdmin = user && user.role === "admin";

  const piiBadge = data.pii_masked
    ? `<span class="px-2.5 py-0.5 rounded-full badge-warn text-[11px] font-semibold inline-flex items-center gap-1"><i data-lucide="lock" class="w-3 h-3"></i><span>Đã che dữ liệu cá nhân</span></span>`
    : isAdmin
      ? `<span class="px-2.5 py-0.5 rounded-full badge-ok text-[11px] font-semibold inline-flex items-center gap-1"><i data-lucide="unlock" class="w-3 h-3"></i><span>Toàn quyền (Admin)</span></span>`
      : `<span class="px-2.5 py-0.5 rounded-full surface-subtle border border-token text-muted text-[11px] font-medium inline-flex items-center gap-1"><i data-lucide="shield-check" class="w-3 h-3 text-accent"></i><span>Không chứa dữ liệu cá nhân</span></span>`;

  const cols = orderTableColumns(data.columns || []);
  const rows = data.rows || [];
  const kpiCardsHtml = buildKpiCardsHtml(cols, rows);
  const rawSql = data.sql || "";
  const prettySql = formatSqlPretty(rawSql);
  const numericColSet = new Set(
    cols.filter((c) => !isNonFormattedNumberCol(c) && rows.some((r) => typeof r[c] === "number" && Number.isFinite(r[c])))
  );

  const insightsHtml = (data.insights || [])
    .map((item) => `<li class="flex items-start gap-2"><span class="w-1.5 h-1.5 rounded-full bg-current text-accent mt-2 shrink-0"></span><span>${escapeHtml(item)}</span></li>`)
    .join("");

  const hasChart = data.chart && data.chart.type && data.chart.type !== "none" && rows.length >= 2;
  const theadHtml = cols
    .map((c) => `<th class="px-3.5 py-2.5 ${numericColSet.has(c) ? "text-right" : "text-left"} text-[11px] font-semibold uppercase tracking-wider text-muted surface-subtle border-b border-token whitespace-nowrap">${escapeHtml(getFriendlyColName(c))}</th>`)
    .join("");
  const tbodyHtml = rows
    .map(
      (r) =>
        `<tr class="table-row-hover border-b border-token">${cols
          .map((c) => {
            const align = numericColSet.has(c) ? "text-right tabular-nums font-medium" : "text-left";
            return `<td class="px-3.5 py-2.5 text-xs text-main ${align} whitespace-nowrap">${formatTableCell(r[c], c)}</td>`;
          })
          .join("")}</tr>`
    )
    .join("");

  const followUps = Array.isArray(data.follow_ups) ? data.follow_ups.slice(0, 3) : [];
  const followUpsHtml = followUps.length
    ? `<div class="pt-1 space-y-2"><p class="text-[11px] font-semibold uppercase tracking-wider text-muted">Gợi ý hỏi tiếp</p><div class="flex flex-wrap gap-2" id="followups-${uid}"></div></div>`
    : "";
  const promoteBtnHtml =
    user && user.role === "admin"
      ? `<button id="fb-promote-${uid}" type="button" class="cursor-pointer px-2.5 py-1 rounded-lg badge-accent text-xs font-medium inline-flex items-center gap-1.5"><i data-lucide="bookmark-plus" class="w-3.5 h-3.5"></i><span>Lưu làm mẫu RAG</span></button>`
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
    ${hasChart ? `<div class="border border-token rounded-xl p-4 surface-card"><p id="chart-title-${uid}" class="text-xs font-semibold text-main mb-3">${escapeHtml(data.chart.title || "Biểu đồ trực quan")}</p><div class="h-64"><canvas id="chart-${uid}"></canvas></div></div>` : ""}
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
        <button id="fb-up-${uid}" type="button" class="cursor-pointer px-2.5 py-1 rounded-lg btn-ghost text-xs font-medium inline-flex items-center gap-1.5"><i data-lucide="thumbs-up" class="w-3.5 h-3.5"></i><span>Hữu ích</span></button>
        <button id="fb-down-${uid}" type="button" class="cursor-pointer px-2.5 py-1 rounded-lg btn-ghost text-xs font-medium inline-flex items-center gap-1.5"><i data-lucide="thumbs-down" class="w-3.5 h-3.5"></i><span>Chưa chuẩn</span></button>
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
          <button type="button" id="copy-res-sql-${uid}" class="cursor-pointer px-2 py-0.5 rounded btn-ghost text-[11px] font-medium inline-flex items-center gap-1">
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
  document.getElementById(`copy-res-sql-${uid}`)?.addEventListener("click", (e) => copyText(rawSql, e.currentTarget));

  const followContainer = document.getElementById(`followups-${uid}`);
  if (followContainer) {
    followUps.forEach((fq) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.dataset.followupBtn = "true";
      btn.disabled = isRequestBusy;
      btn.className = "cursor-pointer px-3 py-1.5 rounded-full btn-ghost text-xs font-medium text-left disabled:opacity-50";
      btn.textContent = fq;
      btn.addEventListener("click", () => sendMessage(fq));
      followContainer.appendChild(btn);
    });
  }

  const sendFeedback = async (rating, promoteToRag) => {
    const statusEl = document.getElementById(`fb-status-${uid}`);
    const btns = [`fb-up-${uid}`, `fb-down-${uid}`, `fb-promote-${uid}`].map((id) => document.getElementById(id));
    btns.forEach((b) => b && (b.disabled = true));
    if (statusEl) statusEl.textContent = "Đang gửi phản hồi...";
    try {
      const res = await authFetch("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ log_id: data.log_id || null, question: questionText, sql: data.sql || "", rating, promote_to_rag: promoteToRag }),
      });
      const fbData = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (statusEl) statusEl.textContent = fbData.detail || "Lỗi gửi phản hồi.";
        btns.forEach((b) => b && (b.disabled = false));
        return;
      }
      if (fbData.promoted_to_rag) {
        if (statusEl) statusEl.textContent = "Đã lưu làm mẫu tham khảo.";
        if (typeof fbData.rag_docs === "number") document.getElementById("healthRag").textContent = `${fbData.rag_docs} tài liệu`;
      } else if (statusEl) {
        statusEl.textContent = rating === 1 ? "Đã ghi nhận đánh giá hữu ích." : "Đã ghi nhận góp ý.";
      }
    } catch {
      if (statusEl) statusEl.textContent = "Lỗi kết nối khi gửi phản hồi.";
      btns.forEach((b) => b && (b.disabled = false));
    }
  };

  document.getElementById(`fb-up-${uid}`)?.addEventListener("click", () => sendFeedback(1, false));
  document.getElementById(`fb-down-${uid}`)?.addEventListener("click", () => sendFeedback(-1, false));
  document.getElementById(`fb-promote-${uid}`)?.addEventListener("click", () => sendFeedback(1, true));

  if (hasChart) renderChart(`chart-${uid}`, data.chart, rows, `chart-title-${uid}`);
  container.scrollTop = container.scrollHeight;
}

async function approveQuery(approvalId, approved) {
  if (isRequestBusy) return;
  const sqlEl = document.getElementById(`sql-${approvalId}`);
  const editedText = sqlEl ? sqlEl.value : "";
  const origEntry = hitlOriginalSql.get(approvalId);
  const wasEdited = Boolean(origEntry && editedText.trim() !== origEntry.pretty.trim());
  const sql = !wasEdited && origEntry ? origEntry.raw : editedText;
  const card = document.getElementById(`hitl-${approvalId}`);
  if (card) card.querySelectorAll("button").forEach((b) => (b.disabled = true));
  setInteractionBusy(true);
  const loadingId = appendLoading();
  if (approved) startPhaseBAnimation();

  try {
    const res = await authFetch("/api/approve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approval_id: approvalId, sql, approved }),
    });
    const data = await res.json().catch(() => ({}));
    document.getElementById(loadingId)?.remove();

    if (!res.ok) {
      const errMsg = data.detail || "Bị chặn bởi kiểm duyệt bảo mật";
      markRunningStepAsError(errMsg);
      if (card) card.querySelectorAll("button").forEach((b) => (b.disabled = false));
      appendSystemMessage(`Bị chặn / Lỗi: ${errMsg}`, "blocked");
      return;
    }
    if (Array.isArray(data.trace)) renderPipeline(data.trace, data.total_ms || 0);
    hitlOriginalSql.delete(approvalId);
    if (data.status === "cancelled") {
      collapseHitlCard(approvalId, "Đã hủy thực thi truy vấn", "cancelled");
      if (card) card.querySelectorAll("button").forEach((b) => (b.disabled = false));
      appendSystemMessage(data.message, "info");
      return;
    }
    if (wasEdited) {
      collapseHitlCard(approvalId, "Đã duyệt SQL (đã chỉnh sửa)", "ok");
    } else {
      collapseHitlCard(approvalId, "", "ok");
    }
    if (card) card.querySelectorAll("button").forEach((b) => (b.disabled = false));
    appendResultCard(data);
  } catch {
    document.getElementById(loadingId)?.remove();
    markRunningStepAsError("Lỗi kết nối server khi thực thi SQL.");
    if (card) card.querySelectorAll("button").forEach((b) => (b.disabled = false));
    appendSystemMessage("Lỗi kết nối server khi thực thi SQL.", "blocked");
  } finally {
    setInteractionBusy(false);
  }
}

function appendHitlCard(data) {
  const container = document.getElementById("chatContainer");
  const estBytesStr = formatBytesVi(data.estimated_bytes || 0);
  const rawSql = data.sql || "";
  const prettySql = formatSqlPretty(rawSql);
  hitlOriginalSql.set(data.approval_id, { raw: rawSql, pretty: prettySql });
  const sources = data.retrieved_sources || [];
  const ragDetailsHtml = sources.length
    ? `<details class="text-xs text-muted"><summary class="cursor-pointer inline-flex items-center gap-1.5 hover:text-main font-medium select-none"><i data-lucide="layers" class="w-3.5 h-3.5 text-accent"></i><span>Đã tham chiếu ${sources.length} nguồn ngữ cảnh</span></summary><ul class="mt-2 pl-4 space-y-1 border-l border-token">${sources.map((s) => `<li class="text-[11px] text-muted flex items-center gap-1.5"><i data-lucide="file-text" class="w-3 h-3 shrink-0"></i><span>${escapeHtml(s)}</span></li>`).join("")}</ul></details>`
    : "";
  const costBannerHtml =
    data.cost_status === "warning" || data.cost_warning_vi
      ? `<div class="px-3.5 py-2.5 rounded-xl badge-warn text-xs font-medium flex items-start gap-2"><i data-lucide="alert-triangle" class="w-4 h-4 shrink-0 mt-0.5"></i><span>${escapeHtml(data.cost_warning_vi || "Cảnh báo: truy vấn dự kiến quét lượng dữ liệu lớn.")}</span></div>`
      : "";

  const div = document.createElement("div");
  div.id = `hitl-${data.approval_id}`;
  div.className = "max-w-3xl mx-auto surface-card border border-token rounded-2xl p-5 space-y-3.5";
  div.innerHTML = `
    <div id="hitl-collapsed-${data.approval_id}" class="hidden flex items-center justify-between gap-3 text-xs">
      <div id="hitl-summary-${data.approval_id}" class="flex items-center gap-2 font-medium text-main">
        <i data-lucide="check-circle-2" class="w-4 h-4 text-accent"></i><span>Đã duyệt SQL</span>
        <span class="text-muted font-normal tabular-nums">• ~${formatNumber(data.estimated_rows)} dòng • ~${estBytesStr}</span>
      </div>
      <button type="button" id="hitl-toggle-${data.approval_id}" class="cursor-pointer px-2.5 py-1 rounded-lg btn-ghost text-xs font-medium">Xem chi tiết</button>
    </div>
    <div id="hitl-body-${data.approval_id}" class="space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <span id="hitl-status-badge-${data.approval_id}" class="px-2.5 py-0.5 rounded-full badge-accent text-[11px] font-semibold inline-flex items-center gap-1.5"><i data-lucide="shield-check" class="w-3.5 h-3.5"></i><span>Chờ xác nhận</span></span>
          <span class="text-xs text-muted tabular-nums">Ước tính: <strong class="text-main">~${formatNumber(data.estimated_rows)} dòng • ~${estBytesStr}</strong></span>
        </div>
        <span class="text-[11px] font-mono text-muted">${escapeHtml(data.provider_used || "")}</span>
      </div>
      ${costBannerHtml}
      <p class="text-sm text-main leading-relaxed"><span class="font-semibold">Giải thích:</span> ${escapeHtml(data.explanation_vi)}</p>
      <div class="rounded-xl border border-token overflow-hidden">
        <div class="px-3 py-2 surface-subtle border-b border-token flex items-center justify-between">
          <span class="text-[11px] font-medium text-muted">Câu lệnh SQL đề xuất (có thể chỉnh sửa)</span>
          <button type="button" id="hitl-copy-${data.approval_id}" class="cursor-pointer px-2 py-1 rounded-md btn-ghost text-[11px] font-medium inline-flex items-center gap-1"><i data-lucide="copy" class="w-3 h-3"></i><span>Copy</span></button>
        </div>
        <textarea id="sql-${data.approval_id}" rows="${Math.min(Math.max(prettySql.split("\n").length, 4), 10)}" class="w-full p-3.5 surface-code sql-editor focus:outline-none block resize-y">${escapeHtml(prettySql)}</textarea>
      </div>
      ${ragDetailsHtml}
      <div id="hitl-actions-${data.approval_id}" class="flex items-center gap-2.5 pt-1">
        <button type="button" id="hitl-approve-${data.approval_id}" class="cursor-pointer px-4 py-2 rounded-xl btn-primary text-xs font-semibold inline-flex items-center gap-1.5"><i data-lucide="play" class="w-3.5 h-3.5"></i><span>Duyệt &amp; Chạy SQL</span></button>
        <button type="button" id="hitl-cancel-${data.approval_id}" class="cursor-pointer px-4 py-2 rounded-xl btn-ghost text-xs font-medium inline-flex items-center gap-1.5"><i data-lucide="x" class="w-3.5 h-3.5"></i><span>Hủy</span></button>
      </div>
    </div>
  `;
  container.appendChild(div);
  refreshIcons();

  document.getElementById(`hitl-toggle-${data.approval_id}`)?.addEventListener("click", () => toggleHitlDetails(data.approval_id));
  document.getElementById(`hitl-copy-${data.approval_id}`)?.addEventListener("click", (e) => copySqlById(`sql-${data.approval_id}`, e.currentTarget));
  document.getElementById(`hitl-approve-${data.approval_id}`)?.addEventListener("click", () => approveQuery(data.approval_id, true));
  document.getElementById(`hitl-cancel-${data.approval_id}`)?.addEventListener("click", () => approveQuery(data.approval_id, false));
  container.scrollTop = container.scrollHeight;
}

export async function sendMessage(text) {
  const q = text.trim();
  if (!q || isRequestBusy) return false;
  if (!getToken()) {
    openLoginModal("Vui lòng đăng nhập trước khi đặt câu hỏi.");
    return false;
  }

  lastUserQuestion = q;
  appendUserMessage(q);
  const loadingId = appendLoading();
  setInteractionBusy(true);
  initPhaseAPipeline();

  try {
    const res = await authFetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify({ session_id: sessionId, message: q }),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      document.getElementById(loadingId)?.remove();
      const errMsg = errData.detail || "Không thể xử lý câu hỏi.";
      markRunningStepAsError(errMsg);
      appendSystemMessage(`Lỗi: ${errMsg}`, "blocked");
      return true;
    }

    const { result: data, streamError } = await readChatSseStream(res, applyLivePipelineStep);
    document.getElementById(loadingId)?.remove();

    if (streamError) {
      markRunningStepAsError(streamError);
      appendSystemMessage(`Lỗi: ${streamError}`, "blocked");
      return true;
    }
    if (!data) {
      markRunningStepAsError("Luồng SSE kết thúc không có dữ liệu.");
      appendSystemMessage("Không nhận được phản hồi hoàn chỉnh từ máy chủ.", "blocked");
      return true;
    }
    if (Array.isArray(data.trace)) renderPipeline(data.trace, data.total_ms || 0);
    if (data.status === "awaiting_approval") appendHitlCard(data);
    else if (data.status === "clarify") appendSystemMessage(data.message, "clarify");
    else if (data.status === "blocked" || data.status === "out_of_scope") appendSystemMessage(data.message, "blocked");
    else appendSystemMessage(data.message || "Không thể xử lý yêu cầu.", "blocked");
    return true;
  } catch {
    document.getElementById(loadingId)?.remove();
    markRunningStepAsError("Không thể kết nối đến máy chủ phân tích.");
    appendSystemMessage("Không thể kết nối đến máy chủ phân tích.", "blocked");
    return true;
  } finally {
    setInteractionBusy(false);
  }
}

export async function handleSubmit(e) {
  e.preventDefault();
  if (isRequestBusy) return;
  const input = document.getElementById("chatInput");
  const val = input.value;
  if (!val.trim()) return;
  if (!getToken()) {
    openLoginModal("Vui lòng đăng nhập trước khi đặt câu hỏi.");
    return;
  }
  input.value = "";
  await sendMessage(val);
}

export function clearChatUi() {
  destroyAllCharts();
  hitlOriginalSql.clear();
  lastUserQuestion = "";
  sessionId = "sess-" + Math.random().toString(36).slice(2, 10);
  const container = document.getElementById("chatContainer");
  const emptyState = document.getElementById("emptyState");
  if (container) {
    Array.from(container.children).forEach((child) => {
      if (child !== emptyState) child.remove();
    });
  }
  showEmptyState();
  resetPipelineToIdle();
  hidePipelinePanel();
  refreshIcons();
}

export async function resetChat() {
  if (isRequestBusy) return;
  const oldSessionId = sessionId;
  clearChatUi();
  await authFetch(`/api/session/${oldSessionId}`, { method: "DELETE" }).catch(() => {});
}
