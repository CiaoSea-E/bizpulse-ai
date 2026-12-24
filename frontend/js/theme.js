import { updateAllChartsTheme } from "./charts.js?v=2.3";
import { THEME_KEY } from "./config.js?v=2.3";
import { refreshIcons } from "./utils.js?v=2.3";

export function getCurrentTheme() {
  return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
}

export function applyTheme(theme) {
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

export function toggleTheme() {
  applyTheme(getCurrentTheme() === "dark" ? "light" : "dark");
}
