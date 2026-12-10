/** 工作台：选建模机 → 上传 → 提交 → 观察队列。 */

import api from '../api.js';
import { store } from '../router.js';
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

function workerOptionLabel(worker) {
    const ver = primaryVersion(worker);
    const kind = worker.kind === 'agent' ? 'Agent' : (worker.kind === 'local' ? '本机' : 'Hub');
    const name = worker.label || worker.id;
    return ver ? `${name} · WC ${ver}（${kind}）` : `${name}（${kind}）`;
}

function workerStatusMeta(worker) {
    const status = worker?.status || 'offline';
    if (status === 'online') return { key: 'online', mark: '●', label: '在线', tone: 'success' };
    if (status === 'busy') return { key: 'busy', mark: '●', label: '忙碌', tone: 'primary' };
    if (status === 'disabled') return { key: 'disabled', mark: '○', label: '停用', tone: 'muted' };
    return { key: 'offline', mark: '○', label: '离线', tone: 'muted' };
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
    const files = [];
    let submitting = false;
    let offlineHint = '';

    // ── 状态卡片 ────────────────────────────────────────────────
    const statQueue = statCard('队列', '▤', '0');
    const statRunning = statCard('执行中', '▶', '0');
    const statDone = statCard('近 24h 完成', '✓', '0');
    const statWorkers = statCard('在线建模机', '▣', '0');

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
                    .catch(() => toast('目录读取失败，请改用文件选择', 'error'));
                return;
            }
            addFiles(Array.from(event.dataTransfer?.files || []));
        },
    }, [
        el('span', { class: 'glyph', text: '⇪' }),
        el('div', { text: '拖放 .java 文件到这里，或点击选择' }),
        el('div', { class: 'faint', text: '支持多选；目录拖拽会保留相对路径' }),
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
    const labelInput = el('input', { type: 'text', placeholder: '例如：CAIC 建模 0116' });
    const authorInput = el('input', { type: 'text', placeholder: '选填，便于追溯' });
    const versionNote = el('div', { class: 'hint' });

    const progressBar = el('i');
    const progressRow = el('div', { class: 'progress-row', hidden: true }, [
        el('span', { class: 'muted', text: '上传中' }),
        el('div', { class: 'bar' }, progressBar),
        el('span', { class: 'mono', id: 'upload-percent' }),
    ]);

    const submitBtn = el('button', {
        class: 'btn btn-primary btn-block',
        disabled: true,
        onclick: () => submit(),
    }, ['提交建模']);

    const uploadCard = el('div', { class: 'card' }, [
        el('div', { class: 'card-head' }, [
            el('h2', { text: '① 上传模型源码' }),
            el('span', { class: 'spacer' }),
            el('span', { class: 'sub', text: '仅 .java' }),
        ]),
        el('div', { class: 'card-body' }, [
            dropzone,
            fileList,
            el('div', { class: 'field' }, [
                el('label', { text: '建模机' }),
                el('div', { class: 'machine-select-row' }, [machineSelect, machineStatus]),
            ]),
            el('div', { class: 'field' }, [el('label', { text: '任务备注' }), labelInput]),
            el('div', { class: 'field' }, [el('label', { text: '提交人' }), authorInput]),
            versionNote,
            progressRow,
            submitBtn,
        ]),
    ]);

    // ── 右侧：队列实时态 ────────────────────────────────────────
    const queueBody = el('div', { class: 'card-body' });
    const queueCard = el('div', { class: 'card' }, [
        el('div', { class: 'card-head' }, [
            el('h2', { text: '② 队列与执行情况' }),
            el('span', { class: 'spacer' }),
            el('span', { class: 'sub', id: 'queue-hint', text: '每 3 秒刷新' }),
        ]),
        queueBody,
    ]);

    const versionsCard = el('div', { class: 'card' }, [
        el('div', { class: 'card-head' }, [el('h3', { text: '在线建模机' })]),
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
                if (!file.relPath) toast(`已跳过非 Java 文件：${file.name}`, 'warning');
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
        if (!files.length) {
            fileList.append(el('div', { class: 'faint', style: 'text-align:center;padding:8px', text: '尚未选择文件' }));
        } else {
            files.forEach((file) => {
                const key = fileKey(file);
                fileList.append(el('div', { class: 'file-item' }, [
                    el('span', { class: 'name', text: key, title: key }),
                    el('span', { class: 'size', text: formatBytes(file.size) }),
                    el('button', { text: '✕', title: '移除', onclick: () => removeFile(key) }),
                ]));
            });
        }
        updateSubmitEnabled();
        const total = files.reduce((sum, file) => sum + file.size, 0);
        submitBtn.textContent = files.length
            ? `提交建模（${files.length} 个文件 · ${formatBytes(total)}）`
            : '提交建模';
    }

    function updateSubmitEnabled() {
        submitBtn.disabled = files.length === 0 || !store.workerId || submitting;
    }

    async function submit() {
        if (submitting) return;
        if (!store.workerId) {
            toast('请先选择建模机', 'error');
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
            toast(`任务已提交：${job.id.slice(-8)}（排队中）`, 'success');
            files.splice(0, files.length);
            labelInput.value = '';
            renderFiles();
            await refreshStats();
            location.hash = `#/jobs/${job.id}`;
        } catch (error) {
            toast(error.message || '提交失败', 'error', 6000);
        } finally {
            submitting = false;
            progressRow.hidden = true;
            updateSubmitEnabled();
        }
    }

    async function refreshStats() {
        try {
            const stats = await api.stats();
            store.stats = stats;
            store.workers = stats.worker_list || [];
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
            statQueue.set('—');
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
            const percent = total ? Math.round(((queued + running) / total) * 100) : 0;
            return el('div', { style: 'margin-bottom:10px' }, [
                el('div', { class: 'progress-row' }, [
                    versionBadge(version === 'null' ? null : version, version === 'null' ? '自动' : version),
                    el('span', { class: 'faint', text: `排队 ${queued}` }),
                    el('span', { class: 'faint', text: `执行 ${running}` }),
                    el('span', { class: 'spacer' }),
                    el('span', { class: 'mono', text: `共 ${total}` }),
                ]),
                el('div', { class: 'bar' }, el('i', { style: `width:${percent}%` })),
            ]);
        });

        // 用 el 包一层：原生 append 遇到数组会变成 "[object HTMLDivElement],..."
        queueBody.append(el('div', {}, [
            el('div', { class: 'kv', style: 'margin-bottom:14px' }, [
                kv('调度 tick', (stats.scheduler?.ticks ?? 0) + ' 次'),
                kv('已派发', stats.scheduler?.dispatched_total ?? 0),
                kv('调度器', stats.scheduler?.last_tick_at
                    ? relativeTime(stats.scheduler.last_tick_at)
                    : '—'),
                kv('在线节点', `${store.workers.filter((w) => w.enabled && w.status !== 'offline').length}`),
            ]),
            ...(versionRows.length
                ? versionRows
                : [el('div', { class: 'faint', text: '暂无任务记录' })]),
            jobs.length
                ? el('div', { style: 'margin-top:10px' }, [
                    el('div', { class: 'faint', text: '正在执行' }),
                    ...jobs.map((item) => el('div', { class: 'row', style: 'padding:4px 0' }, [
                        el('span', { class: 'mono', text: item.id.slice(-8) }),
                        el('span', { class: 'spacer' }),
                        el('span', { class: 'faint', text: item.worker.label }),
                        el('a', {
                            class: 'btn btn-sm btn-ghost',
                            href: `#/jobs/${item.id}`,
                            text: '查看',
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
            text: '暂无在线建模机。请检查 modeling.servers.yaml，或到「建模机」页查看离线原因',
        }));
            return;
        }
        list.forEach((item) => {
            body.append(el('div', { class: 'row', style: 'padding:6px 0' }, [
                versionBadge(item.version),
                el('span', { class: 'faint', text: `${item.workers} 台` }),
                el('span', { class: 'spacer' }),
                el('span', { class: 'faint', text: (item.labels || []).join('、') }),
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

    function syncMachineSelect() {
        const list = selectableWorkers().slice().sort((a, b) => {
            const byStatus = rankWorkerForSelect(a) - rankWorkerForSelect(b);
            if (byStatus !== 0) return byStatus;
            return workerOptionLabel(a).localeCompare(workerOptionLabel(b), 'zh');
        });
        const previous = machineSelect.value || store.workerId || loadMachinePref();
        clear(machineSelect);
        machineSelect.append(el('option', { value: '', text: '请选择建模机' }));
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
                ? `建模机「${w.label || previous.slice(-8)}」当前离线：提交后将排队等待该机，不会改派其它节点。`
                : '';
        } else if (previous && !stillThere) {
            machineSelect.value = '';
            applyWorkerSelection('');
            const was = (store.workers || []).find((item) => item.id === previous);
            offlineHint = `上次的建模机「${was?.label || previous.slice(-8)}」已不可用，请重新选择。`;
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
            return;
        }
        const worker = (store.workers || []).find((item) => item.id === store.workerId);
        if (store.workerId && worker) {
            const ver = (worker.capabilities?.wc_versions || []).filter((v) => v && v !== '*').join(',') || '不限';
            const statusHint = worker.status === 'offline'
                ? '该机离线时任务会排队等待其上线，'
                : '该机忙碌时任务会等待，';
            versionNote.textContent =
                `本次提交将派发给「${worker.label || worker.id}」（WC ${ver}）。`
                + statusHint
                + '不会改派给其它建模机。';
            versionNote.className = 'hint';
        } else if (selectableWorkers().length) {
            versionNote.textContent = '请选择建模机后再提交；任务只会在选定节点上执行。';
            versionNote.className = 'hint';
        } else {
            versionNote.textContent = '当前没有可用建模机，请先在「建模机」页接入或启用节点。';
            versionNote.className = 'hint';
        }
    }

    renderFiles();
    syncMachineSelect();
    refreshStats();

    const onMachines = () => syncMachineSelect();
    document.addEventListener('wm-machines', onMachines);
    const timer = setInterval(refreshStats, 3000);
    return () => {
        clearInterval(timer);
        document.removeEventListener('wm-machines', onMachines);
    };
}

function statCard(label, glyph, value) {
    const valueNode = el('div', { class: 'stat-value', text: String(value) });
    const node = el('div', { class: 'card stat' }, [
        el('div', { class: 'stat-icon', text: glyph }),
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