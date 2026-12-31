import api from '../api.js';
import { el, toast, confirmDialog } from '../ui.js';
import { getLocale } from '../prefs.js';
import { isAdmin, navigate } from '../router.js';

const tr = (zh, en) => getLocale() === 'en' ? en : zh;
const box = (cls, ...children) => el('div', { class: cls }, children);
const note = text => el('small', { class: 'muted', text });
const button = (text, onclick, active = false) => el('button', {
    type: 'button', class: 'btn btn-sm ' + (active ? 'btn-primary' : 'btn-ghost'), text, onclick,
});
const tabs = (options, value, select) => box('ops-row', ...options.map(([key, title]) =>
    button(title, () => select(key), key === value)));

const groups = [
    ['并发与请求', 'Traffic', {
        running_total: ['全局并发', 'Global concurrency'], queue_total: ['全局排队', 'Global queue'],
        queue_worker: ['单机排队', 'Per-worker queue'], api_minute: ['API / IP / 分钟', 'API / IP / minute'],
        ip_minute: ['提交 / IP / 分钟', 'Submissions / IP / minute'], ip_day: ['提交 / IP / 24h', 'Submissions / IP / 24h'],
        request_kib: ['请求上限 KiB', 'Request limit KiB'], login_attempts: ['登录次数', 'Login attempts'],
        login_seconds: ['登录窗口 秒', 'Login window (s)'], register_attempts: ['注册次数', 'Registration attempts'],
        register_seconds: ['注册窗口 秒', 'Registration window (s)'],
    }],
    ['角色限额', 'Roles', {
        running: ['并发任务', 'Concurrent jobs'], queued: ['排队任务', 'Queued jobs'],
        minute: ['提交 / 分钟', 'Submissions / minute'], hour: ['提交 / 小时', 'Submissions / hour'],
        day: ['提交 / 24h', 'Submissions / 24h'], files: ['文件数', 'Files'],
        file_kib: ['单文件 KiB', 'File size KiB'], total_kib: ['合计 KiB', 'Total KiB'], timeout: ['超时 秒', 'Timeout (s)'],
    }],
    ['本机资源', 'Resources', {
        cpu_percent: ['CPU %', 'CPU %'], memory_mib: ['任务内存 MiB', 'Job memory MiB'],
        heap_mib: ['Java 堆 MiB', 'Java heap MiB'], tasks_max: ['进程与线程数', 'Processes and threads'],
        work_mib: ['工作目录 MiB', 'Working directory MiB'], poll_seconds: ['检查间隔 秒', 'Check interval (s)'],
        log_lines: ['日志行数', 'Log lines'], line_chars: ['每行字符', 'Characters per line'],
    }],
    ['磁盘与保留期', 'Retention', {
        disk_warn: ['预警 %', 'Warn %'], disk_clean: ['清理 %', 'Cleanup %'], disk_stop: ['停止接单 %', 'Stop submissions %'],
        min_free_mib: ['最小空闲 MiB', 'Min free MiB'], pressure_seconds: ['高压检查 秒', 'Pressure check (s)'],
        sweep_seconds: ['清理间隔 秒', 'Sweep interval (s)'], audit_days: ['提交审计 天', 'Submit audit (days)'],
    }],
];
const retention = {
    source_hours: ['源码 h', 'Source (h)'], result_hours: ['结果 h', 'Results (h)'],
    log_hours: ['日志 h', 'Logs (h)'], record_hours: ['记录 h', 'Records (h)'],
};
const roles = [['guest', '游客', 'Guest'], ['user', '用户', 'User'], ['admin', '管理员', 'Admin']];
const zero = new Set(['minute','hour','day','ip_minute','ip_day','min_free_mib','source_hours','result_hours','log_hours']);

