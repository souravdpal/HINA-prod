// ============================================================
// js/live/live-stream.js
// Sexy token-streamed UI/UX for /live using the exact same
// shared renderer, trace, <think>, code-canvas, and UI cards
// as the normal chat page.
// ============================================================

import { COLOR_PALETTE, sanitizePayload } from '../shared/palette.js';
import { extractInlineControlBlocks } from '../shared/control-blocks.js';
import { createTrace, addTraceStep, finalizeTrace } from '../shared/trace.js';
import { buildUiDataCard, wireRichContent } from '../shared/cards-ui.js';
import { addAgentBubble, createTokenStreamer } from '../shared/stream-renderer.js';

export function createLiveStream({ streamEl, emptyEl, scrollBtn, musicPlayer }) {
    let currentTurnEl = null;
    let currentTraceEl = null;
    let turnStartedAt = 0;
    let stepCount = 0;

    function isNearBottom() {
        if (!streamEl) return true;
        return streamEl.scrollHeight - streamEl.scrollTop - streamEl.clientHeight < 120;
    }

    function scrollToBottom(force) {
        if (!streamEl) return;
        if (force || isNearBottom()) streamEl.scrollTop = streamEl.scrollHeight;
    }

    if (streamEl) {
        streamEl.addEventListener('scroll', () => {
            if (scrollBtn) scrollBtn.classList.toggle('hidden', isNearBottom());
        });
    }
    if (scrollBtn) scrollBtn.addEventListener('click', () => scrollToBottom(true));

    function hideEmptyState() {
        if (emptyEl && emptyEl.parentNode) emptyEl.remove();
    }

    function newTurn() {
        hideEmptyState();
        const el = document.createElement('div');
        el.className = 'turn';
        streamEl.appendChild(el);
        return el;
    }

    function ensureTurn() {
        if (!currentTurnEl) {
            currentTurnEl = newTurn();
            currentTraceEl = createTrace(currentTurnEl);
            turnStartedAt = Date.now();
            stepCount = 0;
        }
    }

    const streamer = createTokenStreamer({ onScroll: () => scrollToBottom() });

    function addUserLine(text) {
        if (!streamEl) return;
        streamer.finalize();
        if (currentTraceEl) finalizeTrace(currentTraceEl, Date.now() - turnStartedAt, stepCount);

        currentTurnEl = newTurn();
        const line = document.createElement('div');
        line.className = 'live-line user';
        line.textContent = text;
        currentTurnEl.appendChild(line);

        currentTraceEl = createTrace(currentTurnEl);
        turnStartedAt = Date.now();
        stepCount = 0;
        scrollToBottom(true);
    }

    function addMusicStatusLine(text, icon) {
        ensureTurn();
        streamer.finalize();
        const el = addAgentBubble(currentTurnEl, 'Music player', icon || 'fa-solid fa-music', COLOR_PALETTE.idle, () => scrollToBottom());
        el.textContent = text;
        scrollToBottom();
    }

    function handleAgentPayload(raw, depth = 0) {
        const data = sanitizePayload(raw);

        if (!data.done) {
            ensureTurn();
            addTraceStep(currentTraceEl, data);
            stepCount++;
        }

        if (data.text) {
            const { clean, blocks } = extractInlineControlBlocks(data.text);
            if (blocks.length && depth < 3) {
                blocks.forEach(block => handleAgentPayload(block, depth + 1));
            }
            if (clean) {
                ensureTurn();
                streamer.append(currentTurnEl, data.agent_name, data.icon, data.color, clean);
            }
        }

        if (data.ui_data) {
            if (data.ui_type === 'music_player' && typeof data.ui_data === 'object') {
                musicPlayer.play(data.ui_data.video_id, data.ui_data.title);
            } else if (data.ui_type === 'music_control' && typeof data.ui_data === 'object') {
                musicPlayer.control(data.ui_data.action);
            } else {
                ensureTurn();
                streamer.finalize();
                const el = addAgentBubble(currentTurnEl, data.agent_name, data.icon, data.color, () => scrollToBottom());
                el.innerHTML = buildUiDataCard(data.ui_type, data.ui_data);
                wireRichContent(el);
                scrollToBottom();
            }
        }

        if (data.done) {
            streamer.finalize();
            if (currentTraceEl) finalizeTrace(currentTraceEl, Date.now() - turnStartedAt, stepCount);
            currentTurnEl = null;
            currentTraceEl = null;
        }
    }

    function handleTranscript(data) {
        const text = data.text.trim();
        if (data.role === 'user') {
            addUserLine(text);
        } else {
            ensureTurn();
            streamer.replace(
                currentTurnEl,
                data.agent_name || 'HINA',
                data.icon || 'fa-solid fa-sparkles',
                COLOR_PALETTE.voice,
                text
            );
        }
        if (data.ui_data) {
            ensureTurn();
            streamer.finalize();
            const el = addAgentBubble(currentTurnEl, data.agent_name || 'HINA', data.icon, COLOR_PALETTE.voice, () => scrollToBottom());
            el.innerHTML = buildUiDataCard(data.ui_type, data.ui_data);
            wireRichContent(el);
            scrollToBottom();
        }
    }

    function resetTurn() {
        streamer.finalize();
        if (currentTraceEl) finalizeTrace(currentTraceEl, Date.now() - turnStartedAt, stepCount);
        currentTurnEl = null;
        currentTraceEl = null;
    }

    return {
        addUserLine,
        addMusicStatusLine,
        handleAgentPayload,
        handleTranscript,
        resetTurn,
        scrollToBottom
    };
}
