/** 任务详情：状态 + 队列 + 实时日志 + 结果下载 + 时间线。 */

import api from '../api.js';
import { JobSocket } from '../ws.js';
import {
    el, clear, toast, statusBadge, versionBadge, stepBar, formatTime, formatDuration,
    formatBytes, relativeTime, confirmDialog, emptyState,
} from '../ui.js';
import { t } from '../prefs.js';

const MAX_LINES = 5000;

export function renderJobDetail(container, params) {
    const jobId = params[0];
    if (!jobId) {
        container.append(emptyState(t('jd_missing_id')));
        return;
    }

    const state = { job: null, queue: null, results: null, follow: true, levelFilter: new Set(), keyword: '', lastRenderedSeq: 0 };

    // ── 头部 ───────────────────────────────────────────────────
    const headCard = el('div', { class: 'card', style: 'margin-bottom:16px' });
    const queueBanner = el('div');
    const detailGrid = el('div', { class: 'grid grid-2' });

    // ── 日志控制台 ────────────────────────────────────────────
    const logView = el('div', { class: 'log-view' });
    const logCount = el('span', { class: 'sub' });
    const followBtn = el('button', {
        class: 'btn btn-sm btn-ghost',
        text: t('jd_follow'),
        title: t('jd_follow_title'),
        onclick: () => {
            state.follow = !state.follow;
            followBtn.textContent = state.follow ? t('jd_follow') : t('jd_manual');
            followBtn.classList.toggle('btn-primary', state.follow);
            if (state.follow) scrollToBottom();
        },
    });
    followBtn.classList.add('btn-primary');

    const searchInput = el('input', {
        type: 'search',
        placeholder: t('jd_filter_ph'),
        oninput: (event) => {
            state.keyword = event.target.value.trim().toLowerCase();
            applyFilter();
        },
    });

    const levelChips = ['info', 'success', 'warning', 'error'].map((level) =>
        el('button', {
            class: 'chip',
            text: { info: 'INFO', success: 'OK', warning: 'WARN', error: 'ERR' }[level],
            onclick: (event) => {
                if (state.levelFilter.has(level)) state.levelFilter.delete(level);
                else state.levelFilter.add(level);
                event.target.classList.toggle('active', state.levelFilter.has(level));
                applyFilter();
            },
        }),
    );

    const logCard = el('div', { class: 'card console' }, [
        el('div', { class: 'console-toolbar' }, [
            el('strong', { text: t('jd_live_log') }),
            searchInput,
            ...levelChips,
            el('span', { class: 'spacer' }),
            logCount,
            followBtn,
            el('button', {
                class: 'btn btn-sm btn-ghost',
                text: t('jd_clear'),
                onclick: () => clear(logView),
            }),
        ]),
        logView,
    ]);

    container.append(headCard, queueBanner, detailGrid, el('div', { style: 'height:16px' }), logCard);

    // ── 日志渲染 ──────────────────────────────────────────────
    function appendLine(entry) {
        // 按 seq 去重：REST 历史与 WS backlog 可能重叠，重复帧不再渲染
        if (typeof entry.seq === 'number') {
            if (entry.seq <= state.lastRenderedSeq) return;
            state.lastRenderedSeq = entry.seq;
        }
        const node = el('div', { class: 'log-line' }, [
            el('span', { class: 'log-time', text: (entry.ts || '').slice(11, 19) }),
            el('span', { class: `log-tag ${entry.level}`, text: (entry.level || 'info').toUpperCase() }),
            el('span', { class: 'log-text', text: entry.message }),
        ]);
        node.dataset.level = entry.level || 'info';
        node.dataset.text = (entry.message || '').toLowerCase();
        logView.append(node);
        while (logView.childElementCount > MAX_LINES) logView.removeChild(logView.firstChild);
        if (state.follow) scrollToBottom();
    }

    function applyFilter() {
        Array.from(logView.children).forEach((node) => {
            const okLevel = !state.levelFilter.size || state.levelFilter.has(node.dataset.level);
            const okText = !state.keyword || (node.dataset.text || '').includes(state.keyword);
            node.style.display = okLevel && okText ? '' : 'none';
        });
    }

    function scrollToBottom() {
        logView.scrollTop = logView.scrollHeight;
    }
    logView.addEventListener('scroll', () => {
        const atBottom = logView.scrollTop + logView.clientHeight >= logView.scrollHeight - 40;
        if (!atBottom && state.follow) {
            state.follow = false;
            followBtn.textContent = t('jd_manual');
            followBtn.classList.remove('btn-primary');
        }
    });

    // ── 头部渲染 ──────────────────────────────────────────────
    function renderHead() {
        const job = state.job;
        clear(headCard);
        if (!job) return;

        headCard.append(
            el('div', { class: 'card-body' }, [
                el('div', { class: 'detail-head' }, [
                    el('h2', { text: job.label || t('jd_job_title', { id: job.id.slice(-8) }) }),
                    statusBadge(job.status),
                    versionBadge(job.requested_version, job.version_label),
                    el('span', { class: 'spacer' }),
                    actionsFor(job),
                ]),
                el('div', { class: 'faint mono', style: 'margin:6px 0 12px', text: job.id }),
                stepBar(job.step, job.status),
                job.error
                    ? el('div', { class: 'banner danger', style: 'margin-top:12px', text: job.error })
                    : null,
                job.cleanup_warning
                    ? el('div', {
                        class: 'banner warning',
                        style: 'margin-top:12px',
                        text: t('jd_cleanup_warn', { msg: job.cleanup_warning }),
                    })
                    : null,
            ]),
        );
    }

    function actionsFor(job) {
        const nodes = [];
        if (['queued', 'dispatching', 'running'].includes(job.status)) {
            nodes.push(el('button', {
                class: 'btn btn-danger btn-sm',
                text: t('jd_cancel_btn'),
                onclick: async () => {
                    const ok = await confirmDialog({
                        title: t('cancel_job_title'),
                        message: t('jd_cancel_msg'),
                        danger: true,
                        confirmText: t('jd_cancel_confirm'),
                    });
                    if (!ok) return;
                    try {
                        await api.cancelJob(job.id);
                        toast(t('jd_cancel_sent'), 'success');
                    } catch (error) {
                        toast(error.message, 'error');
                    }
                },
            }));
        }
        const canRetry = ['failed', 'lost', 'succeeded', 'canceled'].includes(job.status);
        nodes.push(el('button', {
            class: 'btn btn-soft btn-sm',
            text: t('retry'),
            disabled: canRetry ? null : true,
            title: canRetry ? '' : t('retry_disabled_title'),
            onclick: async () => {
                if (!canRetry) return;
                try {
                    await api.retryJob(job.id);
                    toast(t('retried'), 'success');
                } catch (error) {
                    toast(error.message, 'error');
                }
            },
        }));
        if (job.status === 'succeeded' || state.results?.total) {
            const total = state.results?.total || 0;
            nodes.push(el('a', {
                class: 'btn btn-success btn-sm',
                href: api.downloadUrl(job.id),
                text: total ? t('jd_download_n', { n: total }) : t('jd_download'),
            }));
        }
        return nodes;
    }

    function renderQueue() {
        clear(queueBanner);
        const job = state.job;
        if (!job || job.status !== 'queued' || !state.queue?.position) return;
        const wait = state.queue.estimated_wait_seconds;
        let text = t('jd_queue_banner', { n: state.queue.ahead });
        if (wait) text += t('jd_queue_eta', { eta: formatDuration(wait) });
        if (state.queue.reason) text += ` (${state.queue.reason})`;
        queueBanner.append(el('div', {
            class: 'banner info',
            style: 'margin-bottom:16px',
        }, [
            el('span', { text }),
        ]));
    }

    function renderDetails() {
        clear(detailGrid);
        const job = state.job;
        if (!job) return;

        const files = (job.files || []).filter((file) => file.role === 'input');
        const results = state.results?.items || [];

        detailGrid.append(
            el('div', { class: 'card' }, [
                el('div', { class: 'card-head' }, [el('h3', { text: t('jd_basic') })]),
                el('div', { class: 'card-body' }, [
                    el('div', { class: 'kv' }, [
                        kv(t('wb_machine'), job.worker_label || t('none_dash')),
                        kv(
                            t('jd_duration'),
                            job.duration_seconds
                                ? formatDuration(job.duration_seconds)
                                : (job.started_at ? t('jd_in_progress') : t('none_dash')),
                        ),
                        kv(t('jd_attempts'), job.attempt),
                        kv(t('jd_submitter'), job.submitted_by || t('none_dash')),
                        kv(t('jd_created'), formatTime(job.created_at)),
                        kv(t('jd_started'), formatTime(job.started_at)),
                        kv(t('jd_finished'), formatTime(job.finished_at)),
                        kv(t('jd_log_count'), job.log_count || 0),
                    ]),
                    el('div', { style: 'margin-top:14px' }, [
                        el('div', {
                            class: 'k faint',
                            text: t('jd_model_classes', { n: (job.model_classes || []).length }),
                        }),
                        el('div', { class: 'mono', style: 'margin-top:4px' },
                            (job.model_classes || []).join('\n') || t('none_dash')),
                    ]),
                ]),
            ]),
            el('div', { class: 'card' }, [
                el('div', { class: 'card-head' }, [
                    el('h3', { text: t('jd_files_results') }),
                    el('span', { class: 'spacer' }),
                    el('span', {
                        class: 'sub',
                        text: t('jd_files_sub', { src: files.length, out: results.length }),
                    }),
                ]),
                el('div', { class: 'card-body' }, [
                    fileList(t('jd_uploaded'), files, (f) => formatBytes(f.size)),
                    el('div', { style: 'height:12px' }),
                    fileList(t('jd_generated'), results, (f) => formatBytes(f.size)),
                ]),
            ]),
        );
    }

    function fileList(title, items, sizeOf) {
        return el('div', {}, [
            el('div', { class: 'faint', style: 'margin-bottom:6px', text: title }),
            items.length
                ? el('div', { class: 'file-list', style: 'max-height:180px' },
                    items.map((item) => el('div', { class: 'file-item' }, [
                        el('span', { class: 'name mono', text: item.rel_path, title: item.rel_path }),
                        el('span', { class: 'size', text: sizeOf(item) }),
                    ])))
                : el('div', { class: 'faint', text: t('none_dash') }),
        ]);
    }

    function renderTimeline() {
        const events = state.job?.events || [];
        if (!events.length) return;
        detailGrid.append(el('div', { class: 'card' }, [
            el('div', { class: 'card-head' }, [el('h3', { text: t('jd_timeline') })]),
            el('div', { class: 'card-body' }, [
                el('div', { class: 'timeline' }, events.map((event) => el('div', { class: 'timeline-item' }, [
                    el('span', { class: 'dot' }),
                    el('span', { class: 'when', text: formatTime(event.ts) }),
                    el('span', {
                        class: 'mono',
                        text: `${event.from_status || t('none_dash')} → ${event.to_status}`,
                    }),
                    event.note ? el('span', { class: 'faint', text: event.note }) : null,
                ]))),
            ]),
        ]));
    }

    // ── 数据加载 ──────────────────────────────────────────────
    async function loadJob() {
        try {
            const fetched = await api.job(jobId);
            const current = state.job;
            const terminal = ['succeeded', 'failed', 'canceled', 'lost'];
            // 快照保护：REST 响应可能晚于更新的 WS 推送到达，
            // 旧数据（updated_at 更小）或「终态回退成进行中」一律不回写
            const stale = current && (
                (current.updated_at && fetched.updated_at && current.updated_at > fetched.updated_at)
                || (terminal.includes(current.status) && !terminal.includes(fetched.status))
            );
            if (stale) return;
            state.job = fetched;
            renderHead();
            renderDetails();
            renderTimeline();
        } catch (error) {
            toast(error.message, 'error');
        }
    }

    async function loadQueue() {
        try {
            state.queue = await api.jobQueue(jobId);
            renderQueue();
        } catch {
            /* 任务尚未就绪时忽略 */
        }
    }

    async function loadResults() {
        try {
            state.results = await api.jobResults(jobId);
            renderHead();
            renderDetails();
        } catch {
            /* 无结果时忽略 */
        }
    }

    // ── WebSocket ─────────────────────────────────────────────
    const socket = new JobSocket(jobId, {
        onOpen: () => document.dispatchEvent(new CustomEvent('wm-socket', { detail: { online: true } })),
        onClose: () => document.dispatchEvent(new CustomEvent('wm-socket', { detail: { online: false } })),
        onLog: (entry) => {
            appendLine(entry);
            logCount.textContent = t('jd_log_lines', { n: logView.childElementCount });
        },
        onJob: (job, queue) => {
            if (job) state.job = job;
            if (queue) state.queue = queue;
            renderHead();
            renderQueue();
            renderDetails();
            renderTimeline();
            if (['succeeded', 'failed', 'canceled', 'lost'].includes(state.job?.status)) {
                loadResults();
            }
        },
        onError: (message) => toast(message, 'error'),
    });

    // 历史日志先循环翻页追平（>2000 条不再丢中段），再开实时通道
    (async () => {
        try {
            let since = 0;
            let count = 0;
            for (;;) {
                const page = await api.jobLogs(jobId, since, 2000);
                const items = page.items || [];
                items.forEach(appendLine);
                count += items.length;
                if (items.length) {
                    const lastSeq = items[items.length - 1].seq;
                    if (typeof lastSeq === 'number') since = lastSeq;
                }
                if (items.length < 2000) break;
            }
            // 用已见最大 seq 初始化，避免服务端 backlog 全量重发（双份渲染）
            socket.lastSeq = since;
            logCount.textContent = t('jd_log_lines', { n: count });
        } catch (error) {
            toast(error.message, 'error');
        }
        socket.connect();
        await loadJob();
        await loadQueue();
        await loadResults();
    })();

    const timer = setInterval(() => {
        loadQueue();
        loadResults();
    }, 5000);

    return () => {
        clearInterval(timer);
        socket.close();
    };
}

function kv(key, value) {
    return el('div', { class: 'kv-item' }, [
        el('div', { class: 'k', text: key }),
        el('div', { class: 'v', text: value === null || value === undefined || value === '' ? t('none_dash') : String(value) }),
    ]);
}
