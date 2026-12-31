/** 监控：队列水位、版本分布、节点负载、近期任务。 */

import api from '../api.js';
import { el, clear, toast, statusBadge, versionBadge, formatDuration, relativeTime, emptyState, confirmDialog } from '../ui.js';
import { isAdmin } from '../router.js';
import { t, workerDisplayName } from '../prefs.js';

export function renderMonitor(container) {
    const statHost = el('div', { class: 'grid grid-4', style: 'margin-bottom:16px' });
    const versionHost = el('div', { class: 'card-body' });
    const loadHost = el('div', { class: 'card-body' });
    const recentHost = el('div', { class: 'table-wrap' });

    container.append(
        statHost,
        el('div', { class: 'grid grid-2', style: 'margin-bottom:16px' }, [
            el('div', { class: 'card' }, [
                el('div', { class: 'card-head' }, [el('h3', { text: t('mon_by_version') })]),
                versionHost,
            ]),
            el('div', { class: 'card' }, [
                el('div', { class: 'card-head' }, [el('h3', { text: t('mon_node_load') })]),
                loadHost,
            ]),
        ]),
        el('div', { class: 'card' }, [
            el('div', { class: 'card-head' }, [el('h2', { text: t('mon_recent') })]),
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
            card(t('mon_queue_depth'), '▤', stats.queue_depth || 0, t('mon_queue_hint')),
            card(t('mon_active'), '▶', stats.active || 0, t('mon_active_hint')),
            card(t('mon_success_rate'), '✓', `${rate}%`, t('mon_success_hint', { done, failed })),
            card(t('mon_sched_tick'), '↻', stats.scheduler?.ticks ?? 0, t('mon_sched_hint', {
                n: stats.scheduler?.dispatched_total ?? 0,
            })),
        );
    }

    function renderVersions(stats) {
        clear(versionHost);
        const byVersion = stats.by_version || {};
        const entries = Object.entries(byVersion);
        if (!entries.length) {
            versionHost.append(el('div', { class: 'faint', text: t('mon_no_data') }));
            return;
        }
        entries.forEach(([version, statuses]) => {
            const total = Object.values(statuses).reduce((sum, value) => sum + value, 0);
            versionHost.append(el('div', { style: 'margin-bottom:12px' }, [
                el('div', { class: 'progress-row' }, [
                    versionBadge(version === 'null' ? null : version, version === 'null' ? t('auto') : version),
                    el('span', { class: 'spacer' }),
                    el('span', { class: 'mono faint', text: t('wb_total_n', { n: total }) }),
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
            loadHost.append(el('div', { class: 'faint', text: t('mon_no_nodes') }));
            return;
        }
        workers.forEach((worker) => {
            const busy = Boolean(worker.current_job_id);
            loadHost.append(el('div', { class: 'row', style: 'padding:6px 0' }, [
                el('span', {
                    class: 'badge badge-dot badge-' + (busy ? 'primary' : 'success'),
                    text: busy ? t('busy') : t('idle'),
                }),
                el('span', { text: workerDisplayName(worker.label) || worker.id }),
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
            recentHost.append(emptyState(t('mon_no_jobs')));
            return;
        }
        const terminal = new Set(['succeeded', 'failed', 'canceled', 'lost']);
        const headers = [
            t('col_job'), t('col_status'), t('col_version'), t('col_worker'),
            t('col_duration'), t('col_created_short'), t('col_actions'),
        ];
        recentHost.append(el('table', {}, [
            el('thead', {}, [el('tr', {}, headers.map((title) => el('th', { text: title })))]),
            el('tbody', {}, items.map((job) => el('tr', {}, [
                el('td', {}, [el('a', { class: 'mono', href: `#/jobs/${job.id}`, text: job.id.slice(-8) })]),
                el('td', {}, [statusBadge(job.status)]),
                el('td', {}, [versionBadge(job.requested_version, job.version_label)]),
                el('td', { text: workerDisplayName(job.worker_label) || t('none_dash') }),
                el('td', { class: 'num', text: formatDuration(job.duration_seconds ?? 0) }),
                el('td', { text: relativeTime(job.created_at) }),
                el('td', {}, [
                    isAdmin() && terminal.has(job.status)
                        ? el('button', {
                            class: 'btn btn-sm btn-danger',
                            text: t('delete'),
                            onclick: async () => {
                                const ok = await confirmDialog({
                                    title: t('mon_delete_title'),
                                    message: t('mon_delete_msg', { id: job.id.slice(-8) }),
                                    danger: true,
                                    confirmText: t('delete'),
                                });
                                if (!ok) return;
                                try {
                                    await api.deleteJob(job.id);
                                    toast(t('deleted'), 'success');
                                    load();
                                } catch (error) {
                                    toast(error.message, 'error');
                                }
                            },
                        })
                        : el('span', { class: 'faint', text: t('none_dash') }),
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
    const shortKeys = {
        draft: 'job_draft',
        queued: 'job_queued_short',
        dispatching: 'job_dispatching_short',
        running: 'job_running_short',
        canceling: 'job_canceling_short',
        canceled: 'job_canceled',
        succeeded: 'job_succeeded_short',
        failed: 'job_failed',
        lost: 'job_lost',
    };
    return t(shortKeys[status] || `job_${status}`) || status;
}
