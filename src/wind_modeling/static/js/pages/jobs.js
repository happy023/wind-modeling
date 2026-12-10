/** 任务列表：筛选 + 分页 + 快捷操作。 */

import api from '../api.js';
import { store } from '../router.js';
import {
    el, clear, toast, statusBadge, versionBadge, formatDuration, relativeTime, formatTime,
    confirmDialog, stepBar, emptyState, formatBytes,
} from '../ui.js';

const FILTERS = [
    { key: '', label: '全部' },
    { key: 'queued,dispatching,running,canceling', label: '进行中' },
    { key: 'succeeded', label: '已完成' },
    { key: 'failed,lost', label: '失败' },
    { key: 'draft', label: '草稿' },
];

export function renderJobs(container) {
    const state = { status: '', version: '', keyword: '', limit: 50, offset: 0, data: null };

    const chips = el('div', { class: 'filters' });
    FILTERS.forEach((filter) => {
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
        el('option', { value: '', text: '全部版本' }),
        ...store.versions.map((item) =>
            el('option', { value: item.version, text: `WC ${item.version}` }),
        ),
    ]);

    const search = el('input', {
        type: 'search',
        placeholder: '搜索任务 ID / 备注 / 提交人',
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
            el('h2', { text: '任务' }),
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
            el('button', { class: 'btn btn-ghost btn-sm', text: '刷新', onclick: () => load() }),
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
        counter.textContent = `共 ${state.data?.total ?? 0} 条`;
        if (!items.length) {
            host.append(emptyState('没有符合条件的任务'));
            return;
        }

        const table = el('table', {}, [
            el('thead', {}, [el('tr', {}, [
                '任务', '状态', '版本', '进度', '建模机', '创建人', '文件', '耗时', '创建时间', '操作',
            ].map((title) => el('th', { text: title })))]),
            el('tbody', {}, items.map((job) => renderRow(job))),
        ]);
        host.append(table);

        host.append(el('div', { class: 'row', style: 'padding:12px 14px' }, [
            el('button', {
                class: 'btn btn-sm btn-ghost',
                text: '上一页',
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
                text: '下一页',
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
                text: '取消',
                onclick: async () => {
                    const ok = await confirmDialog({
                        title: '取消任务？',
                        message: `任务 ${job.id.slice(-8)} 将被取消。`,
                        danger: true,
                        confirmText: '取消任务',
                    });
                    if (!ok) return;
                    try {
                        await api.cancelJob(job.id);
                        toast('已取消', 'success');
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
            text: '重新执行',
            disabled: canRetry ? null : true,
            title: canRetry ? '' : '任务结束后才能重新执行',
            onclick: async () => {
                if (!canRetry) return;
                try {
                    await api.retryJob(job.id);
                    toast('已重新入队', 'success');
                    load();
                } catch (error) {
                    toast(error.message, 'error');
                }
            },
        }));
        actions.push(el('a', { class: 'btn btn-sm btn-primary', href: `#/jobs/${job.id}`, text: '详情' }));

        return el('tr', {}, [
            el('td', {
                class: 'mono',
                text: job.id.slice(-8),
                title: job.label || job.id,
            }),
            el('td', {}, [
                statusBadge(job.status),
                job.cancel_requested ? el('div', { class: 'faint', text: '取消请求中' }) : null,
            ]),
            el('td', {}, [versionBadge(job.requested_version, job.version_label)]),
            el('td', {}, [stepBar(job.step, job.status)]),
            el('td', { text: job.worker_label || '—' }),
            el('td', { text: job.submitted_by || '—' }),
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