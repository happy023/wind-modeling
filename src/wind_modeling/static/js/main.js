/** 应用引导：加载建模机列表、注册路由、维护顶栏与连接状态。 */

import api from "./api.js";
import {
  store,
  registerRoute,
  startRouter,
  isAdmin,
  isLoggedIn,
} from "./router.js";
import { Pulse } from "./ws.js";
import { toast, showContactDialog } from "./ui.js";
import { initPrefs, t, getLocalePreference, setLocale, getTheme, setTheme } from "./prefs.js";
import { renderWorkbench } from "./pages/workbench.js";
import { renderJobs } from "./pages/jobs.js";
import { renderJobDetail } from "./pages/jobDetail.js";
import { renderWorkers } from "./pages/workers.js";
import { renderMonitor } from "./pages/monitor.js";
import { renderLogin, renderRegister, renderAccount } from "./pages/login.js";
import { renderSettings } from "./pages/settings.js";
import { renderSecurity, renderStats } from "./pages/console.js";
import { renderUsers } from "./pages/users.js";

function pageMeta(key) {
  const map = {
    workbench: { title: "page_workbench_title", desc: "page_workbench_desc" },
    jobs: { title: "page_jobs_title", desc: "page_jobs_desc" },
    workers: { title: "page_workers_title", desc: "page_workers_desc" },
    monitor: { title: "page_monitor_title", desc: "page_monitor_desc" },
    stats: { title: "stats", desc: "stats_desc" },
    security: { title: "security", desc: "security_desc" },
    users: { title: "page_users_title", desc: "page_users_desc" },
    settings: { title: "page_settings_title", desc: "page_settings_desc" },
    account: { title: "page_account_title", desc: "page_account_desc" },
    login: { title: "page_login_title", desc: "page_login_desc" },
    register: { title: "page_register_title", desc: "page_register_desc" },
  };
  const keys = map[key] || map.workbench;
  return { title: t(keys.title), desc: t(keys.desc) };
}

registerRoute("workbench", renderWorkbench);
registerRoute("jobs", renderJobs);
registerRoute("job-detail", renderJobDetail);
registerRoute("monitor", renderMonitor);
registerRoute("workers", renderWorkers);
registerRoute("login", renderLogin);
registerRoute("register", renderRegister);
registerRoute("account", renderAccount);
registerRoute("settings", renderSettings);
registerRoute("users", renderUsers);
registerRoute("stats", renderStats);
registerRoute("security", renderSecurity);

initPrefs();

