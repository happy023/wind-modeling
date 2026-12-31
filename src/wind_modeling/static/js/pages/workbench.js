/** 工作台：选建模机 → 上传 → 提交 → 观察队列。 */

import api from '../api.js';
import { store } from '../router.js';
import { t, getLocale, cloudToolkitVersion, workerDisplayName } from '../prefs.js';
import {
    el, clear, toast, formatBytes, statusBadge, versionBadge, relativeTime, confirmDialog,
} from '../ui.js';

const ACCEPT = '.java';
const MACHINE_PREF_KEY = 'wind-modeling.machine';

function loadMachinePref() {
    try {
        return localStorage.getItem(MACHINE_PREF_KEY) || '';
    } catch {
        return '';
    }
}

function saveMachinePref(value) {
    try {
        if (value) localStorage.setItem(MACHINE_PREF_KEY, value);
        else localStorage.removeItem(MACHINE_PREF_KEY);
    } catch {
        /* ignore */
    }
}

function primaryVersion(worker) {
    for (const item of worker?.capabilities?.wc_versions || []) {
        const v = String(item || '').trim();
        if (v && v !== '*') return v;
    }
    return '';
}

function workerKindLabel(worker) {
    if (worker.kind === 'agent') return 'Agent';
    if (worker.kind === 'local') return t('kind_local');
    return 'Hub';
}

function workerOptionLabel(worker) {
    const ver = primaryVersion(worker);
    const kind = workerKindLabel(worker);
    const name = workerDisplayName(worker.label) || worker.id;
    if (cloudToolkitVersion(worker.label)) return name;
    return ver
        ? t('wb_option_kind', { name, ver, kind })
        : t('wb_option_kind_nover', { name, kind });
}

function workerStatusMeta(worker) {
    const status = worker?.status || 'offline';
    if (worker.kind === 'local' && ['online', 'busy'].includes(status)) {
        const capacity = worker.capabilities?.concurrency || 1;
        const used = worker.running_count ?? (worker.current_job_id ? 1 : 0);
        const full = used >= capacity;
        return { key: full ? 'busy' : 'online', mark: '●',
            label: (full ? t('worker_busy') : t('worker_online')) + ' ' + used + '/' + capacity,
            tone: full ? 'primary' : 'success' };
    }
    if (status === 'online') {
        return { key: 'online', mark: '●', label: t('worker_online'), tone: 'success' };
    }
    if (status === 'busy') {
        return { key: 'busy', mark: '●', label: t('worker_busy'), tone: 'primary' };
    }
    if (status === 'disabled') {
        return { key: 'disabled', mark: '○', label: t('worker_disabled'), tone: 'muted' };
    }
    return { key: 'offline', mark: '○', label: t('worker_offline'), tone: 'muted' };
}

function workerSelectLabel(worker) {
    const meta = workerStatusMeta(worker);
    return `${meta.mark} ${meta.label} · ${workerOptionLabel(worker)}`;
}

function rankWorkerForSelect(worker) {
    const status = worker?.status || '';
    if (status === 'online') return 0;
    if (status === 'busy') return 1;
    return 2;
}

function applyWorkerSelection(workerId) {
    store.workerId = workerId || '';
    if (!store.workerId) {
        store.version = '';
        return null;
    }
    const worker = (store.workers || []).find((item) => item.id === store.workerId);
    store.version = worker ? primaryVersion(worker) : '';
    return worker || null;
}

function onlineWorkers() {
    return (store.workers || []).filter(
        (item) => item.enabled && (item.status === 'online' || item.status === 'busy'),
    );
}

/** 可选建模机：已启用节点（含离线，便于保持指定、等待上线）。 */
function selectableWorkers() {
    return (store.workers || []).filter((item) => item.enabled);
}

