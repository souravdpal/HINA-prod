// ============================================================
// js/shared/think-block.js
// Collapsible <think>...</think> reasoning panel + token fade-in
// ============================================================

import { linkifyEscaped } from './links-media.js';

export function buildThinkBlock(rawContent, isOpen, stableLen, elapsedSeconds, expanded) {
    const content = rawContent.replace(/^\n+/, '').replace(/\n+$/, '');
    const label = isOpen
        ? 'Thinking'
        : (elapsedSeconds != null ? `Thought for ${elapsedSeconds.toFixed(1)}s` : 'Thought process');
    const openClass = expanded ? ' think-open' : '';
    const liveClass = isOpen ? ' think-live' : '';

    if (!content.trim()) {
        if (!isOpen) return '';
        return `<div class="think-block think-open think-live">
                    <button type="button" class="think-head" data-think-toggle>
                        <i class="fa-solid fa-brain think-icon"></i>
                        <span class="think-label">${label}</span>
                        <span class="thinking-dots"><span></span><span></span><span></span></span>
                        <i class="fa-solid fa-chevron-down think-chevron"></i>
                    </button>
                    <div class="think-body-wrap"><div class="think-body"></div></div>
               </div>`;
    }

    const safeStableLen = Math.max(0, Math.min(content.length, stableLen == null ? content.length : stableLen));
    const already = content.slice(0, safeStableLen);
    const fresh = content.slice(safeStableLen);

    const staticHtml = already ? linkifyEscaped(already).replace(/\n/g, '<br>') : '';

    const STEP = 14;
    const MAX_ANIMATED = 240;
    let delay = 0;
    let animated = 0;
    const freshHtml = fresh.split(/(\s+)/).map(part => {
        if (!part || !part.trim()) return part.replace(/\n/g, '<br>');
        let out;
        if (animated < MAX_ANIMATED) {
            out = `<span class="think-tok" style="animation-delay:${delay}ms">${linkifyEscaped(part)}</span>`;
            delay += STEP;
            animated++;
        } else {
            out = linkifyEscaped(part);
        }
        return out;
    }).join('');

    return `<div class="think-block${openClass}${liveClass}">
        <button type="button" class="think-head" data-think-toggle>
            <i class="fa-solid fa-brain think-icon"></i>
            <span class="think-label">${label}</span>
            ${isOpen ? '<span class="thinking-dots"><span></span><span></span><span></span></span>' : ''}
            <i class="fa-solid fa-chevron-down think-chevron"></i>
        </button>
        <div class="think-body-wrap"><div class="think-body">${staticHtml}${freshHtml}</div></div>
    </div>`;
}

export function wireThinkBlocks(root) {
    root.querySelectorAll('[data-think-toggle]').forEach(btn => {
        btn.addEventListener('click', () => {
            btn.closest('.think-block').classList.toggle('think-open');
        });
    });
    root.querySelectorAll('.think-block.think-open .think-body-wrap').forEach(w => {
        w.scrollTop = w.scrollHeight;
    });
}

export function splitThinkBlocks(rawText) {
    const blocks = [];
    let text = rawText;

    while (true) {
        const l = text.toLowerCase();
        const openIdx = l.indexOf('<think>');
        if (openIdx === -1) break;
        const closeIdx = l.lastIndexOf('</think>');
        if (closeIdx === -1 || closeIdx < openIdx + 7) break;
        const inner = text.slice(openIdx + 7, closeIdx);
        blocks.push({ inner, open: false });
        const marker = `\n\n\u0001TH${blocks.length - 1}\u0001\n\n`;
        text = text.slice(0, openIdx) + marker + text.slice(closeIdx + 8);
    }

    text = text.replace(/<think>([\s\S]*)$/i, (match, inner) => {
        blocks.push({ inner, open: true });
        return `\n\n\u0001TH${blocks.length - 1}\u0001\n\n`;
    });
    return { text, blocks };
}
