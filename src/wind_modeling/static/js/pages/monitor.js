/** 监控：队列水位、版本分布、节点负载、近期任务。 */

import api from '../api.js';
import { el, clear, toast, statusBadge, versionBadge, formatDuration, relativeTime, emptyState, confirmDialog } from '../ui.js';
import { isAdmin } from '../router.js';

export function renderMonitor(container) {
    const statHost = el('div', { class: 'grid grid-4', style: 'margin-bottom:16px' });
    const versionHost = el('div', { class: 'card-body' });
    const loadHost = el('div', { class: 'card-body' });
    const recentHost = el('div', { class: 'table-wrap' });

    container.append(
        statHost,
        el('div', { class: 'grid grid-2', style: 'margin-bottom:16px' }, [
            el('div', { class: 'card' }, [
                el('div', { class: 'card-head' }, [el('h3', { text: '各版本任务分布' })]),
                versionHost,
            ]),
            el('div', { class: 'card' }, [
                el('div', { class: 'card-head' }, [el('h3', { text: '节点负载' })]),
                loadHost,
            ]),
        ]),
        el('div', { class: 'card' }, [
            el('div', { class: 'card-head' }, [el('h2', { text: '最近任务' })]),
            recentHost,
        ]),
    );

    async function load() {
        try {
            const [stats, jobs] = await Promise.all([api.stats(), api.jobs({ limit: 12 })]);
            renderStats(stats);
            renderVersions(stats);
            renderLoads(stats);
            renderRecent(jobs);
        } catch (error) {
            toast(error.message, 'error');
        }
    }

    function renderStats(stats) {
        clear(statHost);
        const jobs = stats.jobs || {};
        const total = Object.values(jobs).reduce((sum, value) => sum + value, 0);
        const done = jobs.succeeded || 0;
        const failed = (jobs.failed || 0) + (jobs.lost || 0);
        const rate = total ? Math.round((done / total) * 100) : 0;

        statHost.append(
            card('队列水位', '▤', stats.queue_depth || 0, '等待空闲建模机的任务'),
            card('执行中', '▶', stats.active || 0, '含调度中与取消中'),
            card('成功率', '✓', `${rate}%`, `完成 ${done} / 失败 ${failed}`),
            card('调度 tick', '↻', stats.scheduler?.ticks ?? 0, `已派发 ${stats.scheduler?.dispatched_total ?? 0}`),
        );
    }

    function renderVersions(stats) {
        clear(versionHost);
        const byVersion = stats.by_version || {};
        const entries = Object.entries(byVersion);
        if (!entries.length) {
            versionHost.append(el('div', { class: 'faint', text: '暂无数据' }));
            return;
        }
        entries.forEach(([version, statuses]) => {
            const total = Object.values(statuses).reduce((sum, value) => sum + value, 0);
            versionHost.append(el('div', { style: 'margin-bottom:12px' }, [
                el('div', { class: 'progress-row' }, [
                    versionBadge(version === 'null' ? null : version, version === 'null' ? '自动' : version),
                    el('span', { class: 'spacer' }),
                    el('span', { class: 'mono faint', text: `共 ${total}` }),
                ]),
                el('div', { class: 'row row-wrap', style: 'margin-top:6px;gap:6px' },
                    Object.entries(statuses).map(([status, count]) => el('span', {
                        class: 'badge',
                        text: `${labelOf(status)} ${count}`,
                    }))),
            ]));
        });
    }

    function renderLoads(stats) {
        clear(loadHost);
        const workers = stats.worker_list || [];
        if (!workers.length) {
            loadHost.append(el('div', { class: 'faint', text: '暂无节点' }));
            return;
        }
        workers.forEach((worker) => {
            const busy = Boolean(worker.current_job_id);
            loadHost.append(el('div', { class: 'row', style: 'padding:6px 0' }, [
                el('span', { class: 'badge badge-dot badge-' + (busy ? 'primary' : 'success'), text: busy ? '忙碌' : '空闲' }),
                el('span', { text: worker.label || worker.id }),
                el('span', { class: 'spacer' }),
                el('span', { class: 'faint', text: (worker.capabilities?.wc_versions || []).join(', ') }),
                worker.current_job_id
                    ? el('a', { class: 'mono', href: `#/jobs/${worker.current_job_id}`, text: worker.current_job_id.slice(-8) })
                    : null,
            ]));
        });
    }

    function renderRecent(payload) {
        clear(recentHost);
        const items = payload?.items || [];
        if (!items.length) {
            recentHost.append(emptyState('暂无任务'));
            return;
        }
        const terminal = new Set(['succeeded', 'failed', 'canceled', 'lost']);
        recentHost.append(el('table', {}, [
            el('thead', {}, [el('tr', {}, ['任务', '状态', '版本', '建模机', '耗时', '创建', '操作']
                .map((title) => el('th', { text: title })))]),
            el('tbody', {}, items.map((job) => el('tr', {}, [
                el('td', {}, [el('a', { class: 'mono', href: `#/jobs/${job.id}`, text: job.id.slice(-8) })]),
                el('td', {}, [statusBadge(job.status)]),
                el('td', {}, [versionBadge(job.requested_version, job.version_label)]),
                el('td', { text: job.worker_label || '—' }),
                el('td', { class: 'num', text: formatDuration(job.duration_seconds ?? 0) }),
                el('td', { text: relativeTime(job.created_at) }),
                el('td', {}, [
                    isAdmin() && terminal.has(job.status)
                        ? el('button', {
                            class: 'btn btn-sm btn-danger',
                            text: '删除',
                            onclick: async () => {
                                const ok = await confirmDialog({
                                    title: '删除任务？',
                                    message: `将永久删除 ${job.id.slice(-8)} 及其上传/结果文件。`,
                                    danger: true,
                                    confirmText: '删除',
                                });
                                if (!ok) return;
                                try {
                                    await api.deleteJob(job.id);
                                    toast('已删除', 'success');
                                    load();
                                } catch (error) {
                                    toast(error.message, 'error');
                                }
                            },
                        })
                        : el('span', { class: 'faint', text: '—' }),
                ]),
            ]))),
        ]));
    }

    load();
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
}

function card(label, glyph, value, hint) {
    return el('div', { class: 'card stat' }, [
        el('div', { class: 'stat-icon', text: glyph }),
        el('div', {}, [
            el('div', { class: 'stat-value', text: String(value) }),
            el('div', { class: 'stat-label', text: label }),
            el('div', { class: 'faint', style: 'font-size:11px', text: hint }),
        ]),
    ]);
}

function labelOf(status) {
    return {
        draft: '草稿', queued: '排队', dispatching: '调度', running: '执行',
        canceling: '取消', canceled: '已取消', succeeded: '完成', failed: '失败', lost: '失联',
    }[status] || status;
}