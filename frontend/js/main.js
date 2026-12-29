import { handleLoginSubmit, initAuth, logout, quickLogin, renderUserSidebar, setOnLoginSuccess, setOnLogout } from "./auth.js?v=2.7";
import { clearChatUi, fetchHealth, handleSubmit, resetChat, sendMessage } from "./chat.js?v=2.7";
import { closeGlossaryModal, closeLogsModal, loadLogs, openGlossaryModal, openLogsModal, saveGlossaryItem } from "./modals.js?v=2.7";
import { resetPipelineToIdle, togglePipelinePanel } from "./pipeline.js?v=2.7";
import { applyTheme, getCurrentTheme, toggleTheme } from "./theme.js?v=2.7";
import { refreshIcons } from "./utils.js?v=2.7";

function setSidebarOpen(open) {
  document.getElementById("sidebar")?.classList.toggle("is-open", open);
  document.getElementById("sidebarBackdrop")?.classList.toggle("is-open", open);
  document.getElementById("btnToggleSidebar")?.setAttribute("aria-expanded", String(open));
}

function bindEvents() {
  document.getElementById("btnToggleSidebar")?.addEventListener("click", () => setSidebarOpen(true));
  document.getElementById("sidebarBackdrop")?.addEventListener("click", () => setSidebarOpen(false));
  document.querySelectorAll("#sidebar button").forEach((btn) => btn.addEventListener("click", () => setSidebarOpen(false)));
  document.getElementById("btnLogout")?.addEventListener("click", logout);
  document.getElementById("btnNewChat")?.addEventListener("click", resetChat);
  document.getElementById("btnOpenLogs")?.addEventListener("click", openLogsModal);
  document.getElementById("btnOpenGlossary")?.addEventListener("click", openGlossaryModal);
  document.getElementById("btnThemeToggle")?.addEventListener("click", toggleTheme);
  document.getElementById("btnTogglePipeline")?.addEventListener("click", togglePipelinePanel);
  document.getElementById("btnClosePipeline")?.addEventListener("click", togglePipelinePanel);

  document.getElementById("chatForm")?.addEventListener("submit", handleSubmit);
  document.getElementById("loginForm")?.addEventListener("submit", handleLoginSubmit);

  document.querySelectorAll(".prompt-card[data-q]").forEach((btn) => {
    btn.addEventListener("click", () => sendMessage(btn.dataset.q || ""));
  });
  document.querySelectorAll("[data-quick-email][data-quick-password]").forEach((btn) => {
    btn.addEventListener("click", () => quickLogin(btn.dataset.quickEmail || "", btn.dataset.quickPassword || ""));
  });

  document.getElementById("btnCloseGlossary")?.addEventListener("click", closeGlossaryModal);
  document.getElementById("btnSaveGlossary")?.addEventListener("click", saveGlossaryItem);
  document.getElementById("logsStatusFilter")?.addEventListener("change", loadLogs);
  document.getElementById("btnReloadLogs")?.addEventListener("click", loadLogs);
  document.getElementById("btnCloseLogs")?.addEventListener("click", closeLogsModal);

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      setSidebarOpen(false);
      closeGlossaryModal();
      closeLogsModal();
    }
  });
}

setOnLoginSuccess(fetchHealth);
setOnLogout(clearChatUi);
bindEvents();
applyTheme(getCurrentTheme());
resetPipelineToIdle();
renderUserSidebar();
initAuth();
fetchHealth();
setInterval(fetchHealth, 30000);
refreshIcons();
