// ============================================================
// js/live/vad-recorder.js
// Browser MediaRecorder + energy-based VAD with hysteresis,
// hard 15s cap, and echo-aware musicPlaying multiplier.
// ============================================================

export function createVadRecorder({ getState, isMuted, getSessionId, onPermissionError, onTranscribeError }) {
    let micStream = null, audioCtx = null, analyser = null, meterRAF = null;
    let recorder = null, recordedChunks = [];
    let recording = false;
    let speechStarted = false;
    let silenceTimer = null;
    let maxRecordingTimer = null;
    let speechStartedAt = 0;
    let energyFloor = 0.01;
    let transcribeInFlight = false;
    let musicPlaying = false;

    const SILENCE_MS = 600;
    const MIN_SPEECH_MS = 300;
    const MAX_RECORDING_MS = 15000;
    const SPEECH_START_MULT = 2.2;
    const SPEECH_CONTINUE_MULT = 1.3;

    function currentEnergy() {
        if (!analyser) return 0;
        const data = new Uint8Array(analyser.frequencyBinCount);
        analyser.getByteTimeDomainData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i++) {
            const v = (data[i] - 128) / 128;
            sum += v * v;
        }
        return Math.sqrt(sum / data.length);
    }

    function onSilenceDetected() {
        if (!recording) return;
        recording = false;
        clearTimeout(silenceTimer);
        clearTimeout(maxRecordingTimer);
        if (recorder && recorder.state !== 'inactive') {
            try { recorder.stop(); } catch (_) {}
        }
    }

    function meterTick() {
        if (!analyser) return;
        const energy = currentEnergy();

        if (getState() === 'listening' && recording) {
            const musicMult = musicPlaying ? 3.5 : 1;
            const startThreshold = energyFloor * SPEECH_START_MULT * musicMult;
            const continueThreshold = energyFloor * SPEECH_CONTINUE_MULT * musicMult;
            const threshold = speechStarted ? continueThreshold : startThreshold;
            const isSpeech = energy > threshold;
            if (isSpeech) {
                if (!speechStarted) { speechStarted = true; speechStartedAt = Date.now(); }
                clearTimeout(silenceTimer);
                silenceTimer = setTimeout(onSilenceDetected, SILENCE_MS);
            } else if (!speechStarted) {
                energyFloor = energyFloor * 0.98 + energy * 0.02;
            }
        }

        meterRAF = requestAnimationFrame(meterTick);
    }

    async function ensureMic() {
        if (micStream) return micStream;
        micStream = await navigator.mediaDevices.getUserMedia({
            audio: {
                echoCancellation: true,
                noiseSuppression: true,
                autoGainControl: true
            }
        });
        audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        const source = audioCtx.createMediaStreamSource(micStream);
        analyser = audioCtx.createAnalyser();
        analyser.fftSize = 1024;
        analyser.smoothingTimeConstant = 0.75;
        source.connect(analyser);
        meterTick();
        return micStream;
    }

    function releaseMic() {
        if (meterRAF) cancelAnimationFrame(meterRAF);
        meterRAF = null;
        if (micStream) { micStream.getTracks().forEach((t) => t.stop()); micStream = null; }
        if (audioCtx) { audioCtx.close().catch(() => {}); audioCtx = null; }
        analyser = null;
    }

    async function handleRecordingStopped() {
        const hadSpeech = speechStarted && (Date.now() - speechStartedAt) > MIN_SPEECH_MS;
        const blob = new Blob(recordedChunks, { type: recorder.mimeType || 'audio/webm' });
        recordedChunks = [];

        if (!hadSpeech || blob.size < 800) {
            if (getState() === 'listening' && !isMuted()) startRecording();
            return;
        }

        if (transcribeInFlight) {
            console.warn('[live] dropping recording — a turn is already in flight');
            return;
        }
        transcribeInFlight = true;

        try {
            await fetch(`/live/transcribe?session_id=${encodeURIComponent(getSessionId())}`, {
                method: 'POST',
                headers: { 'Content-Type': blob.type || 'audio/webm' },
                body: blob
            });
        } catch (err) {
            console.error('[live] transcribe upload failed:', err);
            transcribeInFlight = false;
            if (onTranscribeError) onTranscribeError(err);
        }
    }

    async function startRecording() {
        if (recording) return;
        try {
            await ensureMic();
        } catch (err) {
            console.error('[live] mic permission failed:', err);
            if (onPermissionError) onPermissionError(err);
            return;
        }

        recordedChunks = [];
        speechStarted = false;
        clearTimeout(silenceTimer);
        clearTimeout(maxRecordingTimer);

        const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
            ? 'audio/webm;codecs=opus'
            : 'audio/webm';
        recorder = new MediaRecorder(micStream, { mimeType });
        recorder.ondataavailable = (e) => { if (e.data && e.data.size) recordedChunks.push(e.data); };
        recorder.onstop = handleRecordingStopped;
        recorder.start();
        recording = true;

        maxRecordingTimer = setTimeout(onSilenceDetected, MAX_RECORDING_MS);
    }

    function stopRecordingIfActive() {
        clearTimeout(silenceTimer);
        clearTimeout(maxRecordingTimer);
        if (recording && recorder && recorder.state !== 'inactive') {
            try { recorder.stop(); } catch (_) {}
        }
        recording = false;
    }

    return {
        startRecording,
        stopRecordingIfActive,
        releaseMic,
        getAnalyser: () => analyser,
        setMusicPlaying: (val) => { musicPlaying = !!val; },
        clearInFlight: () => { transcribeInFlight = false; }
    };
}
