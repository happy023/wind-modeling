/** 建模机管理：列表、能力编辑、启停、自建 Agent 接入。 */

import { platformMessage } from '../messages.js';
import api from '../api.js';
import { store, isAdmin } from '../router.js';
import { t, workerDisplayName } from '../prefs.js';
import {
    el, clear, toast, relativeTime, confirmDialog, formatTime, emptyState, showCodeDialog,
} from '../ui.js';

const STATUS_TONE = {
    online: 'success',
    busy: 'primary',
    offline: 'muted',
    disabled: 'muted',
};

function workerStatusMeta(status) {
    const key = status || 'offline';
    const labelByKey = {
        online: () => t('online'),
        busy: () => t('busy'),
        offline: () => t('offline'),
        disabled: () => t('disabled_badge'),
    };
    const labelFn = labelByKey[key];
    return {
        label: labelFn ? labelFn() : key,
        tone: STATUS_TONE[key] || 'muted',
    };
}

const CODE_TONE = {
    active: 'success',
    used: 'muted',
    expired: 'muted',
    revoked: 'danger',
};

function codeStateMeta(state) {
    const labelByState = {
        active: () => t('code_active'),
        used: () => t('code_used'),
        expired: () => t('code_expired'),
        revoked: () => t('code_revoked'),
    };
    const labelFn = labelByState[state];
    return {
        label: labelFn ? labelFn() : state,
        tone: CODE_TONE[state] || 'muted',
    };
}

function jdkLabel(raw) {
    const text = String(raw || '').trim();
    if (!text) return '';
    const legacy = /^1\.(\d+)(?:\.\d+)?(?:_(\d+))?/.exec(text);
    if (legacy) return `JDK ${legacy[1]}${legacy[2] ? `u${legacy[2]}` : ''}`;
    return `JDK ${text}`;
}

