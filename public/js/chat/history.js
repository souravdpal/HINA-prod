// ============================================================
// js/chat/history.js
// Session ID management + conversation history loader
// ============================================================

import { COLOR_PALETTE, sanitizePayload } from '../shared/palette.js';
import { addAgentBubble } from '../shared/stream-renderer.js';
import { buildUiDataCard, renderInto, wireRichContent } from '../shared/cards-ui.js';

export function getSessionId() {
    let id = localStorage.getItem('hina_session_id');
    if (!id) {
        id = 'sess_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
        localStorage.setItem('hina_session_id', id);
    }
    return id;
}

export function resetSessionId() {
    const id = 'sess_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
    localStorage.setItem('hina_session_id', id);
    return id;
}

function unwrapStoredMessage(raw) {
    if (typeof raw !== 'string') return { text: '', ui_type: null, ui_data: null, agent_name: null, icon: null };
    const trimmed = raw.trim();
    if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
        try {
            const parsed = JSON.parse(trimmed);
            if (parsed && typeof parsed === 'object' && !Array.isArray(parsed) &&
                ('text' in parsed || 'ui_data' in parsed || 'ui_type' in parsed || 'agent_name' in parsed)) {
                const data = sanitizePayload(parsed);
                return { text: data.text || '', ui_type: data.ui_type, ui_data: data.ui_data, agent_name: data.agent_name, icon: data.icon };
            }
        } catch (_) {}
    }
    return { text: raw, ui_type: null, ui_data: null, agent_name: null, icon: null };
}

export async function loadHistory({ sessionId, newTurn, addUserBubble, onScroll }) {
    try {
        const res = await fetch(`/history?session_id=${encodeURIComponent(sessionId)}`);
        const data = await res.json();
        const rows = data.history || [];

        let turnEl = null;

        rows.forEach((row) => {
            if (row.kind === 'noise' || row.role === 'other') return;
            if (row.kind === 'trace_step' && !row.done) return;

            if (row.kind === 'user_message' || row.role === 'user') {
                turnEl = newTurn();
                const cleanText = row.message.replace(/\s*\[(image|file):[^\]]*\]/gi, '').trim();
                addUserBubble(turnEl, cleanText, null, row.attachments);
                return;
            }

            if (!turnEl) turnEl = newTurn();

            const unwrapped = unwrapStoredMessage(row.message);
            const agentName = row.agent_name || unwrapped.agent_name || 'AGENT';
            const icon = row.icon || unwrapped.icon || 'fa-solid fa-sparkles';

            const el = addAgentBubble(turnEl, agentName, icon, COLOR_PALETTE.think);
            if (unwrapped.ui_data) {
                el.innerHTML = buildUiDataCard(unwrapped.ui_type, unwrapped.ui_data);
                wireRichContent(el);
            } else {
                renderInto(el, unwrapped.text);
            }
        });

        if (onScroll) onScroll(true);
    } catch (err) {
        console.error('[HISTORY] load failed:', err);
    }
}
