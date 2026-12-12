/** 管理员：用户列表、禁/启、改角色、重置密码、编资料。 */

import api from '../api.js';
import { el, clear, toast, confirmDialog, emptyState } from '../ui.js';
import { isAdmin, navigate } from '../router.js';
import { t } from '../prefs.js';

export function renderUsers(container) {
    if (!isAdmin()) {
        navigate('workbench');
        toast(t('admin_only'), 'error');
        return () => {};
    }

    const tableHost = el('div', { class: 'table-wrap' });
    container.append(
        el('div', { class: 'card' }, [
            el('div', { class: 'card-head' }, [el('h2', { text: t('user_mgmt') })]),
            tableHost,
        ]),
    );

    async function load() {
        try {
            const rows = await api.users();
            renderTable(rows);
        } catch (error) {
            toast(error.message, 'error');
        }
    }

    function renderTable(rows) {
        clear(tableHost);
        if (!rows.length) {
            tableHost.append(emptyState(t('no_users')));
            return;
        }
        const thead = el('tr', {}, [
            el('th', { text: t('username') }),
            el('th', { text: t('display_name') }),
            el('th', { text: t('email') }),
            el('th', { text: t('role') }),
            el('th', { text: t('status') }),
            el('th', { text: t('inviter') }),
            el('th', { text: t('invite_code') }),
            el('th', { text: t('invited_users') }),
            el('th', { text: t('created_at') }),
            el('th', { text: t('actions') }),
        ]);
        const tbody = el('tbody');
        rows.forEach((row) => {
            const invited = Array.isArray(row.invited_users) ? row.invited_users : [];
            const invitedLabel = invited.length
                ? invited.join(', ') + (row.invites_issued > invited.length ? '…' : '')
                : (row.invites_issued ? t('invites_issued', { n: row.invites_issued }) : t('none_dash'));
            tbody.append(el('tr', {}, [
                el('td', { class: 'mono', text: row.username }),
                el('td', { text: row.display_name || t('none_dash') }),
                el('td', { text: row.email || t('none_dash') }),
                el('td', { text: row.role }),
                el('td', {
                    text: row.disabled ? t('disabled') : t('enabled'),
                    class: row.disabled ? 'badge badge-danger' : 'badge badge-success',
                }),
                el('td', { text: row.invited_by || t('none_dash') }),
                el('td', { class: 'mono', text: row.invite_code || t('none_dash') }),
                el('td', {
                    class: 'faint',
                    title: invited.length ? t('invites_issued_title', { n: row.invites_issued || 0 }) : '',
                    text: invitedLabel,
                }),
                el('td', { class: 'faint', text: (row.created_at || '').slice(0, 19).replace('T', ' ') }),
                el('td', {}, [actionGroup(row)]),
            ]));
        });
        tableHost.append(el('table', { class: 'table' }, [el('thead', {}, [thead]), tbody]));
    }

    function actionGroup(row) {
        const wrap = el('div', { class: 'row', style: 'gap:6px;flex-wrap:wrap' });
        wrap.append(
            el('button', {
                class: 'btn btn-ghost btn-sm',
                type: 'button',
                text: row.disabled ? t('enable') : t('disable'),
                onclick: async () => {
                    const ok = await confirmDialog({
                        title: row.disabled ? t('enable') : t('disable'),
                        message: `${row.username}`,
                    });
                    if (!ok) return;
                    try {
                        await api.patchUser(row.id, { disabled: !row.disabled });
                        toast(t('saved'), 'success');
                        load();
                    } catch (error) {
                        toast(error.message, 'error');
                    }
                },
            }),
            el('button', {
                class: 'btn btn-ghost btn-sm',
                type: 'button',
                text: row.role === 'admin' ? t('make_user') : t('make_admin'),
                onclick: async () => {
                    const next = row.role === 'admin' ? 'user' : 'admin';
                    try {
                        await api.patchUser(row.id, { role: next });
                        toast(t('saved'), 'success');
                        load();
                    } catch (error) {
                        toast(error.message, 'error');
                    }
                },
            }),
            el('button', {
                class: 'btn btn-ghost btn-sm',
                type: 'button',
                text: t('reset_password'),
                onclick: async () => {
                    const pwd = window.prompt(t('new_password'));
                    if (!pwd) return;
                    try {
                        await api.resetUserPassword(row.id, pwd);
                        toast(t('password_changed'), 'success');
                    } catch (error) {
                        toast(error.message, 'error');
                    }
                },
            }),
            el('button', {
                class: 'btn btn-ghost btn-sm',
                type: 'button',
                text: t('edit'),
                onclick: async () => {
                    const display_name = window.prompt(t('display_name'), row.display_name || '');
                    if (display_name === null) return;
                    const email = window.prompt(t('email'), row.email || '');
                    if (email === null) return;
                    try {
                        await api.patchUser(row.id, { display_name, email });
                        toast(t('saved'), 'success');
                        load();
                    } catch (error) {
                        toast(error.message, 'error');
                    }
                },
            }),
        );
        return wrap;
    }

    load();
    return () => {};
}
