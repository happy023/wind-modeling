/** UI 基础件：DOM 助手、格式化、Toast、Modal、状态徽标。 */

export function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    Object.entries(attrs).forEach(([key, value]) => {
        if (value === null || value === undefined || value === false) return;
        if (key === 'class') node.className = value;
        else if (key === 'text') node.textContent = value;
        else if (key === 'html') node.innerHTML = value;
        else if (key === 'dataset') Object.assign(node.dataset, value);
        else if (key.startsWith('on') && typeof value === 'function') {
            node.addEventListener(key.slice(2).toLowerCase(), value);
        } else node.setAttribute(key, value);
    });
    const list = Array.isArray(children) ? children : [children];
    // 展平一层：调用方常写 [...badges, actionsFor()]，actionsFor 再返回数组
    list.flat().forEach((child) => {
        if (child === null || child === undefined || child === false) return;
        node.append(child.nodeType ? child : document.createTextNode(String(child)));
    });
    return node;
}

export const $ = (selector, scope = document) => scope.querySelector(selector);
export const $$ = (selector, scope = document) => Array.from(scope.querySelectorAll(selector));

export function clear(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
    return node;
}

export function escapeHtml(text) {
    return String(text ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

// ── 格式化 ────────────────────────────────────────────────────────
export function formatBytes(bytes) {
    const value = Number(bytes) || 0;
    if (value < 1024) return `${value} B`;
    const units = ['KB', 'MB', 'GB', 'TB'];
    let index = -1;
    let size = value;
    do {
        size /= 1024;
        index += 1;
    } while (size >= 1024 && index < units.length - 1);
    return `${size.toFixed(size >= 10 ? 0 : 1)} ${units[index]}`;
}

export function formatDuration(seconds) {
    const total = Math.max(0, Math.round(Number(seconds) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const pad = (n) => String(n).padStart(2, '0');
    return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

export function formatTime(iso, { withDate = true } = {}) {
    if (!iso) return '—';
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '—';
    const pad = (n) => String(n).padStart(2, '0');
    const clock = `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
    if (!withDate) return clock;
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${clock}`;
}

export function relativeTime(iso) {
    if (!iso) return '—';
    const then = new Date(iso).getTime();
    if (Number.isNaN(then)) return '—';
    const diff = Date.now() - then;
    if (diff < 60000) return '刚刚';
    if (diff < 3600000) return `${Math.floor(diff / 60000)} 分钟前`;
    if (diff < 86400000) return `${Math.floor(diff / 3600000)} 小时前`;
    return `${Math.floor(diff / 86400000)} 天前`;
}

export const JOB_STATUS = {
    draft: { label: '草稿', tone: 'muted' },
    queued: { label: '排队中', tone: 'info' },
    dispatching: { label: '调度中', tone: 'info' },
    running: { label: '执行中', tone: 'primary' },
    canceling: { label: '取消中', tone: 'warning' },
    canceled: { label: '已取消', tone: 'muted' },
    succeeded: { label: '已完成', tone: 'success' },
    failed: { label: '失败', tone: 'danger' },
    lost: { label: '失联', tone: 'warning' },
};

export const STEP_SEQUENCE = ['prepare', 'upload', 'generate', 'collect'];
export const STEP_LABEL = {
    pending: '待开始',
    prepare: '准备目录',
    upload: '上传模型',
    generate: '生成代码',
    collect: '收集结果',
    done: '已完成',
};

export function statusBadge(status) {
    const meta = JOB_STATUS[status] || { label: status, tone: 'muted' };
    return el('span', { class: `badge badge-dot badge-${meta.tone}`, text: meta.label });
}

export function versionBadge(version, label) {
    return el('span', {
        class: `badge badge-${version ? 'primary' : ''}`,
        text: label || version || '自动',
        title: version ? `Windchill ${version}` : '未指定版本：由调度器自动选择',
    });
}

/** 四步流水线可视化。 */
export function stepBar(step, status) {
    const finished = status === 'succeeded' || step === 'done';
    const failed = status === 'failed' || status === 'lost';
    const activeIndex = finished ? STEP_SEQUENCE.length : Math.max(0, STEP_SEQUENCE.indexOf(step));

    const nodes = STEP_SEQUENCE.map((name, index) => {
        let cls = 'step';
        if (index < activeIndex || finished) cls += ' done';
        else if (index === activeIndex) cls += failed ? ' failed' : ' active';
        return el('span', { class: cls, text: STEP_LABEL[name] || name });
    });

    return el('div', { class: 'steps' }, nodes);
}

export function emptyState(text, glyph = '◍') {
    return el('div', { class: 'empty' }, [
        el('span', { class: 'glyph', text: glyph }),
        el('div', { text }),
    ]);
}

// ── Toast ─────────────────────────────────────────────────────────
const TOAST_ICONS = { success: '✓', error: '✕', warning: '!', info: 'i' };

export function toast(message, tone = 'info', timeout = 4200) {
    const stack = document.getElementById('toasts');
    if (!stack) return;
    const node = el('div', { class: `toast ${tone}` }, [
        el('span', { class: 'badge badge-dot', text: TOAST_ICONS[tone] || 'i' }),
        el('span', { text: message }),
        el('button', { class: 'close', text: '✕', onclick: () => node.remove() }),
    ]);
    stack.append(node);
    if (timeout > 0) setTimeout(() => node.remove(), timeout);
}

// ── Modal ─────────────────────────────────────────────────────────
export function confirmDialog({ title, message, confirmText = '确定', danger = false }) {
    return new Promise((resolve) => {
        const root = document.getElementById('modal-root');
        clear(root);
        root.hidden = false;

        const close = (value) => {
            root.hidden = true;
            clear(root);
            resolve(value);
        };

        root.append(
            el('div', { class: 'modal' }, [
                el('div', { class: 'modal-body' }, [
                    el('h3', { text: title }),
                    el('p', { class: 'muted', text: message }),
                ]),
                el('div', { class: 'modal-foot' }, [
                    el('button', { class: 'btn btn-ghost', text: '取消', onclick: () => close(false) }),
                    el('button', {
                        class: `btn ${danger ? 'btn-danger' : 'btn-primary'}`,
                        text: confirmText,
                        onclick: () => close(true),
                    }),
                ]),
            ]),
        );
        root.onclick = (event) => {
            if (event.target === root) close(false);
        };
    });
}

export function showContactDialog({ email = '', gitee = '' } = {}) {
    const root = document.getElementById('modal-root');
    clear(root);
    root.hidden = false;
    const close = () => {
        root.hidden = true;
        clear(root);
    };
    const rows = [];
    if (email) {
        rows.push(el('div', { class: 'contact-row' }, [
            el('div', { class: 'faint', text: '邮箱' }),
            el('div', { class: 'code-box', text: email }),
            el('button', {
                class: 'btn btn-ghost btn-sm',
                type: 'button',
                text: '复制',
                onclick: async () => {
                    try {
                        await navigator.clipboard.writeText(email);
                        toast('已复制邮箱', 'success');
                    } catch {
                        toast('复制失败，请手动选择', 'warning');
                    }
                },
            }),
        ]));
    }
    if (gitee && /^https?:\/\//i.test(gitee)) {
        rows.push(el('div', { class: 'contact-row' }, [
            el('div', { class: 'faint', text: 'Gitee' }),
            el('a', {
                class: 'code-box contact-link',
                href: gitee,
                target: '_blank',
                rel: 'noreferrer',
                text: gitee,
            }),
            el('button', {
                class: 'btn btn-ghost btn-sm',
                type: 'button',
                text: '复制',
                onclick: async () => {
                    try {
                        await navigator.clipboard.writeText(gitee);
                        toast('已复制链接', 'success');
                    } catch {
                        toast('复制失败，请手动选择', 'warning');
                    }
                },
            }),
        ]));
    }
    if (!rows.length) {
        rows.push(el('p', { class: 'muted', text: '暂未配置联系方式' }));
    }
    root.append(
        el('div', { class: 'modal compact' }, [
            el('div', { class: 'modal-body' }, [
                el('h3', { text: '联系管理员' }),
                ...rows,
            ]),
            el('div', { class: 'modal-foot' }, [
                el('button', { class: 'btn btn-primary', text: '关闭', onclick: close }),
            ]),
        ]),
    );
    root.onclick = (event) => {
        if (event.target === root) close();
    };
}

export function showCodeDialog(title, code, hint, { once = true } = {}) {
    const root = document.getElementById('modal-root');
    clear(root);
    root.hidden = false;
    const close = () => {
        root.hidden = true;
        clear(root);
    };
    root.append(
        el('div', { class: once ? 'modal' : 'modal compact' }, [
            el('div', { class: 'modal-body' }, [
                el('h3', { text: title }),
                hint ? el('p', { class: 'muted', text: hint }) : null,
                el('div', { class: 'code-box', text: code }),
                once ? el('p', { class: 'faint', text: '关闭后不再展示，请立即复制保存。' }) : null,
            ]),
            el('div', { class: 'modal-foot' }, [
                el('button', {
                    class: 'btn btn-ghost',
                    text: '复制',
                    onclick: async () => {
                        try {
                            await navigator.clipboard.writeText(code);
                            toast('已复制到剪贴板', 'success');
                        } catch {
                            toast('复制失败，请手动选择文本', 'warning');
                        }
                    },
                }),
                el('button', { class: 'btn btn-primary', text: once ? '我已保存' : '关闭', onclick: close }),
            ]),
        ]),
    );
    root.onclick = (event) => {
        if (event.target === root) close();
    };
}