/**
 * 首屏引导（经典脚本，在 <head> 同步加载）：
 * - 第一次绘制前应用语言、主题，并锁定壳层直到翻译完成；
 * - WM_BOOT.applyShell() 在页面末尾同步调用，翻译静态 HTML 后解除隐藏，
 *   避免英文界面先闪现中文、深色主题先闪现浅色。
 */
(function () {
    const LOCALE_KEY = 'wm.locale';
    const THEME_KEY = 'wm.theme';
    const ROUTE_META = {
        workbench: { title: 'page_workbench_title', desc: 'page_workbench_desc' },
        jobs: { title: 'page_jobs_title', desc: 'page_jobs_desc' },
        'job-detail': { title: 'page_job_detail_title', desc: 'page_job_detail_desc' },
        workers: { title: 'page_workers_title', desc: 'page_workers_desc' },
        monitor: { title: 'page_monitor_title', desc: 'page_monitor_desc' },
        stats: { title: 'stats', desc: 'stats_desc' },
        security: { title: 'security', desc: 'security_desc' },
        users: { title: 'page_users_title', desc: 'page_users_desc' },
        settings: { title: 'page_settings_title', desc: 'page_settings_desc' },
        account: { title: 'page_account_title', desc: 'page_account_desc' },
        login: { title: 'page_login_title', desc: 'page_login_desc' },
        register: { title: 'page_register_title', desc: 'page_register_desc' },
    };

    function readStorage(key) {
        try {
            return localStorage.getItem(key);
        } catch (_) {
            return null;
        }
    }

    function normalizeLocale(value) {
        return value === 'zh' || value === 'en' ? value : 'system';
    }

    function getLocalePreference() {
        return normalizeLocale(readStorage(LOCALE_KEY));
    }

    function resolveLocale() {
        const preference = getLocalePreference();
        if (preference !== 'system') return preference;
        return /^zh(-|$)/i.test(navigator.language || 'zh') ? 'zh' : 'en';
    }

    function resolveTheme() {
        const value = readStorage(THEME_KEY);
        if (value === 'light' || value === 'dark') return value;
        return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches
            ? 'dark'
            : 'light';
    }

    const locale = resolveLocale();
    const root = document.documentElement;
    root.lang = locale === 'zh' ? 'zh-CN' : 'en';
    root.setAttribute('data-theme', resolveTheme());
    root.classList.add('wm-shell-pending');

    function t(key, vars) {
        const all = globalThis.WM_STRINGS || {};
        const table = all[locale] || all.zh || {};
        const fallback = all.zh || {};
        let text = table[key] || fallback[key] || key;
        if (vars && typeof vars === 'object') {
            text = text.replace(/\{(\w+)\}/g, (_, name) => (
                vars[name] != null ? String(vars[name]) : ''
            ));
        }
        return text;
    }

    // 标签页标题也尽早确定，不等静态壳层翻译。
    document.title = t('app_title');

    function routeFromHash(hash) {
        const raw = String(hash || '').replace(/^#\/?/, '') || 'workbench';
        const segments = raw.split('?')[0].split('/').filter(Boolean);
        const name = segments[0] || 'workbench';
        if (name === 'jobs' && segments.length > 1) return 'job-detail';
        return name;
    }

    function applyShell() {
        try {
            document.title = t('app_title');
            document.querySelectorAll('[data-i18n]').forEach((node) => {
                const key = node.getAttribute('data-i18n');
                if (key) node.textContent = t(key);
            });
            document.querySelectorAll('[data-i18n-title]').forEach((node) => {
                const key = node.getAttribute('data-i18n-title');
                if (key) node.title = t(key);
            });
            document.querySelectorAll('[data-i18n-aria]').forEach((node) => {
                const key = node.getAttribute('data-i18n-aria');
                if (key) node.setAttribute('aria-label', t(key));
            });
            document.querySelectorAll('[data-i18n-content]').forEach((node) => {
                const key = node.getAttribute('data-i18n-content');
                if (key) node.setAttribute('content', t(key));
            });

            const pageTitle = document.getElementById('page-title');
            const pageDesc = document.getElementById('page-desc');
            if (pageTitle || pageDesc) {
                const meta = ROUTE_META[routeFromHash(location.hash)] || ROUTE_META.workbench;
                if (pageTitle) pageTitle.textContent = t(meta.title);
                if (pageDesc) pageDesc.textContent = t(meta.desc);
            }

            const langSelect = document.getElementById('locale');
            if (langSelect && langSelect.tagName === 'SELECT') {
                langSelect.value = getLocalePreference();
            }
        } finally {
            root.classList.remove('wm-shell-pending');
        }
    }

    window.WM_BOOT = {
        locale,
        t,
        localePreference: getLocalePreference,
        routeFromHash,
        routeMeta: ROUTE_META,
        applyShell,
    };
})();
