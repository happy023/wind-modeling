/**
 * 后端 API 客户端。
 * 约定：所有错误统一抛 ApiError（带 code / status），页面只处理这一种异常。
 */

import { platformMessage } from './messages.js';
import { t } from './prefs.js';

const BASE = '/api/v1';

export class ApiError extends Error {
    constructor(message, { status = 0, code = '' } = {}) {
        super(platformMessage(message));
        this.name = 'ApiError';
        this.status = status;
        this.code = code;
    }
}

async function request(path, options = {}) {
    let response;
    try {
        response = await fetch(`${BASE}${path}`, options);
    } catch (error) {
        throw new ApiError(t('api_network'), { code: 'network' });
    }

    if (response.status === 204) return null;

    const contentType = response.headers.get('content-type') || '';
    const payload = contentType.includes('application/json')
        ? await response.json()
        : await response.text();

    if (!response.ok) {
        const detail = (payload && payload.detail) || t('api_http_failed', { status: response.status });
        throw new ApiError(detail, {
            status: response.status,
            code: (payload && payload.code) || '',
        });
    }
    return payload;
}

function query(params = {}) {
    const search = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
        if (value === undefined || value === null || value === '') return;
        search.append(key, value);
    });
    const text = search.toString();
    return text ? `?${text}` : '';
}