export function renderWorkbench(container) {
    let disposed = false;
    let requestedWorker = new URLSearchParams(location.hash.split('?')[1]).get('worker');
    const files = [];
    let submitting = false;
    let offlineHint = '';

    // ── 状态卡片 ────────────────────────────────────────────────
    const statQueue = statCard(t('wb_stat_queue'), 'queue', '0');
    const statRunning = statCard(t('wb_stat_running'), 'running', '0');
    const statDone = statCard(t('wb_stat_done'), 'done', '0');
    const statWorkers = statCard(t('wb_stat_workers'), 'workers', '0');

    // ── 上传区 ─────────────────────────────────────────────────
    const fileList = el('div', { class: 'file-list' });
    const input = el('input', {
        type: 'file',
        accept: ACCEPT,
        multiple: true,
        hidden: true,
        onchange: (event) => addFiles(Array.from(event.target.files || [])),
    });

    const dropzone = el('div', {
        class: 'dropzone',
        onclick: () => input.click(),
        ondragover: (event) => {
            event.preventDefault();
            dropzone.classList.add('dragover');
        },
        ondragleave: () => dropzone.classList.remove('dragover'),
        ondrop: (event) => {
            event.preventDefault();
            dropzone.classList.remove('dragover');
            // 目录拖拽：webkitGetAsEntry 递归遍历，保留相对路径上传
            const items = Array.from(event.dataTransfer?.items || []);
            const entries = items
                .map((item) => (item.webkitGetAsEntry ? item.webkitGetAsEntry() : null))
                .filter(Boolean);
            if (entries.length && entries.some((entry) => entry.isDirectory)) {
                collectEntries(entries)
                    .then((collected) => addFiles(collected))
                    .catch(() => toast(t('wb_dir_read_failed'), 'error'));
                return;
            }
            addFiles(Array.from(event.dataTransfer?.files || []));
        },
    }, [
        el('span', { class: 'glyph', html: '<svg class="line-icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M12 16V3M6 9l6-6 6 6M3 15v5h18v-5"/></svg>' }),
        el('div', { text: t('wb_drop_title') }),
        el('div', { class: 'faint', text: t('wb_drop_hint') }),
        input,
    ]);

    const machineSelect = el('select', {
        id: 'workbench-machine-select',
        onchange: () => {
            applyWorkerSelection(machineSelect.value);
            saveMachinePref(store.workerId);
            offlineHint = '';
            updateSubmitEnabled();
            renderMachineStatus();
            renderVersionNote();
        },
    });
    const machineStatus = el('span', { id: 'workbench-machine-status', class: 'machine-status' });
    const labelInput = el('input', { type: 'text', placeholder: t('wb_label_ph') });
    const authorInput = el('input', { type: 'text', placeholder: t('wb_author_ph') });
    const versionNote = el('div', { class: 'hint', hidden: true });

    const progressBar = el('i');
    const progressRow = el('div', { class: 'progress-row', hidden: true }, [
        el('span', { class: 'muted', text: t('wb_uploading') }),
        el('div', { class: 'bar' }, progressBar),
        el('span', { class: 'mono', id: 'upload-percent' }),
    ]);

    const submitBtn = el('button', {
        class: 'btn btn-primary btn-block',
        disabled: true,
        onclick: () => submit(),
    }, [t('wb_submit')]);

    const uploadCard = el('div', { class: 'card' }, [
        el('div', { class: 'card-head' }, [
            el('h2', { text: t('wb_upload_title') }),
            el('span', { class: 'spacer' }),
            el('span', { class: 'sub', text: t('wb_java_only') }),
        ]),
        el('div', { class: 'card-body' }, [
            dropzone,
            fileList,
            el('div', { class: 'field' }, [
                el('label', { text: t('wb_machine') }),
                el('div', { class: 'machine-select-row' }, [machineSelect, machineStatus]),
            ]),
            el('div', { class: 'field' }, [el('label', { text: t('wb_job_label') }), labelInput]),
            el('div', { class: 'field' }, [el('label', { text: t('wb_submitter') }), authorInput]),
            versionNote,
            progressRow,
            submitBtn,
        ]),
    ]);

    // ── 右侧：队列实时态 ────────────────────────────────────────
    const queueBody = el('div', { class: 'card-body' });
    const queueCard = el('div', { class: 'card' }, [
        el('div', { class: 'card-head' }, [
            el('h2', { text: t('wb_queue_title') }),
            el('span', { class: 'spacer' }),
            el('span', { class: 'sub', id: 'queue-hint', text: t('wb_refresh_3s') }),
        ]),
        queueBody,
    ]);

    const versionsCard = el('div', { class: 'card' }, [
        el('div', { class: 'card-head' }, [el('h3', { text: t('wb_online_workers') })]),
        el('div', { class: 'card-body', id: 'versions-body' }),
    ]);

    container.append(
        el('div', { class: 'grid grid-4', style: 'margin-bottom:16px' }, [
            statQueue.node, statRunning.node, statDone.node, statWorkers.node,
        ]),
        el('div', { class: 'grid workbench' }, [uploadCard, el('div', {
            class: 'grid',
            style: 'gap:16px',
        }, [queueCard, versionsCard])]),
    );

    async function collectEntries(entries, prefix = '') {
        const out = [];
        for (const entry of entries) {
            if (entry.isFile) {
                const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
                file.relPath = prefix + file.name;
                out.push(file);
            } else if (entry.isDirectory) {
                const reader = entry.createReader();
                let batch;
                do {
                    // readEntries 每次最多返回 100 条，须循环读到空
                    batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
                    out.push(...await collectEntries(batch, `${prefix + entry.name}/`));
                } while (batch.length);
            }
        }
        return out;
    }

    function fileKey(file) {
        return file.relPath || file.name;
    }

    function addFiles(incoming) {
        incoming.forEach((file) => {
            const isJava = file.name.toLowerCase().endsWith('.java');
            if (!isJava) {
                // 目录内的非 Java 文件静默跳过（避免刷屏）；直接拖入的给出提示
                if (!file.relPath) toast(t('wb_skip_non_java', { name: file.name }), 'warning');
                return;
            }
            const duplicate = files.some(
                (item) => fileKey(item) === fileKey(file) && item.size === file.size,
            );
            if (!duplicate) files.push(file);
        });
        renderFiles();
    }

    function removeFile(key) {
        const index = files.findIndex((item) => fileKey(item) === key);
        if (index >= 0) files.splice(index, 1);
        renderFiles();
    }

    function renderFiles() {
        clear(fileList);
        if (files.length) {
            files.forEach((file) => {
                const key = fileKey(file);
                fileList.append(el('div', { class: 'file-item' }, [
                    el('span', { class: 'name', text: key, title: key }),
                    el('span', { class: 'size', text: formatBytes(file.size) }),
                    el('button', { text: '✕', title: t('wb_remove'), onclick: () => removeFile(key) }),
                ]));
            });
        }
        updateSubmitEnabled();
        const total = files.reduce((sum, file) => sum + file.size, 0);
        submitBtn.textContent = files.length
            ? t('wb_submit_with', { count: files.length, size: formatBytes(total) })
            : t('wb_submit');
    }

    function updateSubmitEnabled() {
        submitBtn.disabled = files.length === 0 || !store.workerId || submitting;
    }

    async function submit() {
        if (submitting) return;
        if (!store.workerId) {
            toast(t('wb_pick_machine'), 'error');
            return;
        }
        submitting = true;
        submitBtn.disabled = true;
        progressRow.hidden = false;
        progressBar.style.width = '0%';

        try {
            const job = await api.submitJob(
                {
                    files,
                    requestedVersion: store.version,
                    preferredWorkerId: store.workerId,
                    label: labelInput.value.trim(),
                    submittedBy: authorInput.value.trim(),
                },
                (percent) => {
                    progressBar.style.width = `${percent}%`;
                    const label = document.getElementById('upload-percent');
                    if (label) label.textContent = `${percent}%`;
                },
            );
            toast(t('wb_submitted', { id: job.id.slice(-8) }), 'success');
            files.splice(0, files.length);
            labelInput.value = '';
            renderFiles();
            await refreshStats();
            location.hash = `#/jobs/${job.id}`;
        } catch (error) {
            toast(error.message || t('api_submit_failed'), 'error', 6000);
        } finally {
            submitting = false;
            progressRow.hidden = true;
            updateSubmitEnabled();
        }
    }

    async function refreshStats() {
        try {
            const stats = await api.stats();
            if (disposed) return;
            store.stats = stats;
            store.workers = stats.worker_list || [];
            if (requestedWorker) syncMachineSelect(true);
            statQueue.set(stats.queue_depth || 0);
            statRunning.set(stats.active || 0);
            statDone.set(stats.jobs?.succeeded || 0);
            const online = store.workers.filter(
                (worker) => worker.enabled && worker.status !== 'offline',
            ).length;
            statWorkers.set(`${online}/${store.workers.length}`);
            renderQueue();
            renderVersions();
        } catch (error) {
            statQueue.set(t('none_dash'));
        }
    }

    function renderQueue() {
        clear(queueBody);
        const stats = store.stats;
        if (!stats) return;

        const jobs = [];
        (stats.worker_list || []).forEach((worker) => {
            if (worker.current_job_id) jobs.push({ id: worker.current_job_id, worker });
        });

        const versions = stats.by_version || {};
        const versionRows = Object.entries(versions).map(([version, statuses]) => {
            const queued = statuses.queued || 0;
            const running = (statuses.running || 0) + (statuses.dispatching || 0);
            const total = Object.values(statuses).reduce((sum, value) => sum + value, 0);
            return el('div', { class: 'version-summary' }, [
                versionBadge(version === 'null' ? null : version, version === 'null' ? t('auto') : version),
                el('span', { class: 'faint', text: t('wb_queued_n', { n: queued }) }),
                el('span', { class: 'faint', text: t('wb_running_n', { n: running }) }),
                el('span', { class: 'spacer' }),
                el('span', { class: 'mono', text: t('wb_total_n', { n: total }) }),
            ]);
        });

        // 用 el 包一层：原生 append 遇到数组会变成 "[object HTMLDivElement],..."
        queueBody.append(el('div', {}, [
            el('div', { class: 'kv scheduler-summary' }, [
                kv(t('wb_sched_tick'), t('wb_tick_times', { n: stats.scheduler?.ticks ?? 0 })),
                kv(t('wb_dispatched'), stats.scheduler?.dispatched_total ?? 0),
                kv(t('wb_scheduler'), stats.scheduler?.last_tick_at
                    ? relativeTime(stats.scheduler.last_tick_at)
                    : t('none_dash')),
                kv(t('wb_online_nodes'), `${store.workers.filter((w) => w.enabled && w.status !== 'offline').length}`),
            ]),
            ...(versionRows.length
                ? versionRows
                : [el('div', { class: 'faint', text: t('wb_no_job_records') })]),
            jobs.length
                ? el('div', { style: 'margin-top:10px' }, [
                    el('div', { class: 'faint', text: t('wb_running_now') }),
                    ...jobs.map((item) => el('div', { class: 'row', style: 'padding:4px 0' }, [
                        el('span', { class: 'mono', text: item.id.slice(-8) }),
                        el('span', { class: 'spacer' }),
                        el('span', { class: 'faint', text: workerDisplayName(item.worker.label) }),
                        el('a', {
                            class: 'btn btn-sm btn-ghost',
                            href: `#/jobs/${item.id}`,
                            text: t('view'),
                        }),
                    ])),
                ])
                : null,
        ]));
    }

    function renderVersions() {
        const body = document.getElementById('versions-body');
        if (!body) return;
        clear(body);
        const list = store.versions.length
            ? store.versions
            : (store.workers || []).flatMap((worker) =>
                (worker.capabilities?.wc_versions || []).map((version) => ({
                    version,
                    workers: 1,
                    labels: [worker.label],
                })),
            );
        if (!list.length) {
            body.append(el('div', {
            class: 'faint',
            text: t('wb_no_online_workers'),
        }));
            return;
        }
        list.forEach((item) => {
            body.append(el('div', { class: 'version-summary' }, [
                versionBadge(item.version),
                el('span', { class: 'faint', text: t('wb_workers_n', { n: item.workers }) }),
                el('span', { class: 'faint', text: (item.labels || []).map(workerDisplayName).join(getLocale() === 'en' ? ', ' : '、') }),
            ]));
        });
    }

    function renderMachineStatus() {
        clear(machineStatus);
        const worker = (store.workers || []).find((item) => item.id === store.workerId);
        if (!worker) {
            machineStatus.hidden = true;
            return;
        }
        machineStatus.hidden = false;
        const meta = workerStatusMeta(worker);
        machineStatus.append(
            el('span', { class: `badge badge-dot badge-${meta.tone}`, text: meta.label }),
        );
    }

    function syncMachineSelect(loaded = false) {
        // 首页指定机器时等待最新列表，避免先选中历史偏好。
        if (requestedWorker && !loaded) {
            applyWorkerSelection('');
            updateSubmitEnabled();
            return;
        }
        const list = selectableWorkers().slice().sort((a, b) => {
            const byStatus = rankWorkerForSelect(a) - rankWorkerForSelect(b);
            if (byStatus !== 0) return byStatus;
            return workerOptionLabel(a).localeCompare(workerOptionLabel(b), getLocale());
        });
        const previous = requestedWorker || machineSelect.value || store.workerId || loadMachinePref();
        if (requestedWorker) {
            requestedWorker = null;
            history.replaceState(null, '', '#/workbench');
        }
        clear(machineSelect);
        machineSelect.append(el('option', { value: '', text: t('wb_select_machine') }));
        list.forEach((worker) => {
            const meta = workerStatusMeta(worker);
            const option = el('option', {
                value: worker.id,
                text: workerSelectLabel(worker),
                title: `${meta.label} · ${(worker.capabilities?.wc_versions || []).join(',')}`,
            });
            option.dataset.status = meta.key;
            if (meta.key === 'online') option.style.color = 'var(--success, #166534)';
            else if (meta.key === 'busy') option.style.color = 'var(--primary, #4f46e5)';
            else option.style.color = 'var(--muted, #94a3b8)';
            machineSelect.append(option);
        });
        const stillThere = list.some((item) => item.id === previous);
        if (previous && stillThere) {
            machineSelect.value = previous;
            applyWorkerSelection(previous);
            const w = list.find((item) => item.id === previous);
            offlineHint = w && w.status === 'offline'
                ? t('wb_offline_wait', { name: workerDisplayName(w.label) || previous.slice(-8) })
                : '';
        } else if (previous && !stillThere) {
            machineSelect.value = '';
            applyWorkerSelection('');
            const was = (store.workers || []).find((item) => item.id === previous);
            offlineHint = t('wb_prev_unavailable', { name: workerDisplayName(was?.label) || previous.slice(-8) });
        } else {
            machineSelect.value = '';
            applyWorkerSelection('');
            offlineHint = '';
        }
        saveMachinePref(store.workerId);
        updateSubmitEnabled();
        renderMachineStatus();
        renderVersionNote();
        renderVersions();
    }

    function renderVersionNote() {
        if (offlineHint) {
            versionNote.textContent = offlineHint;
            versionNote.className = 'hint';
            versionNote.hidden = false;
            return;
        }
        if (selectableWorkers().length) {
            versionNote.textContent = '';
            versionNote.hidden = true;
        } else {
            versionNote.textContent = t('wb_no_available');
            versionNote.className = 'hint';
            versionNote.hidden = false;
        }
    }

    renderFiles();
    syncMachineSelect();
    refreshStats();

    const onMachines = () => syncMachineSelect();
    document.addEventListener('wm-machines', onMachines);
    const timer = setInterval(refreshStats, 3000);
    return () => {
        disposed = true;
        clearInterval(timer);
        document.removeEventListener('wm-machines', onMachines);
    };
}

const statIcons = {
    queue: '<svg class="line-icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M9 6h12M9 12h12M9 18h12M3 6h1M3 12h1M3 18h1"/></svg>',
    running: '<svg class="line-icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M7 4l12 8-12 8z"/></svg>',
    done: '<svg class="line-icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M7 12l3 3 7-7"/></svg>',
    workers: '<svg class="line-icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M3 4h18v13H3zM12 17v3M8 20h8"/></svg>',
};

function statCard(label, glyph, value) {
    const valueNode = el('div', { class: 'stat-value', text: String(value) });
    const node = el('div', { class: 'card stat' }, [
        el('div', { class: 'stat-icon', html: statIcons[glyph] }),
        el('div', {}, [valueNode, el('div', { class: 'stat-label', text: label })]),
    ]);
    return {
        node,
        set(next) {
            valueNode.textContent = String(next);
        },
    };
}

function kv(key, value) {
    return el('div', { class: 'kv-item' }, [
        el('div', { class: 'k', text: key }),
        el('div', { class: 'v', text: String(value) }),
    ]);
}