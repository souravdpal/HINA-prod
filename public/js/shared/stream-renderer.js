// ============================================================
// js/shared/stream-renderer.js
// Reusable client-paced token streaming controller with
// catch-up curve, blinking caret, <think> tracking, and
// .hina-mark active pulse. Shared by both chat and /live.
// ============================================================

import { renderInto } from './cards-ui.js';
import { escapeHtml } from './utils.js';

export function addAgentBubble(containerEl, agent_name, _icon, color, onScroll) {
    const el = document.createElement('div');
    el.className = 'msg-agent';
    el.style.setProperty('--agent-rgb', color);
    el.innerHTML = `
        <div class="agent-avatar hina-mark"><span class="hina-mark-core"></span></div>
        <div class="agent-body">
            <div class="agent-name">${escapeHtml(agent_name)}</div>
            <div class="agent-text"></div>
        </div>`;
    containerEl.appendChild(el);
    if (onScroll) onScroll();
    return el.querySelector('.agent-text');
}

export function createTokenStreamer({ onScroll } = {}) {
    let activeStream = null;

    function renderStreamFrame(stream) {
        const visible = stream.raw.slice(0, stream.revealed);
        stream.streaming = !stream.done || stream.revealed < stream.raw.length;
        renderInto(stream.textEl, visible, stream);
        const avatarEl = stream.textEl.closest('.msg-agent')?.querySelector('.hina-mark');
        if (avatarEl) avatarEl.classList.toggle('active', stream.streaming);
        if (onScroll) onScroll();
    }

    function tickStream(stream) {
        if (stream.revealed >= stream.raw.length) {
            stream.timer = null;
            return;
        }
        const remaining = stream.raw.length - stream.revealed;
        let step;
        if (remaining > 500) step = 48;
        else if (remaining > 150) step = 16;
        else step = 2 + Math.floor(Math.random() * 3);

        stream.revealed = Math.min(stream.raw.length, stream.revealed + step);
        renderStreamFrame(stream);
        stream.timer = setTimeout(() => tickStream(stream), 18 + Math.random() * 16);
    }

    function start(turnEl, agent_name, icon, color) {
        const textEl = addAgentBubble(turnEl, agent_name, icon, color, onScroll);
        activeStream = {
            turnEl,
            textEl,
            agent_name,
            raw: '',
            revealed: 0,
            timer: null,
            thinkMeta: [],
            done: false,
            streaming: true
        };
        return activeStream;
    }

    function append(turnEl, agent_name, icon, color, chunk) {
        if (!activeStream || activeStream.turnEl !== turnEl || activeStream.agent_name !== agent_name) {
            finalize();
            start(turnEl, agent_name, icon, color);
        }
        activeStream.raw += chunk;
        if (!activeStream.timer) {
            activeStream.timer = setTimeout(() => tickStream(activeStream), 0);
        }
    }

    function replace(turnEl, agent_name, icon, color, fullText) {
        if (!activeStream || activeStream.turnEl !== turnEl || activeStream.agent_name !== agent_name) {
            finalize();
            start(turnEl, agent_name, icon, color);
        }
        activeStream.raw = fullText;
        if (!activeStream.timer) {
            activeStream.timer = setTimeout(() => tickStream(activeStream), 0);
        }
    }

    function finalize() {
        if (!activeStream) return;
        clearTimeout(activeStream.timer);
        activeStream.timer = null;
        activeStream.done = true;
        activeStream.revealed = activeStream.raw.length;
        renderStreamFrame(activeStream);
        activeStream = null;
    }

    function reset() {
        if (activeStream) {
            clearTimeout(activeStream.timer);
            activeStream = null;
        }
    }

    return {
        append,
        replace,
        finalize,
        reset,
        getActive: () => activeStream
    };
}
