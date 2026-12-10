/** 建模机管理：列表、能力编辑、启停、自建 Agent 接入。 */

import api from '../api.js';
import { store, isAdmin } from '../router.js';
import {
    el, clear, toast, relativeTime, confirmDialog, formatTime, emptyState, showCodeDialog,
} from '../ui.js';

const STATUS_META = {
    online: { label: '在线', tone: 'success' },
    busy: { label: '忙碌', tone: 'primary' },
    offline: { label: '离线', tone: 'muted' },
    disabled: { label: '已停用', tone: 'muted' },
};

const CODE_STATE = {
    active: { label: '可用', tone: 'success' },
    used: { label: '已使用', tone: 'muted' },
    expired: { label: '已过期', tone: 'muted' },
    revoked: { label: '已吊销', tone: 'danger' },
};

/** 接入表单预置：选版本后填节点名 / WT_HOME 推荐值。 */
const WC_PRESETS = [
    { version: '10.2', name: 'WC10.2', wt_home: '/ptc/Windchill_10.2/Windchill' },
    { version: '11.0', name: 'WC11', wt_home: '/ptc/Windchill_11.0/Windchill' },
    { version: '11.1', name: 'WC11.1', wt_home: '/ptc/Windchill_11.1/Windchill' },
    { version: '12.0', name: 'WC12', wt_home: '/ptc/Windchill_12.0/Windchill' },
    { version: '12.1', name: 'WC12.1', wt_home: '/ptc/Windchill_12.1/Windchill' },
    { version: '13.0', name: 'WC13', wt_home: '/ptc/Windchill_13.0/Windchill' },
];

function hubWsUrl() {
    return `${location.origin}`.replace(/^http/, 'ws') + '/api/v1/agent/ws';
}