async function boot() {
  const view = document.getElementById("view");
  const navItems = Array.from(document.querySelectorAll(".nav-item"));
  const pageTitle = document.getElementById("page-title");
  const pageDesc = document.getElementById("page-desc");
  const connStatus = document.getElementById("conn-status");
  const versionMeta = document.getElementById("version-meta");
  const jobBadge = document.getElementById("nav-job-badge");
  const navMonitor = document.getElementById("nav-monitor");
  const navUsers = document.getElementById("nav-users");
  const navSettings = document.getElementById("nav-settings");
  const navAccount = document.getElementById("nav-account");
  const authLabel = document.getElementById("auth-label");
  const authLogin = document.getElementById("auth-login");
  const authLogout = document.getElementById("auth-logout");

  function applyLangSwitch() {
    const locale = getLocalePreference();
    document.querySelectorAll("#lang-switch .lang-btn").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.locale === locale));
    });
  }

  function applyThemeSwitch() {
    const theme = getTheme();
    document.querySelectorAll("#theme-switch .lang-btn").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.theme === theme));
    });
  }

  function applyNavI18n() {
    document.querySelectorAll("[data-i18n]").forEach((node) => {
      const key = node.getAttribute("data-i18n");
      if (key) node.textContent = t(key);
    });
    document.querySelectorAll("[data-i18n-title]").forEach((node) => {
      const key = node.getAttribute("data-i18n-title");
      if (key) node.title = t(key);
    });
    document.querySelectorAll("[data-i18n-aria]").forEach((node) => {
      const key = node.getAttribute("data-i18n-aria");
      if (key) node.setAttribute("aria-label", t(key));
    });
    authLogin.textContent = t("login");
    authLogout.textContent = t("logout");
    applyLangSwitch();
    applyThemeSwitch();
  }

  function applyAuthChrome() {
    const admin = isAdmin();
    const logged = isLoggedIn();
    navMonitor.hidden = !admin;
    navUsers.hidden = !admin;
    document.getElementById("nav-security").hidden = !admin;
    document.getElementById("nav-stats").hidden = !admin;
    navSettings.hidden = !logged;
    navAccount.hidden = !logged;
    const openapiLink = document.getElementById("link-openapi");
    if (openapiLink) openapiLink.hidden = !admin;
    applyNavI18n();
    if (logged) {
      const name = store.auth.display_name || store.auth.username;
      authLabel.textContent = name + (admin ? t("admin_suffix") : "");
      authLabel.style.cursor = "pointer";
      authLabel.onclick = () => {
        location.hash = "#/settings";
      };
      authLogin.hidden = true;
      authLogout.hidden = false;
    } else {
      authLabel.textContent = t("guest");
      authLabel.style.cursor = "";
      authLabel.onclick = null;
      authLogin.hidden = false;
      authLogout.hidden = true;
    }
  }

  function onRoute(name) {
    const key = name === "job-detail" ? "jobs" : name;
    // 身份已在 startRouter 前加载完；未授权才改 hash（刷新会保留原 hash）
    if (["monitor", "users", "security", "stats"].includes(key) && !isAdmin()) {
      location.hash = "#/workbench";
      toast(t("admin_only"), "error");
      return;
    }
    if ((key === "account" || key === "settings") && !isLoggedIn()) {
      location.hash = "#/login";
      return;
    }
    if (name === "job-detail") {
      pageTitle.textContent = t("page_job_detail_title");
      pageDesc.textContent = t("page_job_detail_desc");
    } else {
      const meta = pageMeta(key);
      pageTitle.textContent = meta.title;
      pageDesc.textContent = meta.desc;
    }
    navItems.forEach((item) =>
      item.classList.toggle("active", item.dataset.route === key),
    );
  }

  const sidebar = document.getElementById("sidebar");
  document.getElementById("menu-toggle").addEventListener("click", () => {
    sidebar.classList.toggle("open");
  });

  async function loadAuth() {
    try {
      store.auth = await api.me();
    } catch {
      store.auth = {
        role: "guest",
        user_id: null,
        username: null,
        authenticated: false,
      };
    }
    applyAuthChrome();
    document.dispatchEvent(new CustomEvent("wm-machines"));
  }

  async function loadMachines() {
    try {
      const [workers, versions, info] = await Promise.all([
        api.workers(),
        api.versions().catch(() => []),
        api.systemInfo().catch(() => null),
      ]);
      store.workers = workers || [];
      store.versions = versions || [];
      document.dispatchEvent(new CustomEvent("wm-machines"));

      if (info) {
        versionMeta.textContent = `v${info.version} · ${info.database.startsWith("sqlite") ? "SQLite" : info.database.split("+")[0]}`;
        document.getElementById("footer-left").textContent = t("footer_left", {
          version: info.version,
          data_dir: info.data_dir,
        });
      }
    } catch (error) {
      console.warn("loadMachines failed", error);
    }
  }

  new Pulse((online) => {
    connStatus.hidden = online;
  }).start();

  async function refreshBadge() {
    try {
      const stats = await api.stats();
      const active = stats.active || 0;
      jobBadge.textContent = String(active);
      jobBadge.hidden = active === 0;
    } catch {
      /* 静默 */
    }
  }

  const preferences = document.querySelector(".preferences");
  document.addEventListener("click", (event) => {
    if (!preferences.contains(event.target)) preferences.open = false;
  });
  preferences.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      preferences.open = false;
      preferences.querySelector("summary").focus();
    }
  });

  document.getElementById("theme-switch")?.addEventListener("click", (event) => {
    const btn = event.target.closest(".lang-btn");
    if (!btn?.dataset.theme) return;
    if (btn.dataset.theme === getTheme()) return;
    setTheme(btn.dataset.theme);
    applyThemeSwitch();
  });
  document.getElementById("lang-switch")?.addEventListener("click", (event) => {
    const btn = event.target.closest(".lang-btn");
    if (!btn) return;
    const next = btn.dataset.locale;
    if (next === getLocalePreference()) return;
    setLocale(next);
    location.reload();
  });
  document.getElementById("refresh-btn").addEventListener("click", () => {
    location.reload();
  });
  document.getElementById("contact-admin").addEventListener("click", async () => {
    try {
      const contact = await api.contact();
      showContactDialog({
        email: contact.contact_email || "",
        gitee: contact.gitee_url || "",
      });
    } catch (error) {
      toast(error.message || t("contact_load_failed"), "error");
    }
  });
  authLogout.addEventListener("click", async () => {
    try {
      await api.logout();
    } catch {
      /* ignore */
    }
    await loadAuth();
    location.hash = "#/workbench";
    toast(t("logged_out"), "info");
  });
  document.addEventListener("wm-auth", async () => {
    await loadAuth();
  });
  document.addEventListener("wm-prefs", () => applyThemeSwitch());

  applyNavI18n();

  // 先确认身份，再挂路由——否则刷新 #/account / #/monitor 会被当成游客踢走
  await loadAuth();
  startRouter(view, { onChange: onRoute });
  loadMachines();
  refreshBadge();
  setInterval(refreshBadge, 5000);
  setInterval(loadMachines, 20000);
}

boot();
