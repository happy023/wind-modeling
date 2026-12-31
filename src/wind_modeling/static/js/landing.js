import { getLocale, getLocalePreference, setLocale, t, workerDisplayName } from './prefs.js';
import { api } from './api.js';
import { el, relativeTime, showContactDialog, statusBadge } from './ui.js';

if (location.hash.startsWith('#/')) location.replace('/app/' + location.hash);

const byId = id => document.getElementById(id);
const locale = getLocale();
document.documentElement.lang = locale === 'zh' ? 'zh-CN' : 'en';
document.title = t('app_title');
document.querySelector('meta[name="description"]').content = t('home_description');
document.querySelector('#history .rate').title = t('home_formula');
for (const node of document.querySelectorAll('[data-i18n]')) node.textContent = t(node.dataset.i18n);

const language = byId('locale');
function syncLanguage() {
    language.value = getLocalePreference();
    if (getLocale() !== locale) location.reload();
}
language.onchange = () => {
    setLocale(language.value);
    syncLanguage();
};
window.addEventListener('languagechange', syncLanguage);
window.addEventListener('storage', syncLanguage);
window.addEventListener('pageshow', syncLanguage);
syncLanguage();

byId('contact-admin').addEventListener('click', showContactDialog);
api.contact().then(({ gitee_url }) => {
    if (/^https?:\/\//i.test(gitee_url)) {
        byId('gitee').href = gitee_url;
        byId('gitee').hidden = false;
    }
}).catch(() => {});

async function updateRecent() {
    const recent = byId('recent');
    const jobs = byId('jobs');
    try {
        const user = await api.me();
        byId('login').textContent = user.authenticated ? t('home_account') : t('login');
        byId('login').href = user.authenticated ? '/app/#/account' : '/app/#/login';
        recent.hidden = !user.authenticated;
        if (!user.authenticated) {
            jobs.replaceChildren();
            return;
        }
        recent.querySelector('h2').textContent = user.role === 'admin' ? t('home_site_jobs') : t('home_my_jobs');
        const { items } = await api.jobs({ limit: 3 });
        if (!items.length) {
            jobs.textContent = t('home_empty_jobs');
            return;
        }
        const focused = jobs.contains(document.activeElement) ? document.activeElement.href : null;
        jobs.replaceChildren(...items.map(job => {
            const id = encodeURIComponent(job.id);
            const href = '/app/#/jobs/' + id;
            const name = job.label || job.model_classes?.join(locale === 'zh' ? '、' : ', ') || '#' + job.id.slice(-8);
            const done = job.status === 'succeeded';
            return el('div', { class: 'job' }, [
                el('a', { href, title: name, text: name }),
                el('span', { text: job.requested_version ? 'Windchill ' + job.requested_version : workerDisplayName(job.worker_label) || '—' }),
                statusBadge(job.status),
                el('span', { text: relativeTime(job.created_at) }),
                el('a', { href: done ? api.downloadUrl(id) : href, text: done ? t('jd_download') : t('home_details') }),
            ]);
        }));
        if (focused) [...jobs.querySelectorAll('a')].find(a => a.href === focused)?.focus({preventScroll: true});
    } catch {
        jobs.textContent = t('home_jobs_error');
    }
}

function machineRow(worker) {
    const row = document.createElement('div');
    row.className = 'row';
    const version = worker.capabilities?.wc_versions?.map(v => String(v).trim()).find(v => v && v !== '*');
    const status = worker.status === 'online' ? 'online' : worker.status === 'busy' ? 'busy' : 'offline';
    const label = workerDisplayName(worker.label) || worker.id;
    row.append(el('div', { class: 'machine' }, [
        el('b', { text: version ? 'Windchill ' + version : t('home_unknown') }),
        el('span', { text: label }),
    ]));
    const badge = document.createElement('span');
    badge.className = status;
    badge.textContent = t(status === 'online' ? 'idle' : status);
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
        byId('total').textContent = total.toLocaleString(locale);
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
        message.textContent = workers.length ? '' : t('home_empty');
    } catch {
        byId('history').hidden = true;
        previous = undefined;
        machines.replaceChildren();
        for (const id of ['online', 'running', 'queued']) byId(id).textContent = '—';
        message.hidden = false;
        message.textContent = t('home_error');
    } finally {
        await recent;
        refresh.disabled = false;
    }
}
refresh.onclick = update;
update();
setInterval(() => { if (!document.hidden) update(); }, 15000);
