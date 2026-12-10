/** 本机偏好：语言 / 主题（localStorage，不入库）。 */

const LOCALE_KEY = 'wm.locale';
const THEME_KEY = 'wm.theme';

const STRINGS = {
    zh: {
        settings: '设置',
        users: '用户',
        invite: '邀请',
        monitor: '监控',
        guest: '游客',
        admin_suffix: '（管理员）',
        login: '登录',
        logout: '退出',
        profile: '个人资料',
        display_name: '显示名',
        email: '邮箱',
        username: '用户名',
        save: '保存',
        saved: '已保存',
        change_password: '修改密码',
        old_password: '当前密码',
        new_password: '新密码',
        confirm_password: '确认新密码',
        password_mismatch: '两次新密码不一致',
        password_changed: '密码已修改',
        preferences: '界面偏好',
        language: '语言',
        theme: '主题',
        theme_light: '浅色',
        theme_dark: '深色',
        theme_system: '跟随系统',
        user_mgmt: '用户管理',
        role: '角色',
        status: '状态',
        created_at: '创建时间',
        actions: '操作',
        enabled: '正常',
        disabled: '已禁用',
        disable: '禁用',
        enable: '启用',
        make_admin: '设为管理员',
        make_user: '设为普通用户',
        reset_password: '重置密码',
        edit: '编辑资料',
        need_login: '请先登录',
        admin_only: '仅管理员可见',
    },
    en: {
        settings: 'Settings',
        users: 'Users',
        invite: 'Invites',
        monitor: 'Monitor',
        guest: 'Guest',
        admin_suffix: ' (admin)',
        login: 'Sign in',
        logout: 'Sign out',
        profile: 'Profile',
        display_name: 'Display name',
        email: 'Email',
        username: 'Username',
        save: 'Save',
        saved: 'Saved',
        change_password: 'Change password',
        old_password: 'Current password',
        new_password: 'New password',
        confirm_password: 'Confirm new password',
        password_mismatch: 'Passwords do not match',
        password_changed: 'Password updated',
        preferences: 'Preferences',
        language: 'Language',
        theme: 'Theme',
        theme_light: 'Light',
        theme_dark: 'Dark',
        theme_system: 'System',
        user_mgmt: 'User management',
        role: 'Role',
        status: 'Status',
        created_at: 'Created',
        actions: 'Actions',
        enabled: 'Active',
        disabled: 'Disabled',
        disable: 'Disable',
        enable: 'Enable',
        make_admin: 'Make admin',
        make_user: 'Make user',
        reset_password: 'Reset password',
        edit: 'Edit profile',
        need_login: 'Please sign in',
        admin_only: 'Admins only',
    },
};

export function getLocale() {
    const v = localStorage.getItem(LOCALE_KEY);
    return v === 'en' ? 'en' : 'zh';
}

export function setLocale(locale) {
    localStorage.setItem(LOCALE_KEY, locale === 'en' ? 'en' : 'zh');
    document.documentElement.lang = getLocale() === 'en' ? 'en' : 'zh-CN';
    document.dispatchEvent(new CustomEvent('wm-prefs'));
}

export function t(key) {
    const table = STRINGS[getLocale()] || STRINGS.zh;
    return table[key] || STRINGS.zh[key] || key;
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
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = () => {
        if (getTheme() === 'system') applyTheme();
    };
    if (mq.addEventListener) mq.addEventListener('change', onChange);
    else if (mq.addListener) mq.addListener(onChange);
}
