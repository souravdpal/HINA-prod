// ============================================================
// js/shared/code-canvas.js
// Syntax-highlighted code canvas with per-line rows, wrap
// toggle, copy button, and raw-code auto-fencing.
// ============================================================

import { escapeHtml } from './utils.js';

let codeBlockCounter = 0;

export function splitHighlightedHtml(html) {
    const lines = [];
    const openTags = [];
    let current = '';
    let i = 0;
    while (i < html.length) {
        const ch = html[i];
        if (ch === '<') {
            const end = html.indexOf('>', i);
            if (end === -1) { current += html.slice(i); break; }
            const tag = html.slice(i, end + 1);
            current += tag;
            if (tag.startsWith('</')) openTags.pop();
            else if (!tag.endsWith('/>')) openTags.push(tag);
            i = end + 1;
            continue;
        }
        if (ch === '\n') {
            let closer = '';
            for (let k = openTags.length - 1; k >= 0; k--) closer += '</span>';
            lines.push(current + closer);
            current = openTags.join('');
            i++;
            continue;
        }
        current += ch;
        i++;
    }
    lines.push(current);
    return lines;
}

export function highlightToLines(code, lang) {
    let html;
    try {
        if (window.hljs && lang && window.hljs.getLanguage(lang)) {
            html = window.hljs.highlight(code, { language: lang, ignoreIllegals: true }).value;
        } else if (window.hljs) {
            html = window.hljs.highlightAuto(code).value;
        } else {
            html = escapeHtml(code);
        }
    } catch (err) {
        html = escapeHtml(code);
    }
    return splitHighlightedHtml(html);
}

export function buildCodeCanvas(lang, code) {
    const lines = highlightToLines(code, (lang || '').toLowerCase());
    const rows = lines.map((lineHtml, idx) =>
        `<tr><td class="ln">${idx + 1}</td><td class="lc">${lineHtml || ' '}</td></tr>`
    ).join('');
    const codeId = `code-${Date.now()}-${codeBlockCounter++}`;
    return `<div class="code-canvas wrap" data-code-id="${codeId}">
        <div class="code-canvas-header">
            <span class="code-lang">${escapeHtml(lang || 'text')}</span>
            <div class="code-actions">
                <button type="button" class="code-btn wrap-toggle active" data-target="${codeId}" title="Toggle line wrapping">
                    <i class="fa-solid fa-text-width"></i><span>wrap</span>
                </button>
                <button type="button" class="code-btn copy-btn" data-target="${codeId}" title="Copy code">
                    <i class="fa-solid fa-copy"></i><span>copy</span>
                </button>
            </div>
        </div>
        <div class="code-body">
            <table class="code-table" id="${codeId}" data-raw="${encodeURIComponent(code)}">${rows}</table>
        </div>
    </div>`;
}

export function wireCodeCanvasButtons(root) {
    root.querySelectorAll('.copy-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            const table = document.getElementById(btn.dataset.target);
            if (!table) return;
            const raw = decodeURIComponent(table.dataset.raw || '');
            navigator.clipboard.writeText(raw).then(() => {
                const original = btn.innerHTML;
                btn.innerHTML = '<i class="fa-solid fa-check"></i><span>copied</span>';
                setTimeout(() => { btn.innerHTML = original; }, 1200);
            });
        });
    });
    root.querySelectorAll('.wrap-toggle').forEach(btn => {
        btn.addEventListener('click', () => {
            const canvas = btn.closest('.code-canvas');
            canvas.classList.toggle('wrap');
            btn.classList.toggle('active');
        });
    });
}

const CODE_KEYWORDS_RE = /\b(def|function|class\s+\w+|import\s|from\s+\w+\s+import|const\s|let\s|var\s|return\b|#include|public\s+static|SELECT\s+.+\s+FROM|export\s+(default\s+)?|async\s+function|=>|console\.log|System\.out|print\()/;

function codeLikelihoodScore(block) {
    const lines = block.split('\n').filter(l => l.trim() !== '');
    if (lines.length === 0) return 0;

    const len = block.length;
    const symbolChars = (block.match(/[{}();=<>\[\]:|&]/g) || []).length;
    const symbolRatio = symbolChars / Math.max(len, 1);

    const indentLines = lines.filter(l => /^(\s{2,}|\t)/.test(l)).length;
    const indentRatio = indentLines / lines.length;

    const kwHits = (block.match(new RegExp(CODE_KEYWORDS_RE, 'g')) || []).length;

    const words = (block.toLowerCase().match(/[a-z]+/g)) || [];
    const stopwords = new Set(['the','is','a','an','and','or','of','to','in','on','for','with','this','that','it','as','be','are']);
    const stopRatio = words.length ? words.filter(w => stopwords.has(w)).length / words.length : 1;

    const opens = (block.match(/[{(\[]/g) || []).length;
    const closes = (block.match(/[)}\]]/g) || []).length;
    const balanceBonus = opens > 0 && Math.abs(opens - closes) <= 1 ? 1 : 0;

    const sentenceLike = (block.match(/[a-z]\.\s+[A-Z]/g) || []).length;

    return symbolRatio * 3
        + indentRatio * 2
        + Math.min(kwHits, 5) * 0.6
        + balanceBonus
        - stopRatio * 2
        - sentenceLike * 0.8;
}

function guessLang(block) {
    if (/^\s*(from\s+\w+\s+import|import\s+\w+|def\s+\w+\(|print\()/m.test(block)) return 'python';
    if (/\bconsole\.log\(|=>|const\s+\w+\s*=|let\s+\w+\s*=/.test(block)) return 'javascript';
    if (/<\/?[a-z][\s\S]*>/i.test(block) && /<html|<div|<body|<span/i.test(block)) return 'html';
    if (/^\s*(public|private)\s+(static\s+)?(class|void|int|String)\b/m.test(block)) return 'java';
    if (/^\s*SELECT\s+.+\s+FROM\s+/im.test(block)) return 'sql';
    if (/^\s*#include\s*</m.test(block)) return 'cpp';
    return '';
}

export function autoFenceRawCode(rawText) {
    if (typeof rawText !== 'string' || rawText.indexOf('```') !== -1) return rawText;

    const blocks = rawText.split(/\n{2,}/);
    let touchedAny = false;

    const out = blocks.map(block => {
        if (block.trim() === '') return block;
        if (block.split('\n').length < 2 && block.length < 40) return block;

        const score = codeLikelihoodScore(block);
        if (score >= 1.4) {
            touchedAny = true;
            const lang = guessLang(block);
            return '```' + lang + '\n' + block.replace(/\n$/, '') + '\n```';
        }
        return block;
    });

    return touchedAny ? out.join('\n\n') : rawText;
}
