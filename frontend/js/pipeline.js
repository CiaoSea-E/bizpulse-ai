import { BASE_PIPELINE_STEPS } from "./config.js?v=2.3";
import { escapeHtml, formatNumber, refreshIcons } from "./utils.js?v=2.3";

let pipelineTimeoutId = null;
let currentPipelineSteps = BASE_PIPELINE_STEPS.map((s) => ({
  ...s,
  status: "idle",
  duration_ms: 0,
  detail: "",
}));

export function openPipelinePanel() {
  const panel = document.getElementById("pipelinePanel");
  if (panel) panel.classList.remove("hidden");
}

export function hidePipelinePanel() {
  const panel = document.getElementById("pipelinePanel");
  if (panel) panel.classList.add("hidden");
}

export function togglePipelinePanel() {
  const panel = document.getElementById("pipelinePanel");
  if (panel) panel.classList.toggle("hidden");
}

export function stopPipelineAnimation() {
  if (pipelineTimeoutId !== null) {
    clearTimeout(pipelineTimeoutId);
    pipelineTimeoutId = null;
  }
}

export function markRunningStepAsError(errMsg) {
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

// Trên màn hình hẹp panel phủ lên khung chat nên chỉ mở khi người dùng bấm nút
function autoOpenPipelinePanel() {
  if (window.matchMedia("(min-width: 1024px)").matches) openPipelinePanel();
}

export function initPhaseAPipeline() {
  autoOpenPipelinePanel();
  stopPipelineAnimation();
  currentPipelineSteps = BASE_PIPELINE_STEPS.map((s) => ({
    ...s,
    status: "idle",
    duration_ms: 0,
    detail: "",
  }));
  renderPipeline(currentPipelineSteps, 0);
}

export function applyLivePipelineStep(evt) {
  if (!evt || !evt.step_id) return;
  const idx = currentPipelineSteps.findIndex((s) => s.step_id === evt.step_id);
  if (idx === -1) return;
  currentPipelineSteps[idx] = {
    ...currentPipelineSteps[idx],
    status: evt.status || currentPipelineSteps[idx].status,
    duration_ms: typeof evt.duration_ms === "number" ? evt.duration_ms : currentPipelineSteps[idx].duration_ms,
    detail: evt.detail ?? currentPipelineSteps[idx].detail,
  };
  const runningTotal = currentPipelineSteps.reduce((acc, s) => acc + (s.duration_ms || 0), 0);
  renderPipeline(currentPipelineSteps, runningTotal);
}

export function startPhaseBAnimation() {
  autoOpenPipelinePanel();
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

export function resetPipelineToIdle() {
  stopPipelineAnimation();
  currentPipelineSteps = BASE_PIPELINE_STEPS.map((s) => ({
    ...s,
    status: "idle",
    duration_ms: 0,
    detail: "",
  }));
  renderPipeline(currentPipelineSteps, 0);
}

function stepStatusMeta(status) {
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

export function renderPipeline(steps, totalMs = 0) {
  if (Array.isArray(steps) && !steps.some((s) => s.status === "running")) {
    stopPipelineAnimation();
  }
  currentPipelineSteps = steps;
  const container = document.getElementById("pipelineSteps");
  const totalEl = document.getElementById("pipelineTotalMs");
  if (!container) return;

  if (totalEl) {
    totalEl.textContent = `${formatNumber(totalMs || 0)} ms`;
  }

  container.innerHTML = steps
    .map((s) => {
      const meta = stepStatusMeta(s.status);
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

export async function readChatSseStream(response, onStep) {
  let result = null;
  let streamError = null;
  const reader = response.body?.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const handleSseBlock = (block) => {
    const lines = block.split(/\r?\n/);
    let eventName = "message";
    const dataLines = [];
    for (const line of lines) {
      if (line.startsWith("event:")) eventName = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
    }
    if (!dataLines.length) return;
    let parsed = null;
    try {
      parsed = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }
    if (eventName === "step" && typeof onStep === "function") {
      onStep(parsed);
    } else if (eventName === "result") {
      result = parsed;
    } else if (eventName === "error") {
      streamError = parsed.detail || "Lỗi xử lý AI Agent.";
    }
  };

  if (reader) {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() || "";
      for (const part of parts) {
        if (part.trim()) handleSseBlock(part);
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) handleSseBlock(buffer);
  }
  return { result, streamError };
}
