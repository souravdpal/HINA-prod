// ============================================================
// js/shared/trace.js
// Inline collapsible reasoning/tool trace component with
// .hina-weave animation and rotating status words.
// ============================================================

import { escapeHtml, looksLikeBareUrl } from './utils.js';
import { linkifyEscaped } from './links-media.js';
import { tryDetectTitleLinkItems, buildTitleLinkCards, buildLinkCard } from './cards-search.js';

export const THINKING_WORDS = [
    'Thinking', 'Reasoning', 'Processing', 'Synthesizing', 'Distilling', 'Crystallizing',
    'Tracing the logic', 'Connecting the dots', 'Examining premises', 'Unraveling complexity',
    'Piecing it together', 'Untangling threads', 'Evaluating variables', 'Sifting through signals',
    'Mulling it over', 'Weighing options', 'Digging deeper', 'Sketching an answer',
    'Finding the signal', 'Checking the angles', 'Formulating the view', 'Almost calibrated'
];

export function startTraceWordCycle(traceEl) {
    const labelEl = traceEl.querySelector('.trace-label');
    if (!labelEl) return;
    let i = 0;
    const tick = () => {
        if (!traceEl.isConnected || !traceEl.classList.contains('trace-live')) {
            clearInterval(traceEl._wordTimer);
            traceEl._wordTimer = null;
            return;
        }
        i = (i + 1) % THINKING_WORDS.length;
        labelEl.classList.add('trace-label-fade');
        requestAnimationFrame(() => {
            labelEl.textContent = THINKING_WORDS[i];
            requestAnimationFrame(() => labelEl.classList.remove('trace-label-fade'));
        });
    };
    traceEl._wordTimer = setInterval(tick, 8200);
}

export function createTrace(turnEl) {
    const el = document.createElement('div');
    el.className = 'trace open trace-live';
    el.innerHTML = `
        <div class="trace-head" data-toggle>
            <span class="hina-weave trace-icon" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="trace-label">Thinking</span>
            <span class="thinking-dots"><span></span><span></span><span></span></span>
            <i class="fa-solid fa-chevron-down trace-chevron" style="margin-left:auto"></i>
        </div>
        <div class="trace-steps"></div>`;
    el.querySelector('[data-toggle]').addEventListener('click', () => el.classList.toggle('open'));
    turnEl.appendChild(el);
    startTraceWordCycle(el);
    return el;
}

export function addTraceStep(traceEl, data) {
    const steps = traceEl.querySelector('.trace-steps');
    const msg = typeof data.msg === 'string' ? data.msg.trim() : '';

    const titleLinkItems = tryDetectTitleLinkItems(msg);
    if (titleLinkItems && titleLinkItems.length >= 1) {
        let group = steps.lastElementChild;
        if (!group || !group.classList.contains('trace-link-group') || !group.classList.contains('trace-media-group')) {
            group = document.createElement('div');
            group.className = 'trace-link-group trace-media-group';
            group.innerHTML = `<div class="trace-link-group-head">
                    <i class="fa-solid fa-images"></i>
                    <span>Results</span>
                    <span class="trace-link-group-count">0</span>
                </div>
                <div class="link-media-grid"></div>`;
            steps.appendChild(group);
        }
        const grid = group.querySelector('.link-media-grid');
        grid.insertAdjacentHTML('beforeend', buildTitleLinkCards(titleLinkItems).replace(/^[\s\S]*?<div class="link-media-grid">([\s\S]*)<\/div>$/, '$1'));
        group.querySelector('.trace-link-group-count').textContent = grid.children.length;
        steps.scrollTop = steps.scrollHeight;
        return;
    }

    if (looksLikeBareUrl(msg)) {
        const card = buildLinkCard(msg, '');
        if (card) {
            let group = steps.lastElementChild;
            if (!group || !group.classList.contains('trace-link-group')) {
                group = document.createElement('div');
                group.className = 'trace-link-group';
                group.innerHTML = `<div class="trace-link-group-head">
                        <i class="fa-solid fa-link"></i>
                        <span>Sources</span>
                        <span class="trace-link-group-count">0</span>
                    </div>
                    <div class="trace-link-group-grid"></div>`;
                steps.appendChild(group);
            }
            const grid = group.querySelector('.trace-link-group-grid');
            grid.insertAdjacentHTML('beforeend', card);
            group.querySelector('.trace-link-group-count').textContent = grid.children.length;
            steps.scrollTop = steps.scrollHeight;
            return;
        }
    }

    const row = document.createElement('div');
    row.className = 'trace-step';
    row.innerHTML = `<i class="${data.icon}"></i>
        <span class="step-agent">${escapeHtml(data.agent_name)}</span>
        <span class="step-msg">${linkifyEscaped(msg || data.state)}</span>`;
    steps.appendChild(row);
    steps.scrollTop = steps.scrollHeight;
}

export function finalizeTrace(traceEl, elapsedMs, stepCount) {
    if (!traceEl || !traceEl.isConnected) return;
    traceEl.classList.remove('trace-live');
    if (traceEl._wordTimer) { clearInterval(traceEl._wordTimer); traceEl._wordTimer = null; }

    const head = traceEl.querySelector('.trace-head');
    const iconEl = head.querySelector('.trace-icon');
    if (iconEl) iconEl.outerHTML = '<i class="fa-solid fa-check trace-icon"></i>';
    const dots = head.querySelector('.thinking-dots');
    if (dots) dots.remove();
    head.querySelector('.trace-label').textContent = stepCount
        ? `Worked for ${(elapsedMs / 1000).toFixed(1)}s · ${stepCount} step${stepCount === 1 ? '' : 's'}`
        : `Done in ${(elapsedMs / 1000).toFixed(1)}s`;

    traceEl.classList.remove('open');
}
