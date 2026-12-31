import { workerDisplayName } from './prefs.js';
import { api } from './api.js';
import { el, relativeTime, statusBadge } from './ui.js';

if (location.hash.startsWith('#/')) location.replace('/app/' + location.hash);

const byId = id => document.getElementById(id);
api.contact().then(({ gitee_url, contact_email }) => {
    if (/^https?:\/\//i.test(gitee_url)) {
        byId('gitee').href = gitee_url;
        byId('gitee').hidden = false;
    }
    if (contact_email) {
        byId('contact').href = 'mailto:' + encodeURIComponent(contact_email);
        byId('contact').hidden = false;
    }
}).catch(() => {});

async function updateRecent() {
    const recent = byId('recent');
    const jobs = byId('jobs');
    try {
        const user = await api.me();
        byId('login').textContent = user.authenticated ? '个人中心' : '登录';
        byId('login').href = user.authenticated ? '/app/#/account' : '/app/#/login';
        recent.hidden = !user.authenticated;
        if (!user.authenticated) {
            jobs.replaceChildren();
            return;
        }
        recent.querySelector('h2').textContent = user.role === 'admin' ? '全站最近任务' : '我的最近任务';
        const { items } = await api.jobs({ limit: 3 });
        if (!items.length) {
            jobs.textContent = '暂无任务，点击“新建任务”即可开始。';
            return;
        }
        const focused = jobs.contains(document.activeElement) ? document.activeElement.href : null;
        jobs.replaceChildren(...items.map(job => {
            const id = encodeURIComponent(job.id);
            const href = '/app/#/jobs/' + id;
            const name = job.label || job.model_classes?.join('、') || '#' + job.id.slice(-8);
            const done = job.status === 'succeeded';
            return el('div', { class: 'job' }, [
                el('a', { href, title: name, text: name }),
                el('span', { text: job.requested_version ? 'Windchill ' + job.requested_version : workerDisplayName(job.worker_label) || '—' }),
                statusBadge(job.status),
                el('span', { text: relativeTime(job.created_at) }),
                el('a', { href: done ? api.downloadUrl(id) : href, text: done ? '下载结果' : '查看详情' }),
            ]);
        }));
        if (focused) [...jobs.querySelectorAll('a')].find(a => a.href === focused)?.focus({preventScroll: true});
    } catch {
        jobs.textContent = '任务加载失败，请刷新重试。';
    }
}

function machineRow(worker) {
    const row = document.createElement('div');
    row.className = 'row';
    const version = worker.capabilities?.wc_versions?.map(v => String(v).trim()).find(v => v && v !== '*');
    const status = worker.status === 'online' ? 'online' : worker.status === 'busy' ? 'busy' : 'offline';
    const label = workerDisplayName(worker.label) || worker.id;
    row.append(el('div', { class: 'machine' }, [
        el('b', { text: version ? 'Windchill ' + version : '未指定版本' }),
        el('span', { text: label }),
    ]));
    const badge = document.createElement('span');
    badge.className = status;
    badge.textContent = { online: '空闲', busy: '忙碌', offline: '离线' }[status];
    row.append(badge);
    return row;
}

const refresh = byId('refresh');
const machines = byId('machines');
const message = byId('message');
let previous;
async function update() {
    if (refresh.disabled) return;
    refresh.disabled = true;
    const recent = updateRecent();
    try {
        const stats = await api.stats();
        const { succeeded = 0, failed = 0 } = stats.jobs;
        const total = Object.values(stats.jobs).reduce((sum, count) => sum + count, 0);
        byId('total').textContent = total.toLocaleString();
        byId('rate').textContent = succeeded + failed ? (100 * succeeded / (succeeded + failed)).toFixed(1) + '%' : '—';
        byId('history').hidden = total === 0;
        const workers = stats.worker_list.filter(w => w.enabled);
        const snapshot = JSON.stringify(workers.map(w => [w.id, workerDisplayName(w.label), w.status, w.capabilities?.wc_versions]));
        if (snapshot !== previous) {
            machines.replaceChildren(...workers.map(machineRow));
            previous = snapshot;
        }
        byId('online').textContent = workers.filter(w => ['online', 'busy'].includes(w.status)).length;
        byId('running').textContent = stats.jobs.running || 0;
        byId('queued').textContent = stats.queue_depth;
        message.hidden = workers.length > 0;
        message.textContent = workers.length ? '' : '暂无启用的建模机，请联系管理员。';
    } catch {
        byId('history').hidden = true;
        previous = undefined;
        machines.replaceChildren();
        for (const id of ['online', 'running', 'queued']) byId(id).textContent = '—';
        message.hidden = false;
        message.textContent = '暂时无法获取状态，请点击刷新重试。';
    } finally {
        await recent;
        refresh.disabled = false;
    }
}
refresh.onclick = update;
update();
setInterval(() => { if (!document.hidden) update(); }, 15000);
