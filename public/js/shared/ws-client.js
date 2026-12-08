// ============================================================
// js/shared/ws-client.js
// Shared WebSocket client with auto-reconnect and automatic
// voice_chunk routing to HinaVoicePlayer.
// ============================================================

import { HinaVoicePlayer } from './voice-player.js';

export function createWsClient({ onOpen, onMessage, onClose, onError, reconnectMs = 2000 } = {}) {
    let ws = null;
    let reconnectTimer = null;

    function connect() {
        const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
        ws = new WebSocket(`${proto}://${window.location.host}/ws`);

        ws.onopen = () => {
            if (onOpen) onOpen(ws);
        };

        ws.onmessage = (event) => {
            let data;
            try {
                data = JSON.parse(event.data);
            } catch (err) {
                console.error('[WS] bad message, skipping:', err, event.data);
                return;
            }
            if (data && data.type === 'voice_chunk') {
                HinaVoicePlayer.handleChunk(data, ws);
                return;
            }
            if (onMessage) onMessage(data, ws);
        };

        ws.onclose = () => {
            if (onClose) onClose();
            clearTimeout(reconnectTimer);
            reconnectTimer = setTimeout(connect, reconnectMs);
        };

        ws.onerror = (err) => {
            if (onError) onError(err);
        };
    }

    function close() {
        clearTimeout(reconnectTimer);
        if (ws) ws.close();
    }

    return {
        connect,
        close,
        getSocket: () => ws
    };
}
