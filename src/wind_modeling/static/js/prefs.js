/** 本机偏好：语言 / 主题（localStorage，不入库）。 */

import './i18n-messages.js';

const LOCALE_KEY = 'wm.locale';
const THEME_KEY = 'wm.theme';

const STRINGS = globalThis.WM_STRINGS || { zh: {}, en: {} };

// 仅翻译平台默认名称，保留自定义名称和服务端标识。
export function cloudToolkitVersion(label) {
    const match = /^云端\s*(?:WC|Windchill)\s*(\d+(?:\.\d+)*)\s*(?:离线建模机|建模工具包)$/i.exec(label || '');
    return match?.[1];
}

export function workerDisplayName(label) {
    const version = cloudToolkitVersion(label);
    return version ? t('cloud_worker_name', { version }) : label;
}

function normalizeLocale(value) {
    return value === 'zh' || value === 'en' ? value : 'system';
}

export function getLocalePreference() {
    return normalizeLocale(localStorage.getItem(LOCALE_KEY));
}

export function getLocale() {
    const preference = getLocalePreference();
    if (preference !== 'system') return preference;
    return /^zh(-|$)/i.test(navigator.language || 'zh') ? 'zh' : 'en';
}

export function setLocale(locale) {
    localStorage.setItem(LOCALE_KEY, normalizeLocale(locale));
    document.documentElement.lang = getLocale() === 'en' ? 'en' : 'zh-CN';
    document.dispatchEvent(new CustomEvent('wm-prefs'));
}

/** @param {string} key @param {Record<string, string|number>=} vars */
export function t(key, vars) {
    const table = STRINGS[getLocale()] || STRINGS.zh;
    let text = table[key] || STRINGS.zh[key] || key;
    if (vars && typeof vars === 'object') {
        text = text.replace(/\{(\w+)\}/g, (_, name) => (
            vars[name] != null ? String(vars[name]) : ''
        ));
    }
    return text;
}

export function getTheme() {
    const v = localStorage.getItem(THEME_KEY);
    return v === 'light' || v === 'dark' || v === 'system' ? v : 'system';
}

export function setTheme(theme) {
    const next = theme === 'light' || theme === 'dark' ? theme : 'system';
    localStorage.setItem(THEME_KEY, next);
    applyTheme();
    document.dispatchEvent(new CustomEvent('wm-prefs'));
}

function resolvedTheme() {
    const pref = getTheme();
    if (pref === 'light' || pref === 'dark') return pref;
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

export function applyTheme() {
    document.documentElement.setAttribute('data-theme', resolvedTheme());
}

export function initPrefs() {
    applyTheme();
    document.documentElement.lang = getLocale() === 'en' ? 'en' : 'zh-CN';
    document.title = t('app_title');
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = () => {
        if (getTheme() === 'system') applyTheme();
    };
    if (mq.addEventListener) mq.addEventListener('change', onChange);
    else if (mq.addListener) mq.addListener(onChange);
}
