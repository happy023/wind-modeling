/** 用户中心：资料、改密、本机语言/主题（紧凑一屏）；管理员另可改站点联系。 */

import api from '../api.js';
import { el, toast } from '../ui.js';
import { isAdmin, isLoggedIn, navigate } from '../router.js';
import { getLocalePreference, setLocale, getTheme, setTheme, t } from '../prefs.js';

export function renderSettings(container) {
    if (!isLoggedIn()) {
        navigate('login');
        return () => {};
    }

    const displayName = el('input', { type: 'text', placeholder: t('display_name') });
    const email = el('input', { type: 'email', placeholder: t('email') });
    const username = el('input', { type: 'text', disabled: true });

    const oldPassword = el('input', { type: 'password', autocomplete: 'current-password' });
    const newPassword = el('input', { type: 'password', autocomplete: 'new-password' });
    const confirmPassword = el('input', { type: 'password', autocomplete: 'new-password' });

    const localeSelect = el('select', {}, [
        el('option', { value: 'zh', text: '中文' }),
        el('option', { value: 'en', text: 'English' }),
        el('option', { value: 'system', text: t('theme_system') }),
    ]);
    localeSelect.value = getLocalePreference();

    const themeSelect = el('select', {}, [
        el('option', { value: 'system', text: t('theme_system') }),
        el('option', { value: 'light', text: t('theme_light') }),
        el('option', { value: 'dark', text: t('theme_dark') }),
    ]);
    themeSelect.value = getTheme();

    function field(label, input) {
        return el('div', { class: 'field field-compact' }, [
            el('label', { text: label }),
            input,
        ]);
    }

    const contactEmail = el('input', { type: 'email', placeholder: t('contact_email_ph') });
    const giteeUrl = el('input', { type: 'url', placeholder: 'https://gitee.com/…' });
    let siteCard = null;
    if (isAdmin()) {
        siteCard = el('div', { class: 'card settings-site' }, [
            el('div', { class: 'card-head' }, [el('h2', { text: t('site_contact') })]),
            el('div', { class: 'card-body settings-prefs-row' }, [
                field(t('contact_email_public'), contactEmail),
                field(t('gitee_repo'), giteeUrl),
            ]),
            el('div', { class: 'card-body', style: 'padding-top:0' }, [
                el('p', {
                    class: 'faint',
                    text: t('site_contact_hint'),
                }),
                el('button', {
                    class: 'btn btn-primary btn-sm',
                    type: 'button',
                    text: t('save'),
                    onclick: async () => {
                        try {
                            await api.updateContact({
                                contact_email: contactEmail.value,
                                gitee_url: giteeUrl.value,
                            });
                            toast(t('saved'), 'success');
                        } catch (error) {
                            toast(error.message, 'error');
                        }
                    },
                }),
            ]),
        ]);
    }

    container.append(
        el('div', { class: 'settings-page' }, [
            el('div', { class: 'settings-grid' }, [
                el('div', { class: 'card' }, [
                    el('div', { class: 'card-head' }, [el('h2', { text: t('profile') })]),
                    el('div', { class: 'card-body' }, [
                        field(t('username'), username),
                        field(t('display_name'), displayName),
                        field(t('email'), email),
                        el('button', {
                            class: 'btn btn-primary btn-sm',
                            type: 'button',
                            text: t('save'),
                            onclick: async () => {
                                try {
                                    await api.updateMe({
                                        display_name: displayName.value,
                                        email: email.value,
                                    });
                                    document.dispatchEvent(new CustomEvent('wm-auth'));
                                    toast(t('saved'), 'success');
                                } catch (error) {
                                    toast(error.message, 'error');
                                }
                            },
                        }),
                    ]),
                ]),
                el('div', { class: 'card' }, [
                    el('div', { class: 'card-head' }, [el('h2', { text: t('change_password') })]),
                    el('div', { class: 'card-body' }, [
                        field(t('old_password'), oldPassword),
                        field(t('new_password'), newPassword),
                        field(t('confirm_password'), confirmPassword),
                        el('button', {
                            class: 'btn btn-primary btn-sm',
                            type: 'button',
                            text: t('change_password'),
                            onclick: async () => {
                                if (newPassword.value !== confirmPassword.value) {
                                    toast(t('password_mismatch'), 'error');
                                    return;
                                }
                                try {
                                    await api.changePassword(oldPassword.value, newPassword.value);
                                    oldPassword.value = '';
                                    newPassword.value = '';
                                    confirmPassword.value = '';
                                    toast(t('password_changed'), 'success');
                                } catch (error) {
                                    toast(error.message, 'error');
                                }
                            },
                        }),
                    ]),
                ]),
            ]),
            el('div', { class: 'card settings-prefs' }, [
                el('div', { class: 'card-head' }, [el('h2', { text: t('preferences') })]),
                el('div', { class: 'card-body settings-prefs-row' }, [
                    field(t('language'), localeSelect),
                    field(t('theme'), themeSelect),
                ]),
            ]),
            siteCard,
        ]),
    );

    localeSelect.addEventListener('change', () => {
        setLocale(localeSelect.value);
        location.reload();
    });
    themeSelect.addEventListener('change', () => {
        setTheme(themeSelect.value);
    });

    (async () => {
        try {
            const me = await api.me();
            username.value = me.username || '';
            displayName.value = me.display_name || '';
            email.value = me.email || '';
            if (siteCard) {
                const contact = await api.contact();
                contactEmail.value = contact.contact_email || '';
                giteeUrl.value = contact.gitee_url || '';
            }
        } catch (error) {
            toast(error.message, 'error');
        }
    })();

    return () => {};
}
