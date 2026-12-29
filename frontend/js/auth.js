import { TOKEN_KEY, USER_KEY } from "./config.js?v=2.7";
import { hidePipelinePanel, resetPipelineToIdle } from "./pipeline.js?v=2.7";
import { refreshIcons } from "./utils.js?v=2.7";

let currentUser = null;
let onLoginSuccessCallback = null;
let onLogoutCallback = null;

export function setOnLoginSuccess(fn) {
  onLoginSuccessCallback = fn;
}

export function setOnLogout(fn) {
  onLogoutCallback = fn;
}

export function getCurrentUser() {
  return currentUser;
}

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

export function renderUserSidebar() {
  const nameEl = document.getElementById("userFullName");
  const emailEl = document.getElementById("userEmail");
  const badgeEl = document.getElementById("roleBadge");
  const secEl = document.getElementById("pipelineSecurityMode");
  if (!nameEl || !emailEl || !badgeEl) return;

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

export function setSessionAuth(token, user) {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
  currentUser = user;
  renderUserSidebar();
}

export function clearSessionAuth() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
  currentUser = null;
  renderUserSidebar();
}

export function openLoginModal(message = "") {
  const modal = document.getElementById("loginModal");
  const errEl = document.getElementById("loginError");
  if (!modal || !errEl) return;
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

export function closeLoginModal() {
  document.getElementById("loginModal")?.classList.add("hidden");
}

export async function authFetch(url, options = {}) {
  const token = getToken();
  const headers = { ...(options.headers || {}) };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  const res = await fetch(url, { ...options, headers });
  if (res.status === 401) {
    clearSessionAuth();
    if (typeof onLogoutCallback === "function") onLogoutCallback();
    document.getElementById("glossaryModal")?.classList.add("hidden");
    document.getElementById("logsModal")?.classList.add("hidden");
    resetPipelineToIdle();
    hidePipelinePanel();
    openLoginModal("Phiên đăng nhập đã hết hạn hoặc không hợp lệ. Vui lòng đăng nhập lại.");
  }
  return res;
}

function setLoginButtonsDisabled(disabled) {
  const btn = document.getElementById("btnLoginSubmit");
  if (btn) btn.disabled = disabled;
  document.querySelectorAll("[data-quick-email][data-quick-password]").forEach((b) => {
    b.disabled = disabled;
  });
}

export async function performLogin(email, password) {
  const errEl = document.getElementById("loginError");
  errEl.classList.add("hidden");
  setLoginButtonsDisabled(true);

  try {
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      errEl.textContent = data.detail || "Đăng nhập thất bại.";
      errEl.classList.remove("hidden");
      return;
    }
    setSessionAuth(data.access_token, data.user);
    closeLoginModal();
    if (typeof onLoginSuccessCallback === "function") {
      await onLoginSuccessCallback();
    }
  } catch {
    errEl.textContent = "Không thể kết nối máy chủ xác thực.";
    errEl.classList.remove("hidden");
  } finally {
    setLoginButtonsDisabled(false);
  }
}

export function handleLoginSubmit(e) {
  e.preventDefault();
  const email = document.getElementById("loginEmail").value.trim();
  const password = document.getElementById("loginPassword").value;
  performLogin(email, password);
}

export function quickLogin(email, password) {
  document.getElementById("loginEmail").value = email;
  document.getElementById("loginPassword").value = password;
  performLogin(email, password);
}

export function logout() {
  clearSessionAuth();
  if (typeof onLogoutCallback === "function") onLogoutCallback();
  document.getElementById("glossaryModal")?.classList.add("hidden");
  document.getElementById("logsModal")?.classList.add("hidden");
  resetPipelineToIdle();
  hidePipelinePanel();
  openLoginModal("");
}

export async function initAuth() {
  const token = getToken();
  if (!token) {
    openLoginModal("");
    return;
  }
  try {
    const res = await authFetch("/api/auth/me");
    if (!res.ok) {
      if (res.status !== 401) {
        clearSessionAuth();
        openLoginModal("Không thể xác thực phiên làm việc. Vui lòng đăng nhập lại.");
      }
      return;
    }
    const user = await res.json().catch(() => null);
    if (!user) {
      clearSessionAuth();
      openLoginModal("Phản hồi xác thực không hợp lệ. Vui lòng đăng nhập lại.");
      return;
    }
    currentUser = user;
    localStorage.setItem(USER_KEY, JSON.stringify(user));
    renderUserSidebar();
    closeLoginModal();
  } catch {
    openLoginModal("");
  }
}
