import { authFetch, getCurrentUser, getToken, openLoginModal } from "./auth.js?v=2.7";
import { fetchHealth } from "./chat.js?v=2.7";
import { LOG_STATUS_LABELS } from "./config.js?v=2.7";
import { escapeHtml, formatBytesVi, formatNumber, formatSqlPretty, refreshIcons } from "./utils.js?v=2.7";

function setGlossaryStatus(msg = "", tone = "info") {
  const el = document.getElementById("glossaryFormStatus");
  if (!el) return;
  if (!msg) {
    el.classList.add("hidden");
    el.textContent = "";
    return;
  }
  const clsMap = {
    ok: "badge-ok",
    error: "badge-danger",
    info: "surface-subtle border border-token text-muted",
  };
  el.className = `px-3 py-2 rounded-lg text-xs font-medium ${clsMap[tone] || clsMap.info}`;
  el.textContent = msg;
}

export async function openGlossaryModal() {
  document.getElementById("glossaryModal")?.classList.remove("hidden");
  setGlossaryStatus("");
  const adminForm = document.getElementById("glossaryAdminForm");
  const readonlyNote = document.getElementById("glossaryReadonlyNote");
  const user = getCurrentUser();
  if (user && user.role === "admin") {
    adminForm?.classList.remove("hidden");
    readonlyNote?.classList.add("hidden");
  } else {
    adminForm?.classList.add("hidden");
    readonlyNote?.classList.remove("hidden");
  }
  await loadGlossary();
  refreshIcons();
}

export function closeGlossaryModal() {
  document.getElementById("glossaryModal")?.classList.add("hidden");
}

export async function loadGlossary() {
  const listEl = document.getElementById("glossaryList");
  listEl.innerHTML = `<p class="text-xs text-muted">Đang tải từ điển...</p>`;
  try {
    const res = await authFetch("/api/glossary");
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      listEl.innerHTML = `<p class="text-xs text-rose-500">${escapeHtml(err.detail || "Không thể tải từ điển chỉ số.")}</p>`;
      return;
    }
    const data = await res.json().catch(() => null);
    const items = data?.items || [];
    if (!items.length) {
      listEl.innerHTML = `<p class="text-xs text-muted">Chưa có chỉ số nào trong từ điển.</p>`;
      return;
    }
    listEl.innerHTML = items
      .map(
        (g) => `
        <div class="p-3.5 rounded-xl border border-token surface-card space-y-1.5">
          <div class="font-semibold text-sm text-main">${escapeHtml(g.term)}</div>
          <p class="text-xs text-muted">${escapeHtml(g.definition)}</p>
          <pre class="text-[11px] sql-editor surface-code p-2.5 rounded-lg whitespace-pre-wrap break-words">${escapeHtml(g.sql_formula)}</pre>
        </div>`
      )
      .join("");
  } catch {
    listEl.innerHTML = `<p class="text-xs text-rose-500">Không thể tải từ điển.</p>`;
  }
}

export async function saveGlossaryItem() {
  const btn = document.getElementById("btnSaveGlossary");
  const term = document.getElementById("glTerm").value.trim();
  const definition = document.getElementById("glDef").value.trim();
  const sql_formula = document.getElementById("glFormula").value.trim();
  if (!term || !definition || !sql_formula) {
    setGlossaryStatus("Vui lòng nhập đầy đủ Tên chỉ số, Định nghĩa và Công thức SQL.", "error");
    return;
  }
  const origLabel = btn ? btn.textContent : "";
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Đang lưu...";
  }
  setGlossaryStatus("Đang lưu chỉ số và cập nhật kho tri thức...", "info");
  try {
    const res = await authFetch("/api/glossary", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ term, definition, sql_formula }),
    });
    if (res.ok) {
      document.getElementById("glTerm").value = "";
      document.getElementById("glDef").value = "";
      document.getElementById("glFormula").value = "";
      setGlossaryStatus("Đã lưu chỉ số mới và cập nhật từ điển thành công.", "ok");
      await loadGlossary();
      await fetchHealth();
    } else {
      const err = await res.json().catch(() => ({}));
      setGlossaryStatus(err.detail || "Không thể lưu chỉ số.", "error");
    }
  } catch {
    setGlossaryStatus("Lỗi kết nối máy chủ khi lưu chỉ số.", "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = origLabel || "Lưu & cập nhật";
    }
  }
}

function logStatusBadge(status) {
  const meta = LOG_STATUS_LABELS[status] || {
    label: status || "--",
    cls: "surface-subtle border border-token text-muted",
  };
  return `<span class="px-2 py-0.5 rounded-full text-[11px] font-medium ${meta.cls}">${escapeHtml(meta.label)}</span>`;
}

export async function openLogsModal() {
  if (!getToken()) {
    openLoginModal("Vui lòng đăng nhập để xem lịch sử truy vấn.");
    return;
  }
  document.getElementById("logsModal")?.classList.remove("hidden");
  const subEl = document.getElementById("logsModalSubtitle");
  const user = getCurrentUser();
  if (subEl && user) {
    subEl.textContent =
      user.role === "admin"
        ? "Chế độ Admin: Hiển thị toàn bộ lịch sử truy vấn của tất cả người dùng"
        : `Chế độ Analyst: Hiển thị lịch sử truy vấn của ${user.email}`;
  }
  await loadLogs();
  refreshIcons();
}

export function closeLogsModal() {
  document.getElementById("logsModal")?.classList.add("hidden");
}

export async function loadLogs() {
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
          ? `<details class="mt-1"><summary class="cursor-pointer text-[11px] text-accent font-medium">Xem SQL</summary><pre class="mt-1 p-2 rounded-lg surface-code text-[11px] sql-editor overflow-x-auto max-w-md">${escapeHtml(formatSqlPretty(item.generated_sql))}</pre></details>`
          : "";
        return `
          <tr class="border-b border-token table-row-hover align-top">
            <td class="px-3 py-2.5 text-[11px] text-muted whitespace-nowrap tabular-nums">${escapeHtml(dt)}</td>
            <td class="px-3 py-2.5 text-xs whitespace-nowrap"><div class="font-medium text-main">${escapeHtml(item.user_email || "--")}</div><div class="text-[10px] text-muted uppercase">${escapeHtml(item.role || "")}</div></td>
            <td class="px-3 py-2.5 text-xs text-main max-w-sm"><div class="font-medium">${escapeHtml(item.question)}</div>${sqlHtml}</td>
            <td class="px-3 py-2.5 whitespace-nowrap">${logStatusBadge(item.status)}</td>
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
              <th class="px-3 py-2">Thời gian</th><th class="px-3 py-2">Người dùng</th><th class="px-3 py-2">Câu hỏi &amp; SQL</th>
              <th class="px-3 py-2">Trạng thái</th><th class="px-3 py-2 text-right">Quét</th><th class="px-3 py-2 text-right">Dòng</th><th class="px-3 py-2 text-right">Thời lượng</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    `;
  } catch {
    bodyEl.innerHTML = `<p class="text-xs text-rose-500">Lỗi kết nối khi tải lịch sử.</p>`;
  }
}