export function renderSecurity(host) {
    if (!isAdmin()) return navigate('workbench');
    const page = box('ops');
    host.append(page);
    let state, draft, group = 0;
    function load(data) {
        state = data;
        draft = { ...data.values };
        draw();
    }
    const changes = () => Object.fromEntries(Object.entries(draft).filter(([k,v]) => state.values[k] !== v));
    async function save() {
        const delta = changes();
        const risky = Object.keys(delta).some(k => k.endsWith('_hours') || k.startsWith('disk_') || k === 'audit_days');
        const message = Object.keys(delta).map(k => k + ' ' + state.values[k] + ' → ' + delta[k]).join(' · ');
        if (!await confirmDialog({ title: tr('保存安全配置？','Save security settings?'), danger: risky,
            message: (risky ? tr('清理策略可能删除已有文件和记录。','Cleanup may delete existing data. ') : '') + message })) return;
        try {
            load(await api.savePolicy(state.revision, delta));
            toast(tr('配置已保存','Settings saved'), 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
    function draw() {
        const submit = button('', save, true);
        function update() {
            const count = Object.keys(changes()).length;
            submit.textContent = tr('保存更改','Save') + ' (' + count + ')';
            submit.disabled = !count || Object.values(draft).some(v => v === null);
        }
        function field(k, label, prefix = '') {
            const key = prefix + k;
            const input = el('input', { type:'number', required:true, name:key, value:draft[key],
                min:zero.has(k) ? 0 : 1, max:k === 'audit_days' ? 36500 : 10000000, oninput: () => {
                    draft[key] = input.validity.valid ? input.valueAsNumber : null;
                    wrap.classList.toggle('overridden', draft[key] !== state.base[key]);
                    update();
                } });
            const wrap = el('label', { class:'ops-field' }, [
                tr(label[0], label[1]), input, note(tr('部署值 ','Base ') + state.base[key]),
            ]);
            wrap.classList.toggle('overridden', draft[key] !== state.base[key]);
            return wrap;
        }
        const body = box('ops-body');
        if (group !== 1) body.append(box('ops-fields', ...Object.entries(groups[group][2]).map(([k,l]) => field(k,l))));
        if (group === 1 || group === 3) {
            const fields = group === 1 ? groups[1][2] : retention;
            body.append(box('ops-roles', ...roles.map(([role, title, enTitle]) =>
                box('ops-role', el('strong',{text:tr(title, enTitle)}), ...Object.entries(fields).map(([k,l]) => field(k,l,role+'.'))))));
        }
        update();
        page.replaceChildren(box('card',
            box('card-head ops-row', tabs(groups.map(([a,b],i) => [i,tr(a,b)]), group, i => { group=i; draw(); }),
                box('ops-row ops-right', button(tr('撤销','Undo'), () => load(state)),
                    button(tr('全部恢复部署值','Reset all to base'), () => { draft={...state.base}; draw(); }), submit)),
            body),
            note(tr('紫色边框表示覆盖部署值。保存后新请求生效，上传仍受服务器上限约束。提交频率填 0 表示不限，保留期填 0 表示可立即清理。',
                'Purple borders mark overrides. New requests use saved limits. Server upload caps still apply. Zero disables submission quotas or allows immediate cleanup for retention.')));
    }
    api.policy().then(load).catch(e => toast(e.message,'error'));
    return () => {};
}

export function renderStats(host) {
    if (!isAdmin()) return navigate('workbench');
    const page = box('ops');
    host.append(page);
    let request = 0;
    const panel = (title, content) => box('card', box('card-head', el('h3',{text:title})), content);
    const metric = (label, value) => box('card ops-metric', note(label), el('strong',{text:value.toLocaleString()}));
    const list = rows => box('ops-list', ...(rows.length ? rows.map(([label,n]) =>
        box('ops-row', label, el('b',{class:'ops-right', text:n}))) : [note(tr('暂无数据','No data'))]));
    async function show(days) {
        const id = ++request;
        try {
            const data = await api.visitStats(days);
            if (id !== request) return;
            const names = new Intl.DisplayNames([getLocale()], {type:'region'});
            const visitors = box('ops-body');
            async function loadVisitors(index) {
                try {
                    const {rows, more} = await api.visitors(days,index);
                    if (id !== request) return;
                    const headers = ['IP',tr('地区','Region'),'PV',tr('活跃天数','Active days'),tr('最近访问','Last visit')];
                    const row = (values, tag) => el('tr',{},values.map(text => el(tag,{text})));
                    const table = el('table',{},[
                        el('thead',{},row(headers,'th')),
                        el('tbody',{},rows.map(([ip,code,pv,count,last]) => row([ip,
                            code === 'unknown' ? tr('未知或内网','Unknown / private') : names.of(code),
                            pv,count,last],'td'))),
                    ]);
                    const prev = button(tr('上一页','Previous'),()=>loadVisitors(index-1));
                    const next = button(tr('下一页','Next'),()=>loadVisitors(index+1));
                    prev.disabled = index === 1;
                    next.disabled = !more;
                    visitors.replaceChildren(rows.length ? box('table-wrap',table) : note(tr('暂无记录','No records')),
                        box('ops-row',note(tr('仅显示已记录原始 IP 的访问','Only visits with recorded IPs')),
                            box('ops-row ops-right',prev,String(index),next)));
                } catch(e) { toast(e.message,'error'); }
            }
            loadVisitors(1);
            const max = Math.max(1, ...data.trend.map(row => row[1]));
            const bars = data.trend.map(([day,pv,uv],i) => {
                const bar = (n,cls) => el('i',{class:cls, style:'height:'+100*n/max+'%'});
                const title = day + ' · PV ' + pv + ' · UV ' + uv;
                return el('div',{class:'ops-day', title, 'aria-label':title, tabindex:0},[
                    note(data.trend.length <= 7 || pv === max ? String(pv) : ''),
                    box('ops-bars', bar(pv,'pv'), bar(uv,'uv')),
                    note(data.trend.length <= 7 || i % 5 === 0 || i === data.trend.length-1 ? day.slice(5) : ''),
                ]);
            });
            const jobs = Object.values(data.states).reduce((a,b) => a+b,0);
            const labels = {
                succeeded: ['成功', 'Succeeded'], failed: ['失败', 'Failed'], canceled: ['取消', 'Canceled'],
                running: ['运行中', 'Running'], queued: ['排队中', 'Queued'], lost: ['失联', 'Lost'],
            };
            page.replaceChildren(
                box('ops-row', tabs([[1,tr('今天','Today')],[7,tr('近 7 天','7 days')],[30,tr('近 30 天','30 days')],[0,tr('全部','All time')]], days, show),
                    note('UTC+8'), button(tr('刷新','Refresh'), () => show(days))),
                box('ops-metrics', metric(tr('独立访客 IP','Unique IPs'),data.uv), metric(tr('浏览量 PV','Page views'),data.pv),
                    metric(tr('注册账号总数','Accounts'),data.users), metric(tr('新增账号','New accounts'),data.new),
                    metric(tr('建模任务','Jobs'),jobs), metric(tr('成功任务','Succeeded'),data.states.succeeded || 0)),
                panel(tr('访问趋势','Traffic'), box('ops-body',
                    box('ops-row', el('b',{class:'ops-pv',text:'● PV'}),el('b',{class:'ops-uv',text:'● UV'})),
                    box('ops-chart', ...bars))),
                panel(tr('访问清单','Visitors'), visitors),
                box('ops-breakdown',
                    panel(tr('国家或地区 · UV','Country or region · UV'), list(data.regions.map(([code,,uv]) =>
                        [code === 'unknown' ? tr('未知或内网','Unknown / private') : names.of(code),uv]))),
                    panel(tr('建模版本','Versions'),list(data.versions)),
                    panel(tr('任务状态','Job status'),list(Object.entries(data.states).map(([s,n]) => {
                        const label = labels[s];
                        return [label ? tr(label[0], label[1]) : s, n];
                    })))),
                note(tr('仅统计上线后的首页和控制台文档访问。UV 按所选时段 IP 去重，地区为离线估算。任务按创建时间统计，仅含尚未清理的记录。',
                    'Counts landing and console document loads since rollout. UV counts distinct IPs per period. Regions are estimated offline. Jobs include retained records by creation date.')),
                data.geo ? '' : note(tr('地区库不可用','Region database unavailable')));
        } catch (e) { toast(e.message,'error'); }
    }
    show(7);
    return () => { request++; };
}
