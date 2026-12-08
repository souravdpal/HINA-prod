// ============================================================
// js/live/waveform.js
// Reactive 48-bar voice waveform canvas for /live
// ============================================================

export function createWaveform({ canvas, getState, getAnalyser, colors }) {
    if (!canvas) return { resize: () => {}, start: () => {} };
    let wctx = null;
    try { wctx = canvas.getContext('2d'); } catch (e) { console.error('[live] canvas ctx failed', e); }
    if (!wctx) return { resize: () => {}, start: () => {} };

    const BAR_COUNT = 48;
    const barHeights = new Array(BAR_COUNT).fill(0.06);
    const barTargets = new Array(BAR_COUNT).fill(0.06);
    let orbTime = 0;

    function resize() {
        const rect = canvas.getBoundingClientRect();
        const dpr = window.devicePixelRatio || 1;
        canvas.width = rect.width * dpr;
        canvas.height = rect.height * dpr;
        wctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function roundRect(c, x, y, w, h, r) {
        const rad = Math.min(r, w / 2, h / 2);
        c.beginPath();
        c.moveTo(x + rad, y);
        c.arcTo(x + w, y, x + w, y + h, rad);
        c.arcTo(x + w, y + h, x, y + h, rad);
        c.arcTo(x, y + h, x, y, rad);
        c.arcTo(x, y, x + w, y, rad);
        c.closePath();
    }

    function computeBarTargets() {
        const state = getState();
        const analyser = getAnalyser();
        if (state === 'listening' && analyser) {
            const freqData = new Uint8Array(analyser.frequencyBinCount);
            analyser.getByteFrequencyData(freqData);
            const usable = Math.floor(freqData.length * 0.65);
            const bucket = Math.max(1, Math.floor(usable / BAR_COUNT));
            for (let i = 0; i < BAR_COUNT; i++) {
                let sum = 0;
                const start = i * bucket;
                for (let j = 0; j < bucket; j++) sum += freqData[start + j] || 0;
                const avg = (sum / bucket) / 255;
                barTargets[i] = Math.max(0.05, Math.min(1, avg * 1.9));
            }
        } else if (state === 'speaking') {
            for (let i = 0; i < BAR_COUNT; i++) {
                const phase = i * 0.33;
                barTargets[i] = 0.22 + Math.abs(Math.sin(orbTime * 3.4 + phase) * Math.cos(orbTime * 1.5 - phase * 0.6)) * 0.7;
            }
        } else if (state === 'thinking') {
            for (let i = 0; i < BAR_COUNT; i++) {
                barTargets[i] = 0.14 + Math.abs(Math.sin(orbTime * 1.3 + i * 0.45)) * 0.22;
            }
        } else if (state === 'loading') {
            for (let i = 0; i < BAR_COUNT; i++) {
                barTargets[i] = 0.1 + Math.abs(Math.sin(orbTime * 2.2 + i * 0.6)) * 0.12;
            }
        } else if (state === 'error') {
            for (let i = 0; i < BAR_COUNT; i++) barTargets[i] = 0.08 + Math.random() * 0.22;
        } else {
            for (let i = 0; i < BAR_COUNT; i++) barTargets[i] = 0.07 + Math.sin(orbTime * 0.6 + i * 0.22) * 0.025;
        }
    }

    function draw() {
        const state = getState();
        computeBarTargets();
        orbTime += state === 'thinking' ? 0.045 : (state === 'speaking' ? 0.05 : (state === 'loading' ? 0.06 : 0.02));

        const w = canvas.clientWidth;
        const h = canvas.clientHeight;
        wctx.clearRect(0, 0, w, h);
        if (!w || !h) { requestAnimationFrame(draw); return; }

        const gap = 4;
        const barW = Math.max(2, (w - (BAR_COUNT - 1) * gap) / BAR_COUNT);
        const rgb = colors[state] || colors.idle;
        const cy = h / 2;

        for (let i = 0; i < BAR_COUNT; i++) {
            barHeights[i] += (barTargets[i] - barHeights[i]) * 0.22;
            const bh = Math.max(3, barHeights[i] * h * 0.92);
            const x = i * (barW + gap);
            const y = cy - bh / 2;
            wctx.fillStyle = `rgba(${rgb}, ${0.5 + barHeights[i] * 0.45})`;
            roundRect(wctx, x, y, barW, bh, barW / 2);
            wctx.fill();
        }

        requestAnimationFrame(draw);
    }

    return {
        resize,
        start: () => { resize(); draw(); }
    };
}