function downloadBlob(filename, blob) {
    const url = URL.createObjectURL(blob);
    const link = el('a', { href: url, download: filename });
    document.body.append(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
}

export function renderWorkers(container) {
    // 闭包持有渲染节点：不再全局 getElementById，防止跨页迟到响应写错表格
    const hint = el('span', { class: 'sub', id: 'workers-hint', text: '' });
    const tableWrap = el('div', { id: 'workers-table' });
    const tableHost = el('div', { class: 'card' }, [
        el('div', { class: 'card-head' }, [
            el('h2', { text: '建模机' }),
            el('span', { class: 'spacer' }),
            hint,
        ]),
        el('div', { class: 'table-wrap' }, [tableWrap]),
    ]);
    let loadSeq = 0;
    let aborted = false;

    const admin = isAdmin();
    const infoCard = el('div', { class: 'card' }, [
        el('div', { class: 'card-head' }, [el('h3', { text: '接入建模机（Agent）' })]),
        el('div', { class: 'card-body' }, [
            el('p', { class: 'muted', text: '建模机在内网 / NAT 里，或不愿把 SSH 密码交给平台时，用 Agent：主动连平台，凭据不出本机。Windows 下预置 zip；Linux/Mac 下源码自编译。' }),
            admin
                ? el('div', { class: 'row row-wrap', style: 'margin-bottom:12px' }, [
                    el('button', { class: 'btn btn-primary btn-sm', text: '生成注册码', onclick: () => createCodeDialog() }),
                    el('button', {
                        class: 'btn btn-ghost btn-sm',
                        text: '接入 Agent',
                        onclick: () => showGuideDialog(),
                    }),
                ])
                : el('p', { class: 'faint', text: 'Agent 注册码仅管理员可生成；已有码可在本机用接入包连接。' }),
            el('div', { id: 'codes-body' }),
        ]),
    ]);

    const cleanupCard = admin
        ? el('div', { class: 'card' }, [
            el('div', { class: 'card-head' }, [
                el('h3', { text: '远程包清理' }),
                el('span', { class: 'spacer' }),
                el('button', {
                    id: 'cleanup-save-btn',
                    class: 'btn btn-ghost btn-sm',
                    text: '保存名单',
                    onclick: () => saveCleanupPrefixes(),
                }),
                el('button', {
                    id: 'cleanup-run-btn',
                    class: 'btn btn-danger btn-sm',
                    text: '立即清理',
                    onclick: () => runCleanupPackages(),
                }),
            ]),
            el('div', { class: 'card-body', style: 'display:grid;gap:10px' }, [
                el('p', {
                    class: 'muted',
                    text: '任务结束会自动清理「本次类文件」+ 下方前缀包目录。立即清理会对所有在线空闲建模机执行；忙碌节点会跳过。仅删除 WT_HOME 下 src / src_gen / codebase / db/sql3 中匹配前缀的目录。',
                }),
                el('label', { class: 'field' }, [
                    el('span', { class: 'field-label', text: '包路径前缀（每行一条，如 ext、com/example）' }),
                    el('textarea', {
                        id: 'cleanup-prefixes-input',
                        class: 'input',
                        rows: 4,
                        style: 'max-width:42rem;font-family:var(--mono,monospace)',
                        placeholder: 'ext\ncom/example',
                    }),
                ]),
                el('div', { id: 'cleanup-prefixes-hint', class: 'faint' }),
                el('div', { id: 'cleanup-status', hidden: true }),
            ]),
        ])
        : null;

    container.append(
        el('div', { class: 'grid', style: 'gap:16px' }, [
            tableHost,
            cleanupCard,
            infoCard,
        ].filter(Boolean)),
    );

    if (admin) {
        loadCleanupPrefixes();
    }

    // ---- 远程包清理 -----------------------------------------------
    async function loadCleanupPrefixes() {
        const input = document.getElementById('cleanup-prefixes-input');
        const hint = document.getElementById('cleanup-prefixes-hint');
        if (!input) return;
        try {
            const data = await api.cleanupPrefixes();
            input.value = (data.prefixes || []).join('\n');
            if (hint) hint.textContent = `当前 ${ (data.prefixes || []).length } 条`;
        } catch (error) {
            toast(error.message || '加载清理名单失败', 'error');
        }
    }

    function setCleanupBusy(busy) {
        const runBtn = document.getElementById('cleanup-run-btn');
        const saveBtn = document.getElementById('cleanup-save-btn');
        const input = document.getElementById('cleanup-prefixes-input');
        if (runBtn) {
            runBtn.disabled = busy;
            runBtn.textContent = busy ? '清理中…' : '立即清理';
        }
        if (saveBtn) saveBtn.disabled = busy;
        if (input) input.disabled = busy;
    }

    function showCleanupStatus(tone, title, detailNodes = []) {
        const host = document.getElementById('cleanup-status');
        if (!host) return;
        host.hidden = false;
        clear(host);
        host.append(
            el('div', { class: `banner ${tone}` }, [
                el('div', { style: 'font-weight:600', text: title }),
                detailNodes.length
                    ? el('div', {
                        style: 'margin-top:8px;display:grid;gap:4px;font-size:13px',
                    }, detailNodes)
                    : null,
            ]),
        );
    }

    async function saveCleanupPrefixes() {
        const input = document.getElementById('cleanup-prefixes-input');
        if (!input) return;
        const prefixes = input.value
            .split(/\r?\n/)
            .map((line) => line.trim())
            .filter(Boolean);
        const saveBtn = document.getElementById('cleanup-save-btn');
        if (saveBtn) {
            saveBtn.disabled = true;
            saveBtn.textContent = '保存中…';
        }
        try {
            const data = await api.updateCleanupPrefixes(prefixes);
            input.value = (data.prefixes || []).join('\n');
            toast('清理名单已保存', 'success');
            showCleanupStatus('info', `名单已保存（${(data.prefixes || []).length} 条）`);
            loadCleanupPrefixes();
        } catch (error) {
            toast(error.message || '保存失败', 'error');
            showCleanupStatus('danger', `保存失败：${error.message || '未知错误'}`);
        } finally {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.textContent = '保存名单';
            }
        }
    }

    async function runCleanupPackages() {
        const input = document.getElementById('cleanup-prefixes-input');
        const prefixes = (input?.value || '')
            .split(/\r?\n/)
            .map((line) => line.trim())
            .filter(Boolean);
        const ok = await confirmDialog({
            title: '立即清理远程包目录？',
            message:
                `将在所有在线空闲建模机上删除以下前缀目录（src / src_gen / codebase / db/sql3）：\n`
                + (prefixes.length ? prefixes.join('、') : '（当前名单为空，不会删除任何目录）')
                + '\n忙碌中的建模机会跳过。此操作不可恢复。',
            danger: true,
            confirmText: '确认清理',
        });
        if (!ok) return;

        setCleanupBusy(true);
        showCleanupStatus('info', '正在清理远程包目录…', [
            el('div', { class: 'faint', text: '已保存名单并开始请求，请稍候（可能需要一两分钟）' }),
        ]);
        toast('已开始远程清理', 'info', 3000);

        try {
            // 先保存当前编辑，避免名单与界面不一致
            await api.updateCleanupPrefixes(prefixes);
            const report = await api.cleanupPackages();
            const rows = report.results || [];
            const succeeded = rows.filter((r) => r.status === 'ok').length;
            const skipped = rows.filter((r) => r.status === 'skipped').length;
            const failed = rows.filter((r) => r.status === 'error');
            const summary = `清理完成：成功 ${succeeded}，跳过 ${skipped}，失败 ${failed.length}`;
            const details = rows.length
                ? rows.map((row) => {
                    const mark = row.status === 'ok' ? '✓' : row.status === 'skipped' ? '·' : '✕';
                    const extra = row.error ? ` — ${row.error}` : '';
                    return el('div', {
                        text: `${mark} ${row.label || row.worker_id}${extra}`,
                    });
                })
                : [el('div', { class: 'faint', text: '当前没有可清理的建模机（全部离线或名单为空）' })];

            if (failed.length) {
                toast(summary, 'warning', 8000);
                showCleanupStatus('warning', summary, details);
            } else if (!rows.length || (succeeded === 0 && skipped > 0)) {
                toast(summary, 'info', 6000);
                showCleanupStatus('info', summary, details);
            } else {
                toast(summary, 'success', 6000);
                showCleanupStatus('success', summary, details);
            }
        } catch (error) {
            const message = error.message || '清理失败';
            toast(message, 'error', 8000);
            showCleanupStatus('danger', `清理失败：${message}`);
        } finally {
            setCleanupBusy(false);
        }
    }

    // ---- 注册码 ----------------------------------------------------
    async function loadCodes() {
        const body = document.getElementById('codes-body');
        if (!body) return;
        if (!isAdmin()) {
            clear(body);
            return;
        }
        try {
            const codes = await api.pairingCodes();
            clear(body);
            if (!codes.length) {
                body.append(el('div', { class: 'faint', text: '暂无注册码' }));
                return;
            }
            codes.slice(0, 8).forEach((item) => {
                const meta = CODE_STATE[item.state] || { label: item.state, tone: 'muted' };
                body.append(el('div', { class: 'row', style: 'padding:6px 0;border-top:1px solid var(--border)' }, [
                    el('span', { class: 'mono', text: item.code }),
                    el('span', { class: `badge badge-${meta.tone}`, text: meta.label }),
                    el('span', { class: 'faint', text: item.label || '' }),
                    el('span', { class: 'spacer' }),
                    el('span', { class: 'faint', text: `${item.uses}/${item.max_uses} 次` }),
                    item.allowed_versions?.length
                        ? el('span', { class: 'badge', text: item.allowed_versions.join(',') })
                        : el('span', { class: 'badge', text: '不限版本' }),
                    item.state === 'active'
                        ? el('button', {
                            class: 'btn btn-sm btn-danger',
                            text: '吊销',
                            onclick: async () => {
                                try {
                                    await api.revokePairingCode(item.code);
                                    toast('已吊销', 'success');
                                    loadCodes();
                                } catch (error) {
                                    toast(error.message, 'error');
                                }
                            },
                        })
                        : el('span', { class: 'faint', text: formatTime(item.expires_at) }),
                ]));
            });
        } catch (error) {
            toast(error.message, 'error');
        }
    }

    function createCodeDialog() {
        const label = el('input', { type: 'text', placeholder: '例如：李工的 WC10.2 虚拟机' });
        const versions = el('input', { type: 'text', placeholder: '例如 10.2,12.0（留空=不限）' });
        const uses = el('input', { type: 'number', value: '1', min: '1', max: '20' });
        const ttl = el('input', { type: 'number', value: '24', min: '1', max: '720' });
        const root = document.getElementById('modal-root');
        clear(root);
        root.hidden = false;
        const close = () => {
            root.hidden = true;
            clear(root);
        };

        root.append(el('div', { class: 'modal' }, [
            el('div', { class: 'modal-body' }, [
                el('h3', { text: '生成 Agent 注册码' }),
                el('div', { class: 'field' }, [el('label', { text: '备注' }), label]),
                el('div', { class: 'field' }, [
                    el('label', { text: '授权版本（逗号分隔）' }),
                    versions,
                    el('span', { class: 'hint', text: 'Agent 上报的能力会被限制在这个范围内；留空表示允许任意版本。' }),
                ]),
                el('div', { class: 'field' }, [el('label', { text: '可用次数' }), uses]),
                el('div', { class: 'field' }, [el('label', { text: '有效期（小时）' }), ttl]),
            ]),
            el('div', { class: 'modal-foot' }, [
                el('button', { class: 'btn btn-ghost', text: '取消', onclick: close }),
                el('button', {
                    class: 'btn btn-primary',
                    text: '生成',
                    onclick: async () => {
                        try {
                            const payload = await api.createPairingCode({
                                label: label.value.trim(),
                                allowed_versions: versions.value.split(',').map((s) => s.trim()).filter(Boolean),
                                max_uses: Number(uses.value) || 1,
                                ttl_seconds: (Number(ttl.value) || 24) * 3600,
                            });
                            close();
                            loadCodes();
                            showCodeDialog(
                                '注册码（仅显示这一次）',
                                payload.code,
                                '打开「接入 Agent」→「下载 Agent」填入此码；或 CLI：wm-worker init --code ' + payload.code,
                            );
                        } catch (error) {
                            toast(error.message, 'error');
                        }
                    },
                }),
            ]),
        ]));
    }

    function showGuideDialog() {
        const url = hubWsUrl();
        const root = document.getElementById('modal-root');
        clear(root);
        root.hidden = false;
        const close = () => {
            root.hidden = true;
            clear(root);
        };

        let mode = 'bundle'; // bundle = Windows 预置 zip；source = 源码自编译
        const code = el('input', { type: 'text', placeholder: 'WM-XXXX-XXXX-XXXX-XXXX', autocomplete: 'off' });
        const versionSelect = el('select', {}, [
            ...WC_PRESETS.map((p) => el('option', { value: p.version, text: `Windchill ${p.version}` })),
            el('option', { value: '*', text: '不限（*）' }),
            el('option', { value: 'custom', text: '自定义…' }),
        ]);
        const versionCustom = el('input', {
            type: 'text',
            placeholder: '例如 11.0,12.0',
            hidden: true,
        });
        const name = el('input', { type: 'text', placeholder: 'WC11' });
        const wtHome = el('input', { type: 'text', placeholder: '/ptc/Windchill_11.0/Windchill' });
        const sshHost = el('input', { type: 'text', value: '127.0.0.1' });
        const sshUser = el('input', { type: 'text', value: 'root' });
        const sshPort = el('input', { type: 'number', value: '22', min: '1', max: '65535' });
        const sshPassword = el('input', { type: 'password', placeholder: '可选', autocomplete: 'new-password' });
        const hub = el('input', { type: 'text', value: url });
        const binBanner = el('div', { class: 'banner info', text: '正在检查…' });
        const downloadBtn = el('button', { class: 'btn btn-primary', text: '下载', disabled: true });

        const applyVersionPreset = () => {
            const key = versionSelect.value;
            versionCustom.hidden = key !== 'custom';
            if (key === 'custom' || key === '*') return;
            const preset = WC_PRESETS.find((p) => p.version === key);
            if (!preset) return;
            name.value = preset.name;
            wtHome.value = preset.wt_home;
        };
        versionSelect.value = '11.0';
        applyVersionPreset();
        versionSelect.addEventListener('change', applyVersionPreset);

        const resolveVersions = () => {
            const key = versionSelect.value;
            if (key === '*') return ['*'];
            if (key === 'custom') {
                return versionCustom.value.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);
            }
            return [key];
        };

        const refreshStatus = async () => {
            try {
                const status = await api.agentBinaryStatus();
                if (mode === 'source') {
                    binBanner.className = 'banner info';
                    binBanner.textContent = status.sdk?.available
                        ? 'Linux / Mac：下载源码包，本机按 BUILD.md 用 PyInstaller 编译后启动。'
                        : '将现场打包源码（Hub 需在源码树运行，或管理员先 prepare_agent_bins）。';
                    downloadBtn.disabled = false;
                    downloadBtn.textContent = '下载 wm-agent-src.zip';
                    return;
                }
                const win = status.platforms?.windows;
                if (win?.available) {
                    binBanner.className = 'banner info';
                    binBanner.textContent = 'Windows：下载 zip（exe + config + start.bat），解压后双击 start.bat。';
                    downloadBtn.disabled = false;
                    downloadBtn.textContent = '下载 wm-agent-windows.zip';
                } else {
                    binBanner.className = 'banner';
                    binBanner.textContent = '缺少 Windows 预置 exe。管理员执行 python scripts/prepare_agent_bins.py，或改用「源码自编译」。';
                    downloadBtn.disabled = true;
                    downloadBtn.textContent = '下载 wm-agent-windows.zip';
                }
            } catch (error) {
                binBanner.className = 'banner';
                binBanner.textContent = error.message || '无法检查 Agent 分发状态';
                downloadBtn.disabled = true;
            }
        };

        downloadBtn.addEventListener('click', async () => {
            const pending = code.value.trim();
            const nodeName = name.value.trim();
            const home = wtHome.value.trim();
            if (!pending || !nodeName || !home) {
                toast('请填写注册码、节点名称、WT_HOME', 'error');
                return;
            }
            const wc = resolveVersions();
            if (!wc.length) {
                toast('请选择或填写 WC 版本', 'error');
                return;
            }
            const payload = {
                hub_url: hub.value.trim() || url,
                code: pending,
                name: nodeName,
                wc_versions: wc,
                wt_home: home,
                ssh: {
                    host: sshHost.value.trim() || '127.0.0.1',
                    user: sshUser.value.trim() || 'root',
                    port: Number(sshPort.value) || 22,
                    password: sshPassword.value,
                    timeout: 15,
                },
            };
            downloadBtn.disabled = true;
            try {
                if (mode === 'source') {
                    const { blob, filename } = await api.downloadAgentSdk(payload);
                    downloadBlob(filename, blob);
                    toast('已下载源码包，见包内 BUILD.md');
                } else {
                    const { blob, filename } = await api.downloadAgentBundle({
                        platform: 'windows',
                        ...payload,
                    });
                    downloadBlob(filename, blob);
                    toast('已下载：解压后双击 start.bat');
                }
            } catch (error) {
                toast(error.message, 'error');
            } finally {
                refreshStatus();
            }
        });

        const formFields = el('div', {}, [
            binBanner,
            el('div', { class: 'grid grid-3', style: 'gap:8px' }, [
                el('div', { class: 'field' }, [el('label', { text: '注册码 *' }), code]),
                el('div', { class: 'field' }, [
                    el('label', { text: 'WC 版本 *' }),
                    versionSelect,
                    versionCustom,
                ]),
                el('div', { class: 'field' }, [el('label', { text: '节点名称 *' }), name]),
                el('div', { class: 'field' }, [el('label', { text: 'WT_HOME *' }), wtHome]),
                el('div', { class: 'field' }, [el('label', { text: 'Hub WebSocket' }), hub]),
                el('div', { class: 'field' }, [el('label', { text: 'SSH 主机' }), sshHost]),
                el('div', { class: 'field' }, [el('label', { text: 'SSH 用户' }), sshUser]),
                el('div', { class: 'field' }, [el('label', { text: 'SSH 端口' }), sshPort]),
            ]),
            el('div', { class: 'field' }, [
                el('label', { text: 'SSH 密码（可选，虚拟机密码一般不重要）' }),
                sshPassword,
            ]),
        ]);

        const panels = {
            bundle: el('div', { class: 'tab-panel active', 'data-tab': 'bundle' }, [
                el('p', { class: 'muted', text: '仅 Windows（当前有预置 exe）。Linux / Mac 请用「源码自编译」。' }),
                formFields,
            ]),
            source: el('div', { class: 'tab-panel', 'data-tab': 'source' }, [
                el('p', { class: 'muted', text: 'Linux / Mac（及无预置 exe 时）：下载未编译源码，本机 PyInstaller。' }),
            ]),
        };

        // 源码 tab 复用同一表单（切 tab 时把 formFields 挪过去）
        const mountForm = (tabId) => {
            const panel = panels[tabId];
            if (!panel.contains(formFields)) {
                panel.append(formFields);
            }
        };

        const tabDefs = [
            { id: 'bundle', label: '下载 Agent' },
            { id: 'source', label: '源码自编译' },
        ];
        const tabButtons = tabDefs.map((tab) =>
            el('button', {
                type: 'button',
                class: `tab${tab.id === 'bundle' ? ' active' : ''}`,
                text: tab.label,
                'data-tab': tab.id,
                onclick: (event) => {
                    mode = tab.id;
                    tabButtons.forEach((btn) => btn.classList.toggle('active', btn === event.currentTarget));
                    Object.values(panels).forEach((panel) => {
                        panel.classList.toggle('active', panel.dataset.tab === tab.id);
                    });
                    mountForm(tab.id);
                    refreshStatus();
                },
            }),
        );

        root.append(el('div', { class: 'modal compact' }, [
            el('div', { class: 'modal-body' }, [
                el('h3', { text: '在建模机上接入 Agent' }),
                el('div', { class: 'tabs' }, tabButtons),
                panels.bundle,
                panels.source,
            ]),
            el('div', { class: 'modal-foot' }, [
                el('button', { class: 'btn btn-ghost', text: '关闭', onclick: close }),
                downloadBtn,
            ]),
        ]));
        mountForm('bundle');
        refreshStatus();
    }

    async function load() {
        const seq = ++loadSeq;
        try {
            const workers = await api.workers();
            // 序号防护：乱序/迟到响应丢弃，页面已卸载不再回写全局 store
            if (aborted || seq !== loadSeq) return;
            store.workers = workers;
            render(workers);
        } catch (error) {
            if (!aborted && seq === loadSeq) toast(error.message, 'error');
        }
    }

    function render(workers) {
        const host = tableWrap;
        clear(host);
        hint.textContent = `共 ${workers.length} 台`;

        if (!workers.length) {
            host.append(emptyState('还没有建模机。请检查 modeling.servers.yaml（含 kind: local 本机工具包），或让同事注册自建 Agent。'));
            return;
        }

        const table = el('table', {}, [
            el('thead', {}, [el('tr', {}, ['名称', '来源', '状态', 'WC 版本', '系统', '并发', '当前任务', '心跳', '操作']
                .map((title) => el('th', { text: title })))]),
            el('tbody', {}, workers.map((worker) => renderRow(worker))),
        ]);
        host.append(table);
    }

    function renderRow(worker) {
        const meta = STATUS_META[worker.status] || { label: worker.status, tone: 'muted' };
        const caps = worker.capabilities || {};

        return el('tr', {}, [
            el('td', {}, [
                el('div', { text: worker.label || worker.id }),
                el('div', { class: 'faint mono', text: worker.source_key }),
            ]),
            el('td', {}, [el('span', { class: 'badge', text: worker.kind_label || worker.kind })]),
            el('td', {}, [el('span', { class: `badge badge-dot badge-${meta.tone}`, text: meta.label })]),
            el('td', {}, (caps.wc_versions || []).map(
                (version) => el('span', {
                    class: 'badge badge-primary',
                    style: 'margin-right:4px',
                    text: version,
                }),
            )),
            el('td', { text: caps.os || '—' }),
            el('td', { class: 'num', text: caps.concurrency ?? 1 }),
            el('td', {}, [
                worker.current_job_id
                    ? el('a', { class: 'mono', href: `#/jobs/${worker.current_job_id}`, text: worker.current_job_id.slice(-8) })
                    : el('span', { class: 'faint', text: '空闲' }),
            ]),
            el('td', {
                text: (worker.kind === 'ssh' || worker.kind === 'local')
                    ? '—'
                    : relativeTime(worker.last_heartbeat),
                title: formatTime(worker.last_heartbeat),
            }),
            el('td', {}, [el('div', { class: 'row' }, isAdmin() ? [
                el('button', {
                    class: 'btn btn-sm btn-ghost',
                    text: worker.enabled ? '停用' : '启用',
                    onclick: async () => {
                        if (worker.enabled) {
                            const ok = await confirmDialog({
                                title: '停用建模机？',
                                message: `停用后「${worker.label}」不再接收新任务，正在执行的任务不受影响。`,
                                danger: true,
                                confirmText: '停用',
                            });
                            if (!ok) return;
                        }
                        try {
                            await api.setWorkerEnabled(worker.id, !worker.enabled);
                            toast(worker.enabled ? '已停用' : '已启用', 'success');
                            load();
                        } catch (error) {
                            toast(error.message, 'error');
                        }
                    },
                }),
                el('button', {
                    class: 'btn btn-sm btn-ghost',
                    text: '能力',
                    onclick: () => editCapabilities(worker),
                }),
                el('button', {
                    class: 'btn btn-sm btn-danger',
                    text: '删除',
                    onclick: async () => {
                        const hubHint = (worker.kind === 'ssh' || worker.kind === 'local')
                            ? '若仍在 modeling.servers.yaml，下次启动/同步会再次出现。'
                            : 'Agent 需重新配对才能再接入。';
                        const ok = await confirmDialog({
                            title: '删除建模机？',
                            message: `将从列表移除「${worker.label || worker.id}」。${hubHint}`,
                            danger: true,
                            confirmText: '删除',
                        });
                        if (!ok) return;
                        try {
                            await api.deleteWorker(worker.id);
                            toast('已删除', 'success');
                            load();
                        } catch (error) {
                            toast(error.message, 'error');
                        }
                    },
                }),
            ] : [el('span', { class: 'faint', text: '只读' })])]),
        ]);
    }

    function editCapabilities(worker) {
        const caps = worker.capabilities || {};
        const input = el('input', {
            type: 'text',
            value: (caps.wc_versions || []).join(', '),
            placeholder: '例如 11.0, 12.0 或 *',
        });
        const root = document.getElementById('modal-root');
        clear(root);
        root.hidden = false;
        const close = () => {
            root.hidden = true;
            clear(root);
        };

        root.append(el('div', { class: 'modal' }, [
            el('div', { class: 'modal-body' }, [
                el('h3', { text: `编辑能力：${worker.label}` }),
                el('div', { class: 'field' }, [
                    el('label', { text: '可提供的 Windchill 版本（逗号分隔，* 表示全部）' }),
                    input,
                    el('span', { class: 'hint', text: '用户提交时选择的版本必须命中这里，否则任务会继续排队等待。' }),
                ]),
                el('div', { class: 'field' }, [
                    el('label', { text: `WT_HOME（${caps.wt_home || '未填写'}）` }),
                    el('span', {
                        class: 'hint',
                        text: worker.kind === 'local'
                            ? '本机工具包的 WT_HOME 对应 toolkit_root/windchill，由 modeling.servers.yaml 维护。'
                            : 'WT_HOME 由 modeling.servers.yaml 维护，Agent 节点由 Agent 自报。',
                    }),
                ]),
            ]),
            el('div', { class: 'modal-foot' }, [
                el('button', { class: 'btn btn-ghost', text: '取消', onclick: close }),
                el('button', {
                    class: 'btn btn-primary',
                    text: '保存',
                    onclick: async () => {
                        const versions = input.value.split(',').map((item) => item.trim()).filter(Boolean);
                        try {
                            await api.setWorkerCapabilities(worker.id, {
                                wc_versions: versions.length ? versions : ['*'],
                                os_type: caps.os || 'linux',
                                wt_home: caps.wt_home || '',
                                concurrency: caps.concurrency || 1,
                            });
                            toast('已更新', 'success');
                            close();
                            load();
                        } catch (error) {
                            toast(error.message, 'error');
                        }
                    },
                }),
            ]),
        ]));
    }

    load();
    loadCodes();
    const timer = setInterval(load, 5000);
    const codeTimer = setInterval(loadCodes, 15000);
    return () => {
        aborted = true;
        clearInterval(timer);
        clearInterval(codeTimer);
    };
}
