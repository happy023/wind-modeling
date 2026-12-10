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
import { initPrefs, t } from "./prefs.js";
import { renderWorkbench } from "./pages/workbench.js";
import { renderJobs } from "./pages/jobs.js";
import { renderJobDetail } from "./pages/jobDetail.js";
import { renderWorkers } from "./pages/workers.js";
import { renderMonitor } from "./pages/monitor.js";
import { renderLogin, renderRegister, renderAccount } from "./pages/login.js";
import { renderSettings } from "./pages/settings.js";
import { renderUsers } from "./pages/users.js";

const PAGE_META = {
  workbench: { title: "工作台", desc: "选择建模机，上传模型源码即可拉模" },
  jobs: { title: "任务", desc: "可见范围内的建模任务" },
  workers: { title: "建模机", desc: "Hub 直连与自建 Agent 节点" },
  monitor: { title: "监控", desc: "队列水位、版本分布与节点负载" },
  users: { title: "用户", desc: "管理员：禁用登录、改角色、重置密码" },
  settings: { title: "设置", desc: "个人资料、密码与界面偏好" },
  account: { title: "邀请", desc: "生成邀请链接，邀请他人注册" },
  login: { title: "登录", desc: "登录后任务仅自己可见，排队优先" },
  register: { title: "注册", desc: "使用邀请码创建账号" },
};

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

  function applyNavI18n() {
    document.querySelectorAll("[data-i18n]").forEach((node) => {
      const key = node.getAttribute("data-i18n");
      if (key) node.textContent = t(key);
    });
    authLogin.textContent = t("login");
    authLogout.textContent = t("logout");
  }

  function applyAuthChrome() {
    const admin = isAdmin();
    const logged = isLoggedIn();
    navMonitor.hidden = !admin;
    navUsers.hidden = !admin;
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
    if ((key === "monitor" || key === "users") && !isAdmin()) {
      location.hash = "#/workbench";
      toast(t("admin_only"), "error");
      return;
    }
    if ((key === "account" || key === "settings") && !isLoggedIn()) {
      location.hash = "#/login";
      return;
    }
    const meta = PAGE_META[key] || PAGE_META.workbench;
    const isDetail = name === "job-detail";
    pageTitle.textContent = isDetail
      ? "任务详情"
      : key === "settings"
        ? t("settings")
        : key === "users"
          ? t("users")
          : meta.title;
    pageDesc.textContent = isDetail
      ? "实时日志、排队位置与结果下载"
      : meta.desc;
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
        document.getElementById("footer-left").textContent =
          `Windchill 拉模在线建模平台 v${info.version} · 数据目录 ${info.data_dir}`;
      }
    } catch (error) {
      console.warn("加载建模机列表失败", error);
    }
  }

  function setConn(online) {
    connStatus.classList.toggle("online", online);
    connStatus.classList.toggle("offline", !online);
    connStatus.querySelector(".text").textContent = online
      ? "平台已连接"
      : "连接中断，重试中…";
  }
  document.addEventListener("wm-socket", (event) =>
    setConn(event.detail.online),
  );
  new Pulse(setConn).start();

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
      toast(error.message || "无法加载联系信息", "error");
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
    toast("已退出", "info");
  });
  document.addEventListener("wm-auth", async () => {
    await loadAuth();
  });

  // 先确认身份，再挂路由——否则刷新 #/account / #/monitor 会被当成游客踢走
  await loadAuth();
  startRouter(view, { onChange: onRoute });
  loadMachines();
  refreshBadge();
  setInterval(refreshBadge, 5000);
  setInterval(loadMachines, 20000);
}

boot();
