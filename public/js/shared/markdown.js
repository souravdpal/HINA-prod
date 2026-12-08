// ============================================================
// js/shared/markdown.js
// Block & inline markdown parser (headings, lists, blockquotes,
// pipe tables, squished tables, code blocks, <think> blocks).
// ============================================================

import { linkifyEscaped, LOCAL_VIDEO_PATH_RE, buildVideoEmbedIfApplicable } from './links-media.js';
import { buildCodeCanvas, autoFenceRawCode } from './code-canvas.js';
import { splitThinkBlocks, buildThinkBlock } from './think-block.js';

export function renderInline(s) {
    s = linkifyEscaped(s);
    s = s.replace(/`([^`\n]+?)`/g, '<code>$1</code>');
    s = s.replace(/\*\*([^*]+?)\*\*/g, '<strong class="md-bold">$1</strong>');
    s = s.replace(/(?<!\*)\*([^*\n]+?)\*(?!\*)/g, '<strong class="md-bold">$1</strong>');
    s = s.replace(/%([^%]+?)%/g, '<span class="md-highlight">$1</span>');
    return s;
}

export function renderMarkup(rawText, ctx) {
    rawText = autoFenceRawCode(rawText);

    const { text: textAfterThink, blocks } = splitThinkBlocks(rawText);

    const thinkBlocks = blocks.map((b, i) => {
        let stableLen = null, elapsedSeconds = null, expanded = !b.open;
        if (ctx) {
            if (!ctx.thinkMeta) ctx.thinkMeta = [];
            let meta = ctx.thinkMeta[i];
            if (!meta) { meta = { startedAt: Date.now(), closedAt: null, elapsed: null }; ctx.thinkMeta[i] = meta; }
            stableLen = meta.stableLen || 0;
            if (!b.open && meta.elapsed === null) meta.elapsed = (Date.now() - meta.startedAt) / 1000;
            elapsedSeconds = meta.elapsed;
            if (b.open) {
                expanded = true;
            } else {
                if (!meta.closedAt) meta.closedAt = Date.now();
                expanded = (Date.now() - meta.closedAt) < 1100;
            }
            meta.stableLen = b.inner.length;
        }
        const marker = `\u0001TH${i}\u0001`;
        return { marker, html: buildThinkBlock(b.inner, b.open, stableLen, elapsedSeconds, expanded) };
    });

    const codeBlocks = [];
    const text = textAfterThink.replace(/```(\w+)?\n?([\s\S]*?)```/g, (match, lang, code) => {
        const marker = `\u0001CB${codeBlocks.length}\u0001`;
        codeBlocks.push({ marker, html: buildCodeCanvas(lang, code.replace(/\n$/, '')) });
        return marker;
    });

    const lines = text.split('\n');
    let html = '';
    let para = [];
    let list = null;

    const TABLE_SEP_RE = /^\s*\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$/;
    const looksLikeTableRow = (l) => /\|/.test(l);
    const splitTableRow = (l) => {
        let s = l.trim();
        if (s.startsWith('|')) s = s.slice(1);
        if (s.endsWith('|')) s = s.slice(0, -1);
        return s.split('|').map(c => c.trim());
    };
    const buildTable = (headerCells, aligns, bodyRows) => {
        const alignStyle = (i) => {
            const a = aligns[i];
            if (a === 'center') return ' style="text-align:center"';
            if (a === 'right') return ' style="text-align:right"';
            return '';
        };
        const thead = `<tr>${headerCells.map((c, i) => `<th${alignStyle(i)}>${renderInline(c)}</th>`).join('')}</tr>`;
        const tbody = bodyRows.map(row => `<tr>${headerCells.map((_, i) =>
            `<td${alignStyle(i)}>${renderInline(row[i] !== undefined ? row[i] : '')}</td>`).join('')}</tr>`).join('');
        return `<div class="md-table-wrap"><table class="md-table"><thead>${thead}</thead><tbody>${tbody}</tbody></table></div>`;
    };
    const buildTableFromRowLines = (rowLines) => {
        if (rowLines.length < 2 || !TABLE_SEP_RE.test(rowLines[1])) return null;
        const headerCells = splitTableRow(rowLines[0]);
        const sepCells = splitTableRow(rowLines[1]);
        const aligns = sepCells.map(c => {
            const left = c.startsWith(':'), right = c.endsWith(':');
            if (left && right) return 'center';
            if (right) return 'right';
            if (left) return 'left';
            return '';
        });
        const bodyRows = rowLines.slice(2).filter(r => r.trim()).map(splitTableRow);
        return buildTable(headerCells, aligns, bodyRows);
    };
    const trySquishedTable = (joined) => {
        const s = joined.trim();
        if ((s.match(/\|/g) || []).length < 6) return null;
        if (!/\|\s*[-: ]{3,}\s*\|/.test(s)) return null;
        const rowLines = s.split(/\|\s*\|/).map((chunk, i, arr) => {
            let piece = chunk.trim();
            if (i > 0) piece = '|' + piece;
            if (i < arr.length - 1) piece = piece + '|';
            return piece;
        });
        return buildTableFromRowLines(rowLines);
    };

    const flushPara = () => {
        if (para.length) {
            const joined = para.join(' ').trim();
            const squished = trySquishedTable(joined);
            if (squished) {
                html += squished;
                para = [];
                return;
            }
            const soleVideo = LOCAL_VIDEO_PATH_RE.test(joined) ? buildVideoEmbedIfApplicable(joined) : null;
            html += soleVideo ? soleVideo : `<p>${renderInline(joined)}</p>`;
            para = [];
        }
    };
    const flushList = () => {
        if (list && list.items.length) {
            const tag = list.type;
            html += `<${tag} class="md-list">${list.items.map(it => `<li>${renderInline(it)}</li>`).join('')}</${tag}>`;
        }
        list = null;
    };

    for (let li = 0; li < lines.length; li++) {
        const rawLine = lines[li];
        const line = rawLine.replace(/\s+$/, '');

        if (!line.trim()) { flushPara(); flushList(); continue; }

        if (/^\u0001CB\d+\u0001$/.test(line.trim())) {
            flushPara(); flushList();
            html += line.trim();
            continue;
        }

        if (looksLikeTableRow(line) && li + 1 < lines.length && TABLE_SEP_RE.test(lines[li + 1])) {
            flushPara(); flushList();
            let j = li + 2;
            const rowLines = [line, lines[li + 1]];
            while (j < lines.length && lines[j].trim() && looksLikeTableRow(lines[j]) && !/^\u0001CB\d+\u0001$/.test(lines[j].trim())) {
                rowLines.push(lines[j]);
                j++;
            }
            const tableHtml = buildTableFromRowLines(rowLines);
            html += tableHtml || `<p>${renderInline(line)}</p>`;
            li = j - 1;
            continue;
        }

        const heading = line.match(/^(#{1,4})\s+(.*)$/);
        if (heading) {
            flushPara(); flushList();
            const level = Math.min(heading[1].length + 2, 6);
            html += `<h${level} class="md-heading">${renderInline(heading[2].trim())}</h${level}>`;
            continue;
        }

        const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
        if (bullet) {
            flushPara();
            if (!list || list.type !== 'ul') { flushList(); list = { type: 'ul', items: [] }; }
            list.items.push(bullet[1].trim());
            continue;
        }

        const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
        if (numbered) {
            flushPara();
            if (!list || list.type !== 'ol') { flushList(); list = { type: 'ol', items: [] }; }
            list.items.push(numbered[1].trim());
            continue;
        }

        const quote = line.match(/^\s*>\s?(.*)$/);
        if (quote) {
            flushPara(); flushList();
            html += `<blockquote class="md-quote">${renderInline(quote[1].trim())}</blockquote>`;
            continue;
        }

        flushList();
        para.push(line.trim());
    }
    flushPara();
    flushList();

    codeBlocks.forEach(cb => {
        const re = new RegExp(`<p>\\s*${cb.marker}\\s*</p>|${cb.marker}`, 'g');
        html = html.replace(re, cb.html);
    });

    thinkBlocks.forEach(tb => {
        const re = new RegExp(`<p>\\s*${tb.marker}\\s*</p>|${tb.marker}`, 'g');
        html = html.replace(re, tb.html);
    });

    return html || `<p>${renderInline(text)}</p>`;
}