/** 接入表单预置：选版本后填节点名 / WT_HOME 推荐值。 */
const WC_PRESETS = [
    { version: '10.2', wt_home: '/ptc/Windchill_10.2/Windchill' },
    { version: '11.0', wt_home: '/ptc/Windchill_11.0/Windchill' },
    { version: '11.1', wt_home: '/ptc/Windchill_11.1/Windchill' },
    { version: '12.0', wt_home: '/ptc/Windchill_12.0/Windchill' },
    { version: '12.1', wt_home: '/ptc/Windchill_12.1/Windchill' },
    { version: '13.0', wt_home: '/ptc/Windchill_13.0/Windchill' },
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
            el('h2', { text: t('wk_title') }),
            el('span', { class: 'spacer' }),
            hint,
        ]),
        el('div', { class: 'table-wrap' }, [tableWrap]),
    ]);
    let loadSeq = 0;
    let aborted = false;

    const admin = isAdmin();
    const infoCard = el('div', { class: 'card' }, [
        el('div', { class: 'card-head' }, [el('h3', { text: t('wk_connect_title') })]),
        el('div', { class: 'card-body' }, [
            el('p', { class: 'muted', text: t('wk_connect_desc') }),
            admin
                ? el('div', { class: 'row row-wrap', style: 'margin-bottom:12px' }, [
                    el('button', {
                        class: 'btn btn-primary btn-sm',
                        text: t('wk_gen_code'),
                        onclick: () => createCodeDialog(),
                    }),
                    el('button', {
                        class: 'btn btn-ghost btn-sm',
                        text: t('wk_connect_agent'),
                        onclick: () => showGuideDialog(),
                    }),
                ])
                : el('p', { class: 'faint', text: t('wk_code_admin_only') }),
            el('div', { id: 'codes-body' }),
        ]),
    ]);

    const cleanupCard = admin
        ? el('div', { class: 'card' }, [
            el('div', { class: 'card-head' }, [
                el('h3', { text: t('wk_cleanup_title') }),
                el('span', { class: 'spacer' }),
                el('button', {
                    id: 'cleanup-save-btn',
                    class: 'btn btn-ghost btn-sm',
                    text: t('wk_save_list'),
                    onclick: () => saveCleanupPrefixes(),
                }),
                el('button', {
                    id: 'cleanup-run-btn',
                    class: 'btn btn-danger btn-sm',
                    text: t('wk_run_cleanup'),
                    onclick: () => runCleanupPackages(),
                }),
            ]),
            el('div', { class: 'card-body', style: 'display:grid;gap:10px' }, [
                el('p', {
                    class: 'muted',
                    text: t('wk_cleanup_desc'),
                }),
                el('label', { class: 'field' }, [
                    el('span', { class: 'field-label', text: t('wk_prefix_label') }),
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
            if (hint) hint.textContent = t('wk_prefix_count', { n: (data.prefixes || []).length });
        } catch (error) {
            toast(error.message || t('wk_load_prefix_fail'), 'error');
        }
    }

    function setCleanupBusy(busy) {
        const runBtn = document.getElementById('cleanup-run-btn');
        const saveBtn = document.getElementById('cleanup-save-btn');
        const input = document.getElementById('cleanup-prefixes-input');
        if (runBtn) {
            runBtn.disabled = busy;
            runBtn.textContent = busy ? t('wk_cleaning') : t('wk_run_cleanup');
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
            saveBtn.textContent = t('wk_saving');
        }
        try {
            const data = await api.updateCleanupPrefixes(prefixes);
            input.value = (data.prefixes || []).join('\n');
            toast(t('wk_list_saved'), 'success');
            showCleanupStatus('info', t('wk_list_saved_n', { n: (data.prefixes || []).length }));
            loadCleanupPrefixes();
        } catch (error) {
            toast(error.message || t('wk_save_failed'), 'error');
            showCleanupStatus('danger', t('wk_save_failed_detail', {
                msg: error.message || t('wk_unknown_error'),
            }));
        } finally {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.textContent = t('wk_save_list');
            }
        }
    }

    async function runCleanupPackages() {
        const input = document.getElementById('cleanup-prefixes-input');
        const prefixes = (input?.value || '')
            .split(/\r?\n/)
            .map((line) => line.trim())
            .filter(Boolean);
        const list = prefixes.length ? prefixes.join('、') : t('wk_cleanup_empty_list');
        const ok = await confirmDialog({
            title: t('wk_cleanup_confirm_title'),
            message: t('wk_cleanup_confirm_msg', { list }),
            danger: true,
            confirmText: t('wk_cleanup_confirm_btn'),
        });
        if (!ok) return;

        setCleanupBusy(true);
        showCleanupStatus('info', t('wk_cleanup_running'), [
            el('div', { class: 'faint', text: t('wk_cleanup_running_hint') }),
        ]);
        toast(t('wk_cleanup_started'), 'info', 3000);

        try {
            // 先保存当前编辑，避免名单与界面不一致
            await api.updateCleanupPrefixes(prefixes);
            const report = await api.cleanupPackages();
            const rows = report.results || [];
            const succeeded = rows.filter((r) => r.status === 'ok').length;
            const skipped = rows.filter((r) => r.status === 'skipped').length;
            const failed = rows.filter((r) => r.status === 'error');
            const summary = t('wk_cleanup_done', { ok: succeeded, skip: skipped, fail: failed.length });
            const details = rows.length
                ? rows.map((row) => {
                    const mark = row.status === 'ok' ? '✓' : row.status === 'skipped' ? '·' : '✕';
                    const extra = row.error ? ` — ${platformMessage(row.error)}` : '';
                    return el('div', {
                        text: `${mark} ${workerDisplayName(row.label) || row.worker_id}${extra}`,
                    });
                })
                : [el('div', { class: 'faint', text: t('wk_cleanup_none') })];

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
            const message = error.message || t('wk_cleanup_failed');
            toast(message, 'error', 8000);
            showCleanupStatus('danger', t('wk_cleanup_failed_detail', { msg: message }));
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
                body.append(el('div', { class: 'faint', text: t('wk_no_codes') }));
                return;
            }
            codes.slice(0, 8).forEach((item) => {
                const meta = codeStateMeta(item.state);
                body.append(el('div', { class: 'row', style: 'padding:6px 0;border-top:1px solid var(--border)' }, [
                    el('span', { class: 'mono', text: item.code }),
                    el('span', { class: `badge badge-${meta.tone}`, text: meta.label }),
                    el('span', { class: 'faint', text: item.label || '' }),
                    el('span', { class: 'spacer' }),
                    el('span', {
                        class: 'faint',
                        text: t('wk_uses_n', { used: item.uses, max: item.max_uses }),
                    }),
                    item.allowed_versions?.length
                        ? el('span', { class: 'badge', text: item.allowed_versions.join(',') })
                        : el('span', { class: 'badge', text: t('wk_any_version') }),
                    item.state === 'active'
                        ? el('button', {
                            class: 'btn btn-sm btn-danger',
                            text: t('revoke'),
                            onclick: async () => {
                                try {
                                    await api.revokePairingCode(item.code);
                                    toast(t('wk_revoked_ok'), 'success');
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
        const label = el('input', { type: 'text', placeholder: t('wk_code_label_ph') });
        const versions = el('input', { type: 'text', placeholder: t('wk_code_ver_ph') });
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
                el('h3', { text: t('wk_gen_code_title') }),
                el('div', { class: 'field' }, [el('label', { text: t('wk_note') }), label]),
                el('div', { class: 'field' }, [
                    el('label', { text: t('wk_allowed_versions') }),
                    versions,
                    el('span', { class: 'hint', text: t('wk_allowed_hint') }),
                ]),
                el('div', { class: 'field' }, [el('label', { text: t('wk_max_uses') }), uses]),
                el('div', { class: 'field' }, [el('label', { text: t('wk_ttl_hours') }), ttl]),
            ]),
            el('div', { class: 'modal-foot' }, [
                el('button', { class: 'btn btn-ghost', text: t('cancel'), onclick: close }),
                el('button', {
                    class: 'btn btn-primary',
                    text: t('generate'),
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
                                t('wk_code_once_title'),
                                payload.code,
                                t('wk_code_once_hint', { code: payload.code }),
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
            el('option', { value: '*', text: t('wk_ver_any') }),
            el('option', { value: 'custom', text: t('wk_ver_custom') }),
        ]);
        const versionCustom = el('input', {
            type: 'text',
            placeholder: t('wk_custom_ver_ph'),
            hidden: true,
        });
        const name = el('input', { type: 'text', placeholder: 'Windchill 11' });
        const wtHome = el('input', { type: 'text', placeholder: '/ptc/Windchill_11.0/Windchill' });
        const sshHost = el('input', { type: 'text', value: '127.0.0.1' });
        const sshUser = el('input', { type: 'text', value: 'root' });
        const sshPort = el('input', { type: 'number', value: '22', min: '1', max: '65535' });
        const sshPassword = el('input', {
            type: 'password',
            placeholder: t('wk_optional'),
            autocomplete: 'new-password',
        });
        const hub = el('input', { type: 'text', value: url });
        const binBanner = el('div', { class: 'banner info', text: t('wk_checking') });
        const downloadBtn = el('button', { class: 'btn btn-primary', text: t('wk_download'), disabled: true });

        const applyVersionPreset = () => {
            const key = versionSelect.value;
            versionCustom.hidden = key !== 'custom';
            if (key === 'custom' || key === '*') return;
            const preset = WC_PRESETS.find((p) => p.version === key);
            if (!preset) return;
            name.value = `Windchill ${preset.version}`;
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
                        ? t('wk_src_available')
                        : t('wk_src_fallback');
                    downloadBtn.disabled = false;
                    downloadBtn.textContent = t('wk_dl_src');
                    return;
                }
                const win = status.platforms?.windows;
                if (win?.available) {
                    binBanner.className = 'banner info';
                    binBanner.textContent = t('wk_win_available');
                    downloadBtn.disabled = false;
                    downloadBtn.textContent = t('wk_dl_win');
                } else {
                    binBanner.className = 'banner';
                    binBanner.textContent = t('wk_win_missing');
                    downloadBtn.disabled = true;
                    downloadBtn.textContent = t('wk_dl_win');
                }
            } catch (error) {
                binBanner.className = 'banner';
                binBanner.textContent = error.message || t('wk_bin_check_fail');
                downloadBtn.disabled = true;
            }
        };

        downloadBtn.addEventListener('click', async () => {
            const pending = code.value.trim();
            const nodeName = name.value.trim();
            const home = wtHome.value.trim();
            if (!pending || !nodeName || !home) {
                toast(t('wk_fill_required'), 'error');
                return;
            }
            const wc = resolveVersions();
            if (!wc.length) {
                toast(t('wk_pick_version'), 'error');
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
                    toast(t('wk_dl_src_ok'));
                } else {
                    const { blob, filename } = await api.downloadAgentBundle({
                        platform: 'windows',
                        ...payload,
                    });
                    downloadBlob(filename, blob);
                    toast(t('wk_dl_win_ok'));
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
                el('div', { class: 'field' }, [el('label', { text: t('wk_code_req') }), code]),
                el('div', { class: 'field' }, [
                    el('label', { text: t('wk_wc_req') }),
                    versionSelect,
                    versionCustom,
                ]),
                el('div', { class: 'field' }, [el('label', { text: t('wk_name_req') }), name]),
                el('div', { class: 'field' }, [el('label', { text: t('wk_wt_req') }), wtHome]),
                el('div', { class: 'field' }, [el('label', { text: t('wk_hub_ws') }), hub]),
                el('div', { class: 'field' }, [el('label', { text: t('wk_ssh_host') }), sshHost]),
                el('div', { class: 'field' }, [el('label', { text: t('wk_ssh_user') }), sshUser]),
                el('div', { class: 'field' }, [el('label', { text: t('wk_ssh_port') }), sshPort]),
            ]),
            el('div', { class: 'field' }, [
                el('label', { text: t('wk_ssh_pass') }),
                sshPassword,
            ]),
        ]);

        const panels = {
            bundle: el('div', { class: 'tab-panel active', 'data-tab': 'bundle' }, [
                el('p', { class: 'muted', text: t('wk_tab_bundle_hint') }),
                formFields,
            ]),
            source: el('div', { class: 'tab-panel', 'data-tab': 'source' }, [
                el('p', { class: 'muted', text: t('wk_tab_source_hint') }),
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
            { id: 'bundle', label: t('wk_tab_bundle') },
            { id: 'source', label: t('wk_tab_source') },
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
                el('h3', { text: t('wk_guide_title') }),
                el('div', { class: 'tabs' }, tabButtons),
                panels.bundle,
                panels.source,
            ]),
            el('div', { class: 'modal-foot' }, [
                el('button', { class: 'btn btn-ghost', text: t('close'), onclick: close }),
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
        hint.textContent = t('wk_count', { n: workers.length });

        if (!workers.length) {
            host.append(emptyState(t('wk_empty')));
            return;
        }

        const colTitles = [
            t('col_name'),
            t('col_source'),
            t('col_status'),
            t('col_wc'),
            t('col_jdk'),
            t('col_os'),
            t('col_concurrency'),
            t('col_current_job'),
            t('col_heartbeat'),
            t('col_actions'),
        ];
        const table = el('table', {}, [
            el('thead', {}, [el('tr', {}, colTitles.map((title) => el('th', { text: title })))]),
            el('tbody', {}, workers.map((worker) => renderRow(worker))),
        ]);
        host.append(table);
    }

    function renderRow(worker) {
        const meta = workerStatusMeta(worker.status);
        const kindKey = `wk_kind_${worker.kind}`;
        const kindLabel = t(kindKey);
        const caps = worker.capabilities || {};

        return el('tr', {}, [
            el('td', {}, [
                el('div', { text: workerDisplayName(worker.label) || worker.id }),
                el('div', { class: 'faint mono', text: worker.source_key }),
            ]),
            el('td', {}, [el('span', { class: 'badge', text: kindLabel === kindKey ? worker.kind : kindLabel })]),
            el('td', {}, [el('span', { class: `badge badge-dot badge-${meta.tone}`, text: meta.label })]),
            el('td', {}, (caps.wc_versions || []).map(
                (version) => el('span', {
                    class: 'badge badge-primary',
                    style: 'margin-right:4px',
                    text: version,
                }),
            )),
            el('td', {}, [
                caps.jdk_version
                    ? el('span', {
                        class: 'badge',
                        text: jdkLabel(caps.jdk_version),
                        title: `JDK ${caps.jdk_version}`,
                    })
                    : el('span', { class: 'faint', text: t('none_dash') }),
            ]),
            el('td', { text: caps.os || t('none_dash') }),
            el('td', { class: 'num', text: caps.concurrency ?? 1 }),
            el('td', {}, [
                worker.current_job_id
                    ? el('a', { class: 'mono', href: `#/jobs/${worker.current_job_id}`, text: worker.current_job_id.slice(-8) })
                    : el('span', { class: 'faint', text: t('idle') }),
            ]),
            el('td', {
                text: (worker.kind === 'ssh' || worker.kind === 'local')
                    ? t('none_dash')
                    : relativeTime(worker.last_heartbeat),
                title: formatTime(worker.last_heartbeat),
            }),
            el('td', {}, [el('div', { class: 'row' }, isAdmin() ? [
                el('button', {
                    class: 'btn btn-sm btn-ghost',
                    text: worker.enabled ? t('wk_disable') : t('wk_enable'),
                    onclick: async () => {
                        if (worker.enabled) {
                            const ok = await confirmDialog({
                                title: t('wk_disable_title'),
                                message: t('wk_disable_msg', { name: workerDisplayName(worker.label) }),
                                danger: true,
                                confirmText: t('wk_disable'),
                            });
                            if (!ok) return;
                        }
                        try {
                            await api.setWorkerEnabled(worker.id, !worker.enabled);
                            toast(worker.enabled ? t('wk_disabled_ok') : t('wk_enabled_ok'), 'success');
                            load();
                        } catch (error) {
                            toast(error.message, 'error');
                        }
                    },
                }),
                el('button', {
                    class: 'btn btn-sm btn-ghost',
                    text: t('wk_caps'),
                    onclick: () => editCapabilities(worker),
                }),
                el('button', {
                    class: 'btn btn-sm btn-danger',
                    text: t('delete'),
                    onclick: async () => {
                        const hubHint = (worker.kind === 'ssh' || worker.kind === 'local')
                            ? t('wk_delete_hub_hint')
                            : t('wk_delete_agent_hint');
                        const ok = await confirmDialog({
                            title: t('wk_delete_title'),
                            message: t('wk_delete_msg', {
                                name: workerDisplayName(worker.label) || worker.id,
                                hint: hubHint,
                            }),
                            danger: true,
                            confirmText: t('delete'),
                        });
                        if (!ok) return;
                        try {
                            await api.deleteWorker(worker.id);
                            toast(t('deleted'), 'success');
                            load();
                        } catch (error) {
                            toast(error.message, 'error');
                        }
                    },
                }),
            ] : [el('span', { class: 'faint', text: t('readonly') })])]),
        ]);
    }

    function editCapabilities(worker) {
        const caps = worker.capabilities || {};
        const input = el('input', {
            type: 'text',
            value: (caps.wc_versions || []).join(', '),
            placeholder: t('wk_ver_ph'),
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
                el('h3', { text: t('wk_edit_caps', { name: workerDisplayName(worker.label) }) }),
                el('div', { class: 'field' }, [
                    el('label', { text: t('wk_caps_versions') }),
                    input,
                    el('span', { class: 'hint', text: t('wk_caps_hint') }),
                ]),
                el('div', { class: 'field' }, [
                    el('label', {
                        text: t('wk_wt_home_label', { home: caps.wt_home || t('wk_not_set') }),
                    }),
                    el('span', {
                        class: 'hint',
                        text: worker.kind === 'local'
                            ? t('wk_wt_local_hint')
                            : t('wk_wt_other_hint'),
                    }),
                ]),
            ]),
            el('div', { class: 'modal-foot' }, [
                el('button', { class: 'btn btn-ghost', text: t('cancel'), onclick: close }),
                el('button', {
                    class: 'btn btn-primary',
                    text: t('save'),
                    onclick: async () => {
                        const versions = input.value.split(',').map((item) => item.trim()).filter(Boolean);
                        try {
                            await api.setWorkerCapabilities(worker.id, {
                                wc_versions: versions.length ? versions : ['*'],
                                os_type: caps.os || 'linux',
                                wt_home: caps.wt_home || '',
                                concurrency: caps.concurrency || 1,
                            });
                            toast(t('wk_updated'), 'success');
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
