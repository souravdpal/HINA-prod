// ============================================================
// js/chat/main.js
// Entry point for the normal chat page (index.html).
// ============================================================

import { COLOR_PALETTE, sanitizePayload } from '../shared/palette.js';
import { escapeHtml } from '../shared/utils.js';
import { linkifyEscaped } from '../shared/links-media.js';
import { extractInlineControlBlocks } from '../shared/control-blocks.js';
import { createTrace, addTraceStep, finalizeTrace } from '../shared/trace.js';
import { buildUiDataCard, wireRichContent } from '../shared/cards-ui.js';
import { addAgentBubble, createTokenStreamer } from '../shared/stream-renderer.js';
import { createMusicPlayer } from '../shared/music-player.js';
import { createWsClient } from '../shared/ws-client.js';
import { createAttachmentManager } from './attachments.js';
import { initComposer } from './composer.js';
import { getSessionId, resetSessionId, loadHistory } from './history.js';

document.addEventListener('DOMContentLoaded', () => {
    const ui = {
        chat: document.getElementById('chat-window'),
        emptyState: document.getElementById('empty-state'),
        stateLabel: document.getElementById('ui-state-label'),
        statusDot: document.getElementById('status-dot'),
        tokenEcho: document.getElementById('live-token-echo'),
        input: document.getElementById('prompt-input'),
        sendBtn: document.getElementById('send-btn'),
        scrollBtn: document.getElementById('scroll-bottom-btn'),
        clearBtn: document.getElementById('clear-chat-btn')
    };

    let sessionId = getSessionId();
    let currentTurnEl = null;
    let currentTraceEl = null;
    let turnStartedAt = 0;
    let stepCount = 0;

    function isNearBottom() {
        return ui.chat.scrollHeight - ui.chat.scrollTop - ui.chat.clientHeight < 120;
    }
    function scrollToBottom(force) {
        if (force || isNearBottom()) ui.chat.scrollTop = ui.chat.scrollHeight;
    }
    ui.chat.addEventListener('scroll', () => {
        ui.scrollBtn.classList.toggle('hidden', isNearBottom());
    });
    ui.scrollBtn.addEventListener('click', () => scrollToBottom(true));

    function hideEmptyState() {
        if (ui.emptyState) { ui.emptyState.remove(); ui.emptyState = null; }
    }

    function newTurn() {
        hideEmptyState();
        const el = document.createElement('div');
        el.className = 'turn';
        ui.chat.appendChild(el);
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

    function addUserBubble(turnEl, text, mcpTag, attachments) {
        const el = document.createElement('div');
        el.className = 'msg-user';

        let attachHtml = '';
        if (Array.isArray(attachments) && attachments.length) {
            attachHtml = `<div class="bubble-attachments">${attachments.map(a => {
                if (a.type === 'image') {
                    return `<img class="bubble-attachment-img" src="${a.url}" alt="${escapeHtml(a.original_name || 'image')}" onclick="window.open('${a.url}','_blank')">`;
                }
                return `<a class="bubble-attachment-file" href="${a.url}" target="_blank" rel="noopener">
                    <i class="fa-solid fa-file"></i><span>${escapeHtml(a.original_name || 'file')}</span>
                </a>`;
            }).join('')}</div>`;
        }

        const bubbleBody = text
            ? `${mcpTag ? `<span class="mcp-tag">@${escapeHtml(mcpTag)}</span>` : ''}${linkifyEscaped(text)}`
            : '';

        el.innerHTML = `<div class="bubble">${attachHtml}${bubbleBody}</div>`;
        turnEl.appendChild(el);
        scrollToBottom(true);
    }

    const streamer = createTokenStreamer({ onScroll: () => scrollToBottom() });

    const musicPlayer = createMusicPlayer({
        onStatusLine: (text, icon) => {
            ensureTurn();
            streamer.finalize();
            const el = addAgentBubble(currentTurnEl, 'Music player', icon || 'fa-solid fa-music', COLOR_PALETTE.idle);
            el.textContent = text;
            scrollToBottom();
        }
    });

    function processPayload(raw, depth = 0) {
        try {
            if (raw && (raw.type === 'state' || raw.type === 'transcript')) return;

            const data = sanitizePayload(raw);

            ui.stateLabel.textContent = data.done ? 'Idle' : data.state.replace('SYS_', '').replace(/_/g, ' ').toLowerCase();
            ui.statusDot.style.background = `rgb(${data.done ? COLOR_PALETTE.idle : data.color})`;
            ui.statusDot.classList.toggle('live', !data.done);

            if (!data.done) {
                ensureTurn();
                addTraceStep(currentTraceEl, data);
                stepCount++;
            }

            if (data.text) {
                const { clean, blocks } = extractInlineControlBlocks(data.text);
                if (blocks.length && depth < 3) {
                    blocks.forEach(block => processPayload(block, depth + 1));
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
                    const el = addAgentBubble(currentTurnEl, data.agent_name, data.icon, data.color);
                    el.innerHTML = buildUiDataCard(data.ui_type, data.ui_data);
                    wireRichContent(el);
                    scrollToBottom();
                }
            }

            if (data.is_voice) {
                ui.tokenEcho.textContent = '● voice';
                clearTimeout(ui._voiceTimeout);
                ui._voiceTimeout = setTimeout(() => { ui.tokenEcho.textContent = ''; }, 1800);
            }

            if (data.done) {
                ui.tokenEcho.textContent = '';
                streamer.finalize();
                if (currentTraceEl) finalizeTrace(currentTraceEl, Date.now() - turnStartedAt, stepCount);
                currentTurnEl = null;
                currentTraceEl = null;
            }
        } catch (err) {
            console.error('[processPayload] bad payload, skipping:', err, raw);
        }
    }

    const wsClient = createWsClient({
        onOpen: () => console.log('[WS] connected'),
        onMessage: (raw) => processPayload(raw),
        onClose: () => console.warn('[WS] disconnected, retrying in 2s'),
        onError: (err) => console.error('[WS] error', err)
    });

    const attachments = createAttachmentManager({
        attachBtn: document.getElementById('attach-btn'),
        fileInput: document.getElementById('file-input'),
        chipRow: document.getElementById('attach-chip-row'),
        dropOverlay: document.getElementById('drop-overlay'),
        composerForm: document.getElementById('input-form'),
        promptInput: ui.input,
        onChange: () => composer.refreshSendState()
    });

    const composer = initComposer({
        ui,
        attachments,
        onSubmit: ({ prompt, mcpServer, attachments: savedAttachments }) => {
            streamer.finalize();

            const turnEl = newTurn();
            currentTurnEl = turnEl;
            addUserBubble(turnEl, prompt, mcpServer, savedAttachments);
            currentTraceEl = createTrace(turnEl);
            turnStartedAt = Date.now();
            stepCount = 0;

            fetch('/agent/execute', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    prompt,
                    session_id: sessionId,
                    mcp_server: mcpServer,
                    attachments: savedAttachments.map(a => ({
                        path: a.path, saved_name: a.saved_name, type: a.type, original_name: a.original_name
                    }))
                })
            }).catch((err) => {
                console.error('Dispatch failed:', err);
                if (currentTraceEl) finalizeTrace(currentTraceEl, Date.now() - turnStartedAt, stepCount);
                const errEl = addAgentBubble(turnEl, 'system', 'fa-solid fa-triangle-exclamation', COLOR_PALETTE.error);
                errEl.innerHTML = `<p>Couldn't reach the node controller. Check that the backend is running.</p>`;
                currentTurnEl = null;
                currentTraceEl = null;
                scrollToBottom(true);
            });
        }
    });

    ui.clearBtn.addEventListener('click', () => {
        sessionId = resetSessionId();
        ui.chat.innerHTML = `
            <div class="empty-state" id="empty-state">
                <div class="empty-orb"><i class="fa-solid fa-sparkles"></i></div>
                <h1>How can I help you today?</h1>
                <p>Ask anything, drop in a task, or bring an MCP tool in with <code>@</code>.</p>
            </div>`;
        ui.emptyState = document.getElementById('empty-state');
        currentTurnEl = null;
        currentTraceEl = null;
        streamer.reset();
    });

    loadHistory({ sessionId, newTurn, addUserBubble, onScroll: scrollToBottom });
    wsClient.connect();
});
