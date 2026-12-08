// ============================================================
// js/shared/voice-player.js
// Plays HINA's spoken TTS chunks in order on this device and
// sends { type: 'voice_playback_done' } over /ws when finished.
// ============================================================

let audioCtx = null;
let queue = [];
let playing = false;
let turnHasFinalPending = false;

function ctx() {
    if (!audioCtx) {
        audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    }
    if (audioCtx.state === 'suspended') {
        audioCtx.resume().catch(() => {});
    }
    return audioCtx;
}

function base64ToArrayBuffer(b64) {
    const binary = atob(b64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    return bytes.buffer;
}

function sendAck(ws) {
    try {
        if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'voice_playback_done' }));
        } else {
            console.warn('[voice-player] socket not open, could not send playback-done ack');
        }
    } catch (err) {
        console.error('[voice-player] failed to send playback-done ack:', err);
    }
}

async function playOne(item) {
    if (!item.audio) return;
    const arrBuf = base64ToArrayBuffer(item.audio);
    const audioBuffer = await ctx().decodeAudioData(arrBuf);
    await new Promise((resolve, reject) => {
        const src = ctx().createBufferSource();
        src.buffer = audioBuffer;
        src.connect(ctx().destination);
        src.onended = resolve;
        try { src.start(); } catch (err) { reject(err); }
    });
}

async function drainQueue(ws) {
    if (playing) return;
    playing = true;
    try {
        while (queue.length) {
            const item = queue.shift();
            try {
                await playOne(item);
            } catch (err) {
                console.error(`[voice-player] chunk ${item.seq} failed to play:`, err);
            }
            if (item.final) {
                turnHasFinalPending = false;
                sendAck(ws);
            }
        }
    } finally {
        playing = false;
    }
}

export const HinaVoicePlayer = {
    handleChunk(data, ws) {
        queue.push({ audio: data.audio || null, final: !!data.final, seq: data.seq });
        if (data.final) turnHasFinalPending = true;
        drainQueue(ws);
    },

    stopAndClear() {
        queue = [];
        turnHasFinalPending = false;
    }
};

window.HinaVoicePlayer = HinaVoicePlayer;
