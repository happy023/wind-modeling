/** 登录 / 注册 / 邀请。 */

import api from '../api.js';
import { el, toast } from '../ui.js';
import { navigate } from '../router.js';
import { t } from '../prefs.js';

/** 邀请落地页绝对地址（避开 pathname 与 /# 拼成 //#）。 */
function inviteLink(code) {
    return `${location.protocol}//${location.host}/#/register?code=${encodeURIComponent(code)}`;
}

function codeFromUrl() {
    const fromHash = new URLSearchParams((location.hash.split('?')[1] || '')).get('code');
    if (fromHash) return fromHash;
    return new URLSearchParams(location.search).get('code') || '';
}

export function renderLogin(container) {
    const username = el('input', { type: 'text', autocomplete: 'username', placeholder: t('username') });
    const password = el('input', { type: 'password', autocomplete: 'current-password', placeholder: t('password') });
    container.append(
        el('div', { class: 'card', style: 'max-width:420px;margin:24px auto' }, [
            el('div', { class: 'card-head' }, [el('h2', { text: t('login') })]),
            el('div', { class: 'card-body' }, [
                el('div', { class: 'field' }, [el('label', { text: t('username') }), username]),
                el('div', { class: 'field' }, [el('label', { text: t('password') }), password]),
                el('div', { class: 'row', style: 'gap:8px;margin-top:12px' }, [
                    el('button', {
                        class: 'btn btn-primary',
                        text: t('login'),
                        onclick: async () => {
                            try {
                                await api.login(username.value.trim(), password.value);
                                toast(t('login_ok'), 'success');
                                document.dispatchEvent(new CustomEvent('wm-auth'));
                                navigate('workbench');
                            } catch (error) {
                                toast(error.message, 'error');
                            }
                        },
                    }),
                    el('a', { href: '#/workbench', class: 'btn btn-ghost', text: t('continue_guest') }),
                ]),
            ]),
        ]),
    );
}

export function renderRegister(container, params = []) {
    const codeInput = el('input', {
        type: 'text',
        value: codeFromUrl(),
        placeholder: t('invite_code'),
    });
    const username = el('input', { type: 'text', autocomplete: 'username', placeholder: t('username') });
    const password = el('input', { type: 'password', autocomplete: 'new-password', placeholder: t('password') });
    container.append(
        el('div', { class: 'card', style: 'max-width:420px;margin:24px auto' }, [
            el('div', { class: 'card-head' }, [el('h2', { text: t('register_title') })]),
            el('div', { class: 'card-body' }, [
                el('div', { class: 'field' }, [el('label', { text: t('invite_code') }), codeInput]),
                el('div', { class: 'field' }, [el('label', { text: t('username') }), username]),
                el('div', { class: 'field' }, [el('label', { text: t('password') }), password]),
                el('button', {
                    class: 'btn btn-primary',
                    style: 'margin-top:12px',
                    text: t('register_btn'),
                    onclick: async () => {
                        try {
                            await api.register(codeInput.value.trim(), username.value.trim(), password.value);
                            toast(t('register_ok'), 'success');
                            document.dispatchEvent(new CustomEvent('wm-auth'));
                            navigate('workbench');
                        } catch (error) {
                            toast(error.message, 'error');
                        }
                    },
                }),
            ]),
        ]),
    );
}

export function renderAccount(container) {
    const listHost = el('div', { id: 'invite-list' });
    container.append(
        el('div', { class: 'card', style: 'max-width:640px;margin:24px auto' }, [
            el('div', { class: 'card-head' }, [
                el('h2', { text: t('invite_links') }),
                el('span', { class: 'spacer' }),
                el('button', {
                    class: 'btn btn-primary btn-sm',
                    text: t('gen_invite'),
                    onclick: async () => {
                        try {
                            const row = await api.createInviteCode({ max_uses: 1 });
                            load();  // 先刷新列表：剪贴板失败时新码也可见
                            const link = inviteLink(row.code);
                            try {
                                await navigator.clipboard.writeText(link);
                                toast(t('invite_copied'), 'success');
                            } catch {
                                toast(t('invite_gen_copy_fail', { code: row.code }), 'warning', 6000);
                            }
                        } catch (error) {
                            toast(error.message, 'error');
                        }
                    },
                }),
            ]),
            el('div', { class: 'card-body' }, [listHost]),
        ]),
    );

    async function load() {
        try {
            const rows = await api.inviteCodes();
            listHost.replaceChildren();
            if (!rows.length) {
                listHost.append(el('div', { class: 'faint', text: t('no_invite_codes') }));
                return;
            }
            rows.forEach((row) => {
                const link = inviteLink(row.code);
                listHost.append(el('div', { class: 'row', style: 'padding:8px 0;border-top:1px solid var(--border)' }, [
                    el('span', { class: 'mono', text: row.code }),
                    el('span', { class: 'faint', text: `${row.use_count}/${row.max_uses}` }),
                    row.revoked ? el('span', { class: 'badge badge-danger', text: t('revoked') }) : null,
                    el('span', { class: 'spacer' }),
                    el('button', {
                        class: 'btn btn-ghost btn-sm',
                        text: t('copy_link'),
                        onclick: async () => {
                            try {
                                await navigator.clipboard.writeText(link);
                                toast(t('copied'), 'success');
                            } catch {
                                toast(t('copy_fail_link', { link }), 'warning', 6000);
                            }
                        },
                    }),
                    !row.revoked
                        ? el('button', {
                            class: 'btn btn-danger btn-sm',
                            text: t('revoke'),
                            onclick: async () => {
                                try {
                                    await api.revokeInviteCode(row.code);
                                    load();
                                } catch (error) {
                                    toast(error.message, 'error');
                                }
                            },
                        })
                        : null,
                ]));
            });
        } catch (error) {
            toast(error.message, 'error');
        }
    }
    load();
}
