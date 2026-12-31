/**
 * 任务日志 WebSocket 客户端。
 *
 * 为什么自己封装而不是直接用浏览器 WebSocket：
 * 1. 断线指数退避重连；
 * 2. 记录已收到的最大 seq，重连时带 `since_seq`，服务端只补发缺失部分（日志不丢不重）；
 * 3. 对上层暴露事件回调，页面只管渲染。
 */

import { platformMessage } from './messages.js';
import { t } from './prefs.js';

export class JobSocket {
    constructor(jobId, handlers = {}) {
        this.jobId = jobId;
        this.handlers = handlers;
        this.socket = null;
        this.lastSeq = 0;
        this.retry = 0;
        this.closed = false;
        this.queue = [];
    }

    url() {
        const proto = location.protocol === 'https:' ? 'wss' : 'ws';
        const base = `${proto}://${location.host}/api/v1/ws`;
        return `${base}?job_id=${encodeURIComponent(this.jobId)}&since_seq=${this.lastSeq}`;
    }

    connect() {
        if (this.closed) return;
        this.socket = new WebSocket(this.url());

        this.socket.addEventListener('open', () => {
            this.retry = 0;
            this.handlers.onOpen?.();
            this.queue.splice(0).forEach((action) => this.send(action));
        });

        this.socket.addEventListener('message', (event) => {
            let message;
            try {
                message = JSON.parse(event.data);
            } catch {
                return;
            }
            if (typeof message.seq === 'number' && message.seq > this.lastSeq) {
                this.lastSeq = message.seq;
            }
            if (message.type === 'ping') return;
            if (message.type === 'error') {
                this.handlers.onError?.(platformMessage(message.detail) || t('ws_conn_error'));
                return;
            }
            if (message.type === 'job' || message.type === 'hello' || message.type === 'cancel_requested') {
                this.handlers.onJob?.(message.job, message.queue);
                if (message.job) this.handlers.onJobChange?.(message.job);
                return;
            }
            this.handlers.onLog?.(message);
        });

        this.socket.addEventListener('close', (event) => {
            if (this.closed) return;
            // 永久性拒绝（4004 任务不存在/无权、4000 参数非法）：停止重连并提示
            if (event && (event.code === 4004 || event.code === 4000)) {
                this.closed = true;
                this.handlers.onError?.(
                    event.code === 4004 ? t('ws_job_forbidden') : t('ws_param_rejected')
                );
                return;
            }
            this.handlers.onClose?.();
            const delay = Math.min(1000 * 2 ** this.retry, 15000);
            this.retry += 1;
            setTimeout(() => this.connect(), delay);
        });

        this.socket.addEventListener('error', () => {
            this.handlers.onError?.(t('ws_error'));
        });
    }

    send(action) {
        if (this.socket && this.socket.readyState === WebSocket.OPEN) {
            this.socket.send(JSON.stringify(action));
        } else {
            this.queue.push(action);
        }
    }

    cancel() {
        this.send({ action: 'cancel' });
    }

    refresh() {
        this.send({ action: 'refresh' });
    }

    close() {
        this.closed = true;
        if (this.socket) {
            this.socket.close();
            this.socket = null;
        }
    }
}

/** 平台可用性探针：仅在健康检查结果变化时通知侧栏。 */
export class Pulse {
    constructor(onChange) {
        this.onChange = onChange;
        this.online = null;
        this.timer = null;
    }

    start(intervalMs = 15000) {
        const check = async () => {
            try {
                const response = await fetch('/api/v1/system/health', { cache: 'no-store' });
                this.set(response.ok);
            } catch {
                this.set(false);
            }
        };
        check();
        this.timer = setInterval(check, intervalMs);
    }

    set(value) {
        if (this.online === value) return;
        this.online = value;
        this.onChange?.(value);
    }

    stop() {
        if (this.timer) clearInterval(this.timer);
        this.timer = null;
    }
}