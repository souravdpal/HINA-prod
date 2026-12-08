// ============================================================
// js/live/main.js
// Entry point for the /live full-page hands-free voice UI.
// ============================================================

import { createWsClient } from '../shared/ws-client.js';
import { createMusicPlayer } from '../shared/music-player.js';
import { getSessionId } from '../chat/history.js';
import { createWaveform } from './waveform.js';
import { createVadRecorder } from './vad-recorder.js';
import { createLiveStream } from './live-stream.js';

const COLORS = {
    idle:      '110,113,122',
    loading:   '124,138,255',
    listening: '45,209,230',
    thinking:  '124,138,255',
    speaking:  '214,110,235',
    error:     '235,90,100'
};

function init() {
    const el = {
        app: document.getElementById('live-app'),
        backBtn: document.getElementById('live-back-btn'),
        muteBtn: document.getElementById('live-mute-btn'),
        dot: document.getElementById('live-dot'),
        statusText: document.getElementById('live-status-text'),
        dock: document.getElementById('live-dock'),
        waveCanvas: document.getElementById('live-waveform'),
        caption: document.getElementById('live-caption'),
        stream: document.getElementById('live-stream'),
        streamEmpty: document.getElementById('live-stream-empty'),
        scrollBtn: document.getElementById('live-scroll-btn'),
        micBtn: document.getElementById('live-mic-btn')
    };

    let state = 'idle';
    let muted = false;
    let hasConnectedBefore = false;
    let lastUserTranscript = '';
    let lastUserTranscriptAt = 0;

    let liveStream = null;
    const vad = createVadRecorder({
        getState: () => state,
        isMuted: () => muted,
        getSessionId,
        onPermissionError: () => {
            if (el.caption) el.caption.textContent = 'Microphone access blocked — allow it to use voice mode.';
            setState('error');
        },
        onTranscribeError: () => {
            setState('error');
            if (el.caption) el.caption.textContent = "Couldn't reach HINA — check the backend.";
            setTimeout(() => { if (!muted) setState('listening'); }, 1800);
        }
    });

    const musicPlayer = createMusicPlayer({
        onStatusLine: (text, icon) => liveStream && liveStream.addMusicStatusLine(text, icon),
        onStateChange: (playing) => vad.setMusicPlaying(playing)
    });

    liveStream = createLiveStream({
        streamEl: el.stream,
        emptyEl: el.streamEmpty,
        scrollBtn: el.scrollBtn,
        musicPlayer
    });

    const waveform = createWaveform({
        canvas: el.waveCanvas,
        getState: () => state,
        getAnalyser: () => vad.getAnalyser(),
        colors: COLORS
    });

    function setState(next) {
        state = next;
        const rgb = COLORS[state] || COLORS.idle;
        if (el.app) el.app.style.setProperty('--live-rgb', rgb);
        if (el.dot) el.dot.classList.toggle('live', state !== 'idle');
        if (el.micBtn) el.micBtn.classList.remove('listening', 'thinking', 'speaking', 'error', 'loading');
        if (el.muteBtn) el.muteBtn.classList.toggle('muted', muted);

        const icon = el.micBtn ? el.micBtn.querySelector('i') : null;
        switch (state) {
            case 'idle':
                if (el.statusText) el.statusText.textContent = muted ? 'Muted' : 'Idle';
                if (el.caption) el.caption.textContent = muted ? 'Muted' : 'Tap the mic to start talking';
                if (icon) icon.className = 'fa-solid fa-microphone';
                break;
            case 'loading':
                if (el.micBtn) el.micBtn.classList.add('loading');
                if (el.statusText) el.statusText.textContent = 'Waking up…';
                if (el.caption) el.caption.textContent = 'Loading voice model — one moment';
                if (icon) icon.className = 'fa-solid fa-circle-notch';
                break;
            case 'listening':
                if (el.micBtn) el.micBtn.classList.add('listening');
                if (el.statusText) el.statusText.textContent = 'Listening…';
                if (el.caption) el.caption.textContent = 'Listening — go ahead';
                if (icon) icon.className = 'fa-solid fa-microphone';
                break;
            case 'thinking':
                if (el.micBtn) el.micBtn.classList.add('thinking');
                if (el.statusText) el.statusText.textContent = 'Thinking…';
                if (el.caption) el.caption.textContent = 'HINA is thinking';
                if (icon) icon.className = 'fa-solid fa-circle-notch';
                break;
            case 'speaking':
                if (el.micBtn) el.micBtn.classList.add('speaking');
                if (el.statusText) el.statusText.textContent = 'Speaking…';
                if (el.caption) el.caption.textContent = 'HINA is replying';
                if (icon) icon.className = 'fa-solid fa-volume-high';
                break;
            case 'error':
                if (el.micBtn) el.micBtn.classList.add('error');
                if (el.statusText) el.statusText.textContent = 'Error';
                if (icon) icon.className = 'fa-solid fa-triangle-exclamation';
                break;
        }

        if (state === 'listening' && !muted) vad.startRecording();
        else vad.stopRecordingIfActive();
    }

    function handleWsPayload(data) {
        if (!data || typeof data !== 'object') return;

        if (data.type === 'state' && typeof data.state === 'string') {
            vad.clearInFlight();
            if (!muted) setState(data.state);
            return;
        }

        if (data.type === 'transcript' && typeof data.text === 'string' && data.text.trim()) {
            if (data.role === 'user') {
                const text = data.text.trim();
                const now = Date.now();
                if (text === lastUserTranscript && (now - lastUserTranscriptAt) < 4000) return;
                lastUserTranscript = text;
                lastUserTranscriptAt = now;
            }
            liveStream.handleTranscript(data);
            return;
        }

        liveStream.handleAgentPayload(data);
    }

    const wsClient = createWsClient({
        onOpen: () => {
            if (hasConnectedBefore) {
                if (state === 'thinking' || state === 'speaking' || state === 'loading') {
                    console.warn('[live] websocket reconnected mid-turn — the previous reply may have been lost');
                    vad.clearInFlight();
                    if (!muted) {
                        setState('error');
                        if (el.caption) el.caption.textContent = 'Connection dropped — tap the mic to try again.';
                    }
                } else if (state === 'idle' && !muted && el.statusText) {
                    el.statusText.textContent = 'Ready';
                }
            } else {
                hasConnectedBefore = true;
                if (state === 'idle' && !muted && el.statusText) el.statusText.textContent = 'Ready';
            }
        },
        onMessage: handleWsPayload,
        onError: (err) => console.error('[live] ws error', err)
    });

    async function startEngine() {
        setState('loading');
        try {
            const res = await fetch('/live/start', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: getSessionId() })
            });
            const data = await res.json().catch(() => ({}));
            if (data.status !== 'ready') {
                setState('error');
                if (el.caption) el.caption.textContent = 'Voice model took too long to load — try again.';
            }
        } catch (err) {
            console.error('[live] failed to start engine:', err);
            setState('error');
            if (el.caption) el.caption.textContent = "Couldn't reach HINA — check the backend.";
        }
    }

    async function stopEngine() {
        vad.stopRecordingIfActive();
        vad.releaseMic();
        try { await fetch('/live/stop', { method: 'POST' }); } catch (err) {
            console.error('[live] failed to stop engine:', err);
        }
    }

    function toggleMute() {
        muted = !muted;
        if (el.muteBtn) {
            el.muteBtn.classList.toggle('muted', muted);
            const icon = el.muteBtn.querySelector('i');
            if (icon) icon.className = muted ? 'fa-solid fa-microphone-slash' : 'fa-solid fa-microphone';
        }
        if (muted) {
            vad.stopRecordingIfActive();
            setState('idle');
        } else {
            vad.clearInFlight();
            setState('listening');
        }
    }

    window.addEventListener('resize', waveform.resize);
    if (el.backBtn) el.backBtn.addEventListener('click', () => { stopEngine(); window.location.href = '/'; });
    if (el.muteBtn) el.muteBtn.addEventListener('click', toggleMute);

    const retryIfError = () => {
        if (muted) { toggleMute(); return; }
        if (state === 'error') { vad.clearInFlight(); setState('listening'); }
    };
    if (el.micBtn) el.micBtn.addEventListener('click', retryIfError);
    if (el.dock) el.dock.addEventListener('click', retryIfError);

    window.addEventListener('beforeunload', () => {
        stopEngine();
        wsClient.close();
    });

    setState('idle');
    wsClient.connect();
    waveform.start();
    startEngine();
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
} else {
    init();
}
