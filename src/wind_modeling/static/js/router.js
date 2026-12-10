/** 极简 hash 路由 + 全局状态。 */

export const store = {
    /** 指定建模机 id（提交必填） */
    workerId: '',
    /** 与所选建模机对应的 WC 版本（提交用） */
    version: '',
    versions: [],
    stats: null,
    workers: [],
    /** 当前身份：{ role, user_id, username, authenticated } */
    auth: { role: 'guest', user_id: null, username: null, authenticated: false },
};

export function isAdmin() {
    return store.auth?.role === 'admin';
}

export function isLoggedIn() {
    return Boolean(store.auth?.authenticated);
}

const routes = new Map();
let currentCleanup = null;
let onRouteChange = null;

export function registerRoute(name, factory) {
    routes.set(name, factory);
}

export function startRouter(container, { onChange } = {}) {
    onRouteChange = onChange;
    const render = () => {
        const hash = location.hash.replace(/^#\/?/, '') || 'workbench';
        const pathOnly = hash.split('?')[0];
        const segments = pathOnly.split('/').filter(Boolean);
        let [name, ...params] = segments;
        // #/jobs/<id> → 任务详情；#/jobs → 列表
        if (name === 'jobs' && params.length) name = 'job-detail';
        const factory = routes.get(name) || routes.get('workbench');

        if (typeof currentCleanup === 'function') {
            try {
                currentCleanup();
            } catch (error) {
                console.warn('页面清理失败', error);
            }
        }
        container.replaceChildren();
        currentCleanup = null;

        const cleanup = factory(container, params) || null;
        if (typeof cleanup === 'function') currentCleanup = cleanup;
        onRouteChange?.(name, params);
    };

    window.addEventListener('hashchange', render);
    if (!location.hash) location.hash = '#/workbench';
    render();
}

export function navigate(path) {
    if (location.hash === `#/${path}`) return;
    location.hash = `#/${path}`;
}