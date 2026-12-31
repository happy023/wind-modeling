/** 任务列表：筛选 + 分页 + 快捷操作。 */

import api from '../api.js';
import { store } from '../router.js';
import {
    el, clear, toast, statusBadge, versionBadge, formatDuration, relativeTime, formatTime,
    confirmDialog, stepBar, emptyState, formatBytes,
} from '../ui.js';
import { t, workerDisplayName } from '../prefs.js';

function filters() {
    return [
        { key: '', label: t('jobs_all') },
        { key: 'queued,dispatching,running,canceling', label: t('jobs_active') },
        { key: 'succeeded', label: t('jobs_done') },
        { key: 'failed,lost', label: t('jobs_failed') },
        { key: 'draft', label: t('jobs_draft') },
    ];
}

export function renderJobs(container) {
    const state = { status: '', version: '', keyword: '', limit: 50, offset: 0, data: null };

    const chips = el('div', { class: 'filters' });
    filters().forEach((filter) => {
        const chip = el('button', {
            class: `chip ${filter.key === state.status ? 'active' : ''}`,
            text: filter.label,
            onclick: () => {
                state.status = filter.key;
                state.offset = 0;
                chips.querySelectorAll('.chip').forEach((node) => node.classList.remove('active'));
                chip.classList.add('active');
                load();
            },
        });
        chips.append(chip);
    });

    const versionSelect = el('select', {
        onchange: (event) => {
            state.version = event.target.value;
            state.offset = 0;
            load();
        },
    }, [
        el('option', { value: '', text: t('jobs_all_versions') }),
        ...store.versions.map((item) =>
            el('option', { value: item.version, text: `Windchill ${item.version}` }),
        ),
    ]);

    const search = el('input', {
        type: 'search',
        placeholder: t('jobs_search_ph'),
        oninput: (event) => {
            state.keyword = event.target.value.trim();
            state.offset = 0;
            debounceLoad();
        },
    });

    const counter = el('span', { class: 'sub', id: 'jobs-count' });
    const tableWrap = el('div', { class: 'table-wrap', id: 'jobs-table' });
    const tableHost = el('div', { class: 'card' }, [
        el('div', { class: 'card-head' }, [
            el('h2', { text: t('jobs_title') }),
            el('span', { class: 'spacer' }),
            counter,
        ]),
        tableWrap,
    ]);

    container.append(
        el('div', { class: 'filters' }, [
            chips,
            el('span', { class: 'spacer' }),
            versionSelect,
            search,
            el('button', { class: 'btn btn-ghost btn-sm', text: t('refresh'), onclick: () => load() }),
        ]),
        tableHost,
    );

    let searchTimer = null;
    let loadSeq = 0;
    let aborted = false;
    function debounceLoad() {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(load, 350);
    }

    async function load() {
        const seq = ++loadSeq;
        try {
            const data = await api.jobs({
                status: state.status,
                version: state.version,
                q: state.keyword,
                limit: state.limit,
                offset: state.offset,
            });
            // 序号防护：轮询与筛选/翻页的乱序响应丢弃；页面卸载后不再渲染
            if (aborted || seq !== loadSeq) return;
            state.data = data;
            render();
        } catch (error) {
            if (!aborted && seq === loadSeq) toast(error.message, 'error');
        }
    }

    function render() {
        const host = tableWrap;
        clear(host);

        const items = state.data?.items || [];
        counter.textContent = t('jobs_total', { n: state.data?.total ?? 0 });
        if (!items.length) {
            host.append(emptyState(t('jobs_empty')));
            return;
        }

        const headers = [
            t('col_job'), t('col_status'), t('col_version'), t('col_progress'), t('col_worker'),
            t('col_creator'), t('col_files'), t('col_duration'), t('col_created'), t('col_actions'),
        ];
        const table = el('table', {}, [
            el('thead', {}, [el('tr', {}, headers.map((title) => el('th', { text: title })))]),
            el('tbody', {}, items.map((job) => renderRow(job))),
        ]);
        host.append(table);

        host.append(el('div', { class: 'row', style: 'padding:12px 14px' }, [
            el('button', {
                class: 'btn btn-sm btn-ghost',
                text: t('prev_page'),
                disabled: state.offset === 0,
                onclick: () => {
                    state.offset = Math.max(0, state.offset - state.limit);
                    load();
                },
            }),
            el('span', { class: 'faint', text: `${state.offset + 1} - ${state.offset + items.length}` }),
            el('span', { class: 'spacer' }),
            el('button', {
                class: 'btn btn-sm btn-ghost',
                text: t('next_page'),
                disabled: state.offset + state.limit >= (state.data?.total ?? 0),
                onclick: () => {
                    state.offset += state.limit;
                    load();
                },
            }),
        ]));
    }

    function renderRow(job) {
        const actions = [];
        if (['queued', 'draft'].includes(job.status)) {
            actions.push(el('button', {
                class: 'btn btn-sm btn-ghost',
                text: t('cancel_job'),
                onclick: async () => {
                    const ok = await confirmDialog({
                        title: t('cancel_job_title'),
                        message: t('cancel_job_msg', { id: job.id.slice(-8) }),
                        danger: true,
                        confirmText: t('cancel_job_confirm'),
                    });
                    if (!ok) return;
                    try {
                        await api.cancelJob(job.id);
                        toast(t('canceled_ok'), 'success');
                        load();
                    } catch (error) {
                        toast(error.message, 'error');
                    }
                },
            }));
        }
        const canRetry = ['failed', 'lost', 'succeeded', 'canceled'].includes(job.status);
        actions.push(el('button', {
            class: 'btn btn-sm btn-soft',
            text: t('retry'),
            disabled: canRetry ? null : true,
            title: canRetry ? '' : t('retry_disabled_title'),
            onclick: async () => {
                if (!canRetry) return;
                try {
                    await api.retryJob(job.id);
                    toast(t('retried'), 'success');
                    load();
                } catch (error) {
                    toast(error.message, 'error');
                }
            },
        }));
        actions.push(el('a', { class: 'btn btn-sm btn-primary', href: `#/jobs/${job.id}`, text: t('detail') }));

        return el('tr', {}, [
            el('td', {
                class: 'mono',
                text: job.id.slice(-8),
                title: job.label || job.id,
            }),
            el('td', {}, [
                statusBadge(job.status),
                job.cancel_requested ? el('div', { class: 'faint', text: t('cancel_pending') }) : null,
            ]),
            el('td', {}, [versionBadge(job.requested_version, job.version_label)]),
            el('td', {}, [stepBar(job.step, job.status)]),
            el('td', { text: workerDisplayName(job.worker_label) || t('none_dash') }),
            el('td', { text: job.submitted_by || t('none_dash') }),
            el('td', { class: 'num', text: `${job.file_count} / ${formatBytes(job.input_bytes)}` }),
            el('td', { class: 'num', text: formatDuration(job.duration_seconds ?? 0) }),
            el('td', { title: formatTime(job.created_at), text: relativeTime(job.created_at) }),
            el('td', {}, [el('div', { class: 'row' }, actions)]),
        ]);
    }

    load();
    const pollTimer = setInterval(load, 5000);
    return () => {
        aborted = true;
        clearInterval(pollTimer);
        clearTimeout(searchTimer);
    };
}
