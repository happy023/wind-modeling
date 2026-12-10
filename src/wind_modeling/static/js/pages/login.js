/** 登录 / 注册 / 邀请。 */

import api from '../api.js';
import { el, toast } from '../ui.js';
import { navigate } from '../router.js';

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
    const username = el('input', { type: 'text', autocomplete: 'username', placeholder: '用户名' });
    const password = el('input', { type: 'password', autocomplete: 'current-password', placeholder: '密码' });
    container.append(
        el('div', { class: 'card', style: 'max-width:420px;margin:24px auto' }, [
            el('div', { class: 'card-head' }, [el('h2', { text: '登录' })]),
            el('div', { class: 'card-body' }, [
                el('div', { class: 'field' }, [el('label', { text: '用户名' }), username]),
                el('div', { class: 'field' }, [el('label', { text: '密码' }), password]),
                el('div', { class: 'row', style: 'gap:8px;margin-top:12px' }, [
                    el('button', {
                        class: 'btn btn-primary',
                        text: '登录',
                        onclick: async () => {
                            try {
                                await api.login(username.value.trim(), password.value);
                                toast('已登录', 'success');
                                document.dispatchEvent(new CustomEvent('wm-auth'));
                                navigate('workbench');
                            } catch (error) {
                                toast(error.message, 'error');
                            }
                        },
                    }),
                    el('a', { href: '#/workbench', class: 'btn btn-ghost', text: '以游客继续' }),
                ]),
            ]),
        ]),
    );
}

export function renderRegister(container, params = []) {
    const codeInput = el('input', {
        type: 'text',
        value: codeFromUrl(),
        placeholder: '邀请码',
    });
    const username = el('input', { type: 'text', autocomplete: 'username', placeholder: '用户名' });
    const password = el('input', { type: 'password', autocomplete: 'new-password', placeholder: '密码' });
    container.append(
        el('div', { class: 'card', style: 'max-width:420px;margin:24px auto' }, [
            el('div', { class: 'card-head' }, [el('h2', { text: '邀请注册' })]),
            el('div', { class: 'card-body' }, [
                el('div', { class: 'field' }, [el('label', { text: '邀请码' }), codeInput]),
                el('div', { class: 'field' }, [el('label', { text: '用户名' }), username]),
                el('div', { class: 'field' }, [el('label', { text: '密码' }), password]),
                el('button', {
                    class: 'btn btn-primary',
                    style: 'margin-top:12px',
                    text: '注册并登录',
                    onclick: async () => {
                        try {
                            await api.register(codeInput.value.trim(), username.value.trim(), password.value);
                            toast('注册成功', 'success');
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
                el('h2', { text: '邀请链接' }),
                el('span', { class: 'spacer' }),
                el('button', {
                    class: 'btn btn-primary btn-sm',
                    text: '生成邀请',
                    onclick: async () => {
                        try {
                            const row = await api.createInviteCode({ max_uses: 1 });
                            load();  // 先刷新列表：剪贴板失败时新码也可见
                            const link = inviteLink(row.code);
                            try {
                                await navigator.clipboard.writeText(link);
                                toast('已复制邀请链接', 'success');
                            } catch {
                                toast(`邀请码已生成：${row.code}（自动复制失败，请手动复制）`, 'warning', 6000);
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
                listHost.append(el('div', { class: 'faint', text: '暂无邀请码' }));
                return;
            }
            rows.forEach((row) => {
                const link = inviteLink(row.code);
                listHost.append(el('div', { class: 'row', style: 'padding:8px 0;border-top:1px solid var(--border)' }, [
                    el('span', { class: 'mono', text: row.code }),
                    el('span', { class: 'faint', text: `${row.use_count}/${row.max_uses}` }),
                    row.revoked ? el('span', { class: 'badge badge-danger', text: '已吊销' }) : null,
                    el('span', { class: 'spacer' }),
                    el('button', {
                        class: 'btn btn-ghost btn-sm',
                        text: '复制链接',
                        onclick: async () => {
                            try {
                                await navigator.clipboard.writeText(link);
                                toast('已复制', 'success');
                            } catch {
                                toast(`复制失败，请手动复制：${link}`, 'warning', 6000);
                            }
                        },
                    }),
                    !row.revoked
                        ? el('button', {
                            class: 'btn btn-danger btn-sm',
                            text: '吊销',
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