export const api = {
    visitors: (days,page) => request('/admin/visitors' + query({days,page})),
    visitStats: days => request('/admin/stats' + query({ days })),
    policy: () => request('/admin/security'),
    savePolicy: (revision, changes) => request('/admin/security', {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ revision, changes }),
    }),
    // ---- 鉴权 ----
    me: () => request('/auth/me'),
    login: (username, password) =>
        request('/auth/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username, password }),
        }),
    logout: () => request('/auth/logout', { method: 'POST' }),
    register: (code, username, password) =>
        request('/auth/register', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ code, username, password }),
        }),
    inviteCodes: () => request('/auth/invite-codes'),
    createInviteCode: (payload = {}) =>
        request('/auth/invite-codes', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        }),
    revokeInviteCode: (code) =>
        request(`/auth/invite-codes/${encodeURIComponent(code)}`, { method: 'DELETE' }),
    updateMe: (payload) =>
        request('/auth/me', {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        }),
    changePassword: (old_password, new_password) =>
        request('/auth/change-password', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ old_password, new_password }),
        }),
    users: () => request('/users'),
    patchUser: (id, payload) =>
        request(`/users/${encodeURIComponent(id)}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        }),
    resetUserPassword: (id, new_password) =>
        request(`/users/${encodeURIComponent(id)}/reset-password`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ new_password }),
        }),

    // ---- 系统 ----
    systemInfo: () => request('/system/info'),
    contact: () => request('/system/contact'),
    updateContact: (payload) =>
        request('/system/contact', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        }),
    stats: () => request('/system/stats'),
    cleanupPrefixes: () => request('/system/cleanup-prefixes'),
    updateCleanupPrefixes: (prefixes) =>
        request('/system/cleanup-prefixes', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ prefixes }),
        }),

    // ---- 建模机 ----
    workers: () => request('/workers'),
    versions: () => request('/workers/versions'),
    cleanupPackages: () =>
        request('/workers/cleanup-packages', { method: 'POST' }),
    pairingCodes: () => request('/workers/pairing-codes'),
    createPairingCode: (payload) =>
        request('/workers/pairing-codes', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        }),
    revokePairingCode: (code) =>
        request(`/workers/pairing-codes/${encodeURIComponent(code)}`, { method: 'DELETE' }),
    setWorkerEnabled: (id, enabled) =>
        request(`/workers/${id}/enabled`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ enabled }),
        }),
    deleteWorker: (id) =>
        request(`/workers/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    setWorkerCapabilities: (id, payload) =>
        request(`/workers/${id}/capabilities`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        }),
    agentBinaryStatus: () => request('/workers/agent-binary'),
    /** 下载自编译源码包（可带预填 config）。 */
    downloadAgentSdk: async (payload) => {
        let response;
        try {
            response = await fetch(`${BASE}/workers/agent-sdk`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
        } catch {
            throw new ApiError(t('api_network'), { code: 'network' });
        }
        if (!response.ok) {
            let detail = t('api_http_failed', { status: response.status });
            let code = '';
            try {
                const body = await response.json();
                detail = body.detail || detail;
                code = body.code || '';
            } catch {
                /* ignore */
            }
            throw new ApiError(detail, { status: response.status, code });
        }
        const blob = await response.blob();
        return { blob, filename: 'wm-agent-src.zip' };
    },
    /** 下载 Agent 单文件 zip（二进制 + config + 启动脚本）。 */
    downloadAgentBundle: async (payload) => {
        let response;
        try {
            response = await fetch(`${BASE}/workers/agent-bundle`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
        } catch {
            throw new ApiError(t('api_network'), { code: 'network' });
        }
        if (!response.ok) {
            let detail = t('api_http_failed', { status: response.status });
            let code = '';
            try {
                const body = await response.json();
                detail = body.detail || detail;
                code = body.code || '';
            } catch {
                /* ignore */
            }
            throw new ApiError(detail, { status: response.status, code });
        }
        const blob = await response.blob();
        const disposition = response.headers.get('content-disposition') || '';
        const match = /filename="?([^";]+)"?/i.exec(disposition);
        return { blob, filename: (match && match[1]) || 'wm-agent.zip' };
    },

    // ---- 任务 ----
    jobs: (params) => request(`/jobs${query(params)}`),
    job: (id) => request(`/jobs/${id}`),
    jobLogs: (id, sinceSeq = 0, limit = 1000) =>
        request(`/jobs/${id}/logs${query({ since_seq: sinceSeq, limit })}`),
    jobQueue: (id) => request(`/jobs/${id}/queue`),
    jobResults: (id) => request(`/jobs/${id}/results`),
    cancelJob: (id) => request(`/jobs/${id}/cancel`, { method: 'POST' }),
    retryJob: (id) => request(`/jobs/${id}/retry`, { method: 'POST' }),
    deleteJob: (id) => request(`/jobs/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    downloadUrl: (id) => `${BASE}/jobs/${id}/download`,

    /** 上传并提交；progress 回调用于展示上传进度。 */
    submitJob: (
        {
            files,
            requestedVersion = '',
            preferredWorkerId = '',
            label = '',
            submittedBy = '',
        },
        onProgress,
    ) => {
        const form = new FormData();
        form.append('requested_version', requestedVersion);
        form.append('preferred_worker_id', preferredWorkerId || '');
        form.append('label', label || '');
        form.append('submitted_by', submittedBy || '');
        // 目录拖拽的文件带 relPath（保留相对路径），普通选择只有文件名
        files.forEach((file) => form.append('files', file, file.relPath || file.name));

        // 用 XHR 而不是 fetch：需要上传进度
        return new Promise((resolve, reject) => {
            const xhr = new XMLHttpRequest();
            xhr.open('POST', `${BASE}/jobs`);
            xhr.upload.addEventListener('progress', (event) => {
                if (event.lengthComputable && onProgress) {
                    onProgress(Math.round((event.loaded / event.total) * 100));
                }
            });
            xhr.addEventListener('load', () => {
                let payload = null;
                try {
                    payload = JSON.parse(xhr.responseText);
                } catch {
                    payload = null;
                }
                if (xhr.status >= 200 && xhr.status < 300) {
                    resolve(payload);
                } else {
                    reject(new ApiError((payload && payload.detail) || t('api_submit_failed'), {
                        status: xhr.status,
                        code: (payload && payload.code) || '',
                    }));
                }
            });
            xhr.addEventListener('error', () => reject(new ApiError(t('api_upload_interrupted'))));
            xhr.send(form);
        });
    },
};

export default api;