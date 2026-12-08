// ============================================================
// js/shared/cards-ui.js
// Unified UI card dispatcher (Search, Astro, GitHub, File,
// File List, Media Grid, Generic KV) + renderInto() & wiring.
// ============================================================

import {
    escapeHtml, sanitizeUrl, looksLikeBareUrl,
    fileExtOf, isPlainObject, preferHttps
} from './utils.js';
import { extractInlineControlBlocks } from './control-blocks.js';
import { wireCodeCanvasButtons } from './code-canvas.js';
import {
    FILE_EXT_ICON, buildInlineLinkChip, buildHinaFileCardIfApplicable,
    wireHinaFileCards, linkifyEscaped
} from './links-media.js';
import { wireThinkBlocks } from './think-block.js';
import { renderInline, renderMarkup } from './markdown.js';
import {
    tryDetectSearchPayload, buildSearchResultsCard, buildLinkCard,
    wireGallery, tryDetectTitleLinkItems, buildTitleLinkCards
} from './cards-search.js';
import { buildGithubCard } from './cards-github.js';

export function wireRichContent(root) {
    if (!root) return;
    wireCodeCanvasButtons(root);
    wireHinaFileCards(root);
    wireGallery(root);
    wireThinkBlocks(root);
}

export function detectUiKind(uiType, data) {
    if (uiType === 'search' || uiType === 'search_results') return 'search';
    if (uiType === 'astro' || uiType === 'astrophysics' || uiType === 'space') return 'astro';
    if (uiType === 'github') return 'github';
    if (uiType === 'file') return 'file';
    if (data && typeof data === 'object' &&
        (Array.isArray(data.organic_results) || Array.isArray(data.ai_links))) {
        return 'search';
    }
    if (data && typeof data === 'object' && typeof data.kind === 'string' &&
        /^(repo|repo_search|issue_|pr_|actions_runs|commits|branches|releases|file|code_search|notifications)/.test(data.kind)) {
        return 'github';
    }
    if (data && typeof data === 'object' && !Array.isArray(data) &&
        typeof data.filename === 'string' && typeof data.view_url === 'string') {
        return 'file';
    }
    if (data && typeof data === 'object' && !Array.isArray(data) &&
        Array.isArray(data.files) && typeof data.file_count !== 'undefined') {
        return 'file_list';
    }
    return 'generic';
}

export function buildGenericValue(value, depth) {
    if (value === null || value === undefined) return '<span class="ui-null">—</span>';

    if (Array.isArray(value)) {
        if (!value.length) return '<span class="ui-null">—</span>';
        if (depth >= 3) return `<span class="ui-json-raw">${escapeHtml(JSON.stringify(value))}</span>`;
        const allPrimitive = value.every(v => !v || typeof v !== 'object');
        if (allPrimitive) {
            return `<div class="ui-chip-row">${value.map(v => `<span class="ui-chip">${escapeHtml(String(v))}</span>`).join('')}</div>`;
        }
        return `<div class="ui-array-list">${value.map(item =>
            `<div class="ui-array-item">${buildGenericValue(item, depth + 1)}</div>`
        ).join('')}</div>`;
    }

    if (isPlainObject(value)) {
        if (depth >= 3) return `<span class="ui-json-raw">${escapeHtml(JSON.stringify(value))}</span>`;
        const rows = Object.entries(value).map(([k, v]) => `
            <div class="ui-kv-row">
                <div class="ui-kv-key">${escapeHtml(String(k).replace(/_/g, ' '))}</div>
                <div class="ui-kv-value">${buildGenericValue(v, depth + 1)}</div>
            </div>`).join('');
        return `<div class="ui-kv-grid">${rows}</div>`;
    }

    if (typeof value === 'string' && looksLikeBareUrl(value)) {
        return buildInlineLinkChip(value);
    }
    if (typeof value === 'string') return linkifyEscaped(value);
    return escapeHtml(String(value));
}

export function buildGenericUiCard(data) {
    return `<div class="ui-card">
        <div class="ui-card-head">
            <span class="ui-card-badge"><i class="fa-solid fa-shapes"></i> Data</span>
        </div>
        <div class="ui-card-body">${buildGenericValue(data, 0)}</div>
    </div>`;
}

export function buildFileUiCard(data) {
    if (!data || typeof data !== 'object') return buildGenericUiCard(data);
    const rawViewUrl = typeof data.view_url === 'string' ? data.view_url : '';
    let viewUrl = rawViewUrl;
    if (rawViewUrl && !/^https?:\/\//i.test(rawViewUrl)) {
        try { viewUrl = new URL(rawViewUrl, window.location.origin).href; } catch (e) { viewUrl = rawViewUrl; }
    }
    const card = buildHinaFileCardIfApplicable(viewUrl, data.display_name);
    if (card) return card;
    return buildGenericUiCard(data);
}

export function buildFileListUiCard(data) {
    const files = Array.isArray(data.files) ? data.files : [];
    if (!files.length) return buildGenericUiCard(data);

    const rows = files.map(f => {
        const label = (f && typeof f.display_name === 'string' && f.display_name.trim())
            ? f.display_name.trim()
            : (f && typeof f.filename === 'string' ? f.filename : 'file');
        const ext = fileExtOf(label);
        const iconClass = FILE_EXT_ICON[ext] || 'fa-file-lines';
        return `<div class="hina-file-card hina-file-card-compact">
            <div class="hina-file-icon"><i class="fa-solid ${iconClass}"></i></div>
            <div class="hina-file-info">
                <div class="hina-file-name">${escapeHtml(label)}</div>
                <div class="hina-file-sub">${ext ? escapeHtml(ext.toUpperCase()) + ' file' : 'File'}</div>
            </div>
        </div>`;
    }).join('');

    return `<div class="ui-card">
        <div class="ui-card-head">
            <span class="ui-card-badge"><i class="fa-solid fa-folder-open"></i> ${files.length} file${files.length === 1 ? '' : 's'}</span>
        </div>
        <div class="ui-card-body hina-file-grid">${rows}</div>
    </div>`;
}

export function tryDetectMediaArray(data) {
    if (!Array.isArray(data) || !data.length) return null;
    const items = [];
    for (const obj of data) {
        if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return null;
        const rawUrl = obj.media_url || obj.image_url || obj.imageUrl || obj.url || obj.link || obj.href;
        if (typeof rawUrl !== 'string') return null;
        const safeUrl = sanitizeUrl(rawUrl);
        if (!safeUrl) return null;

        const title = obj.title || obj.name || obj.label || obj.caption || '';
        let mediaType = typeof obj.media_type === 'string' ? obj.media_type.trim().toLowerCase() : '';
        if (!mediaType) {
            if (obj.image_url || obj.imageUrl) mediaType = 'image';
            else if (/\.(mp4|webm|mov|m4v)(\?|$)/i.test(safeUrl)) mediaType = 'video';
            else if (/\.(mp3|wav|ogg|m4a|flac)(\?|$)/i.test(safeUrl)) mediaType = 'audio';
            else if (/\.(png|jpe?g|gif|webp|avif|svg)(\?|$)/i.test(safeUrl)) mediaType = 'image';
            else mediaType = 'file';
        }
        items.push({ title: String(title), url: safeUrl, mediaType });
    }
    return items;
}

export function buildMediaGridCard(items, opts) {
    const big = !!(opts && opts.big);
    const sizeClass = big ? ' gallery-thumb-lg' : '';
    const gridSizeClass = big ? ' gallery-grid-lg' : '';
    const singleTrack = items.length === 1;

    const cards = items.map(it => {
        if (it.mediaType === 'image') {
            return `<button type="button" class="gallery-thumb${sizeClass}"
                data-full="${escapeHtml(it.url)}"
                data-source=""
                title="${escapeHtml(it.title || 'Open image')}">
                <img src="${escapeHtml(it.url)}" alt="${escapeHtml(it.title || '')}" loading="lazy"
                     onerror="this.closest('.gallery-thumb').classList.add('link-media-broken')">
                <span class="gallery-thumb-overlay">
                    <i class="fa-solid fa-up-right-and-down-left-from-center"></i>
                    ${it.title ? `<span class="gallery-thumb-host">${escapeHtml(it.title)}</span>` : ''}
                </span>
            </button>`;
        }
        if (it.mediaType === 'video') {
            const src = preferHttps(it.url);
            return `<div class="gallery-thumb gallery-media-tile${sizeClass}" title="${escapeHtml(it.title || 'Video')}">
                <video src="${escapeHtml(src)}" controls preload="metadata"${singleTrack ? ' autoplay' : ''}
                    onerror="this.closest('.gallery-media-tile').classList.add('link-media-broken'); this.insertAdjacentHTML('afterend', '<div style=&quot;opacity:.7;font-size:.85em;margin-top:4px;&quot;>Playback failed — the source link may be unreachable or not HTTPS-compatible.</div>')"></video>
                ${it.title ? `<span class="gallery-thumb-overlay"><span class="gallery-thumb-host">${escapeHtml(it.title)}</span></span>` : ''}
            </div>`;
        }
        if (it.mediaType === 'audio') {
            const src = preferHttps(it.url);
            return `<div class="gallery-thumb gallery-media-tile gallery-audio-tile${sizeClass}" title="${escapeHtml(it.title || 'Audio')}">
                <i class="fa-solid fa-music gallery-audio-icon"></i>
                <div class="gallery-audio-title">${escapeHtml(it.title || 'Audio clip')}</div>
                <audio src="${escapeHtml(src)}" controls preload="auto"${singleTrack ? ' autoplay' : ''}
                    onerror="this.closest('.gallery-audio-tile').classList.add('link-media-broken'); this.insertAdjacentHTML('afterend', '<div style=&quot;opacity:.7;font-size:.85em;margin-top:4px;&quot;>Playback failed — the source link may be unreachable or not HTTPS-compatible.</div>')"></audio>
            </div>`;
        }
        return buildLinkCard(it.url, it.title || 'Open file');
    }).join('');

    const icon = items.every(it => it.mediaType === 'image') ? 'fa-images'
        : items.every(it => it.mediaType === 'video') ? 'fa-film'
        : items.every(it => it.mediaType === 'audio') ? 'fa-music'
        : 'fa-shapes';

    return `<div class="search-links-heading"><i class="fa-solid ${icon}"></i> Media <span class="search-links-count">${items.length}</span></div>
    <div class="gallery-grid${gridSizeClass}">${cards}</div>`;
}

export function buildAstroCard(data) {
    const mediaItems = tryDetectMediaArray(data);
    if (mediaItems) {
        return `<div class="astro-card">
            <div class="astro-card-head">
                <span class="astro-card-badge"><i class="fa-solid fa-meteor"></i> Astrophysics</span>
            </div>
            <div class="astro-body">${buildMediaGridCard(mediaItems, { big: true })}</div>
        </div>`;
    }

    let body;
    if (typeof data === 'string') {
        body = `<div class="astro-body">${renderMarkup(data)}</div>`;
    } else if (data && typeof data === 'object') {
        const title = typeof data.title === 'string' ? data.title : '';
        const text = typeof data.summary === 'string' ? data.summary
            : typeof data.text === 'string' ? data.text : '';
        const rest = { ...data };
        delete rest.title; delete rest.summary; delete rest.text;
        const restKeys = Object.keys(rest);
        body = `
            ${title ? `<div class="astro-title">${escapeHtml(title)}</div>` : ''}
            ${text ? `<div class="astro-body">${renderMarkup(text)}</div>` : ''}
            ${restKeys.length ? `<div class="astro-meta">${buildGenericValue(rest, 0)}</div>` : ''}`;
    } else {
        body = `<div class="astro-body">${renderInline(escapeHtml(String(data ?? '')))}</div>`;
    }

    return `<div class="astro-card">
        <div class="astro-card-head">
            <span class="astro-card-badge"><i class="fa-solid fa-meteor"></i> Astrophysics</span>
        </div>
        ${body}
    </div>`;
}

export function buildUiDataCard(uiType, data) {
    const kind = detectUiKind(uiType, data);
    if (kind === 'search') return buildSearchResultsCard(data);
    if (kind === 'astro') return buildAstroCard(data);
    if (kind === 'github') return buildGithubCard(data, buildGenericValue);
    if (kind === 'file') return buildFileUiCard(data);
    if (kind === 'file_list') return buildFileListUiCard(data);
    const mediaItems = tryDetectMediaArray(data);
    if (mediaItems) return buildMediaGridCard(mediaItems, { big: false });
    return buildGenericUiCard(data);
}

export function renderInto(el, rawText, ctx) {
    const { clean } = extractInlineControlBlocks(rawText);
    rawText = clean;

    const searchData = tryDetectSearchPayload(rawText);
    if (searchData) {
        el.innerHTML = buildSearchResultsCard(searchData);
        wireRichContent(el);
        return;
    }

    const titleLinkItems = tryDetectTitleLinkItems(rawText);
    if (titleLinkItems && titleLinkItems.length >= 2) {
        el.innerHTML = buildTitleLinkCards(titleLinkItems);
        wireRichContent(el);
        return;
    }

    el.innerHTML = renderMarkup(rawText, ctx);
    wireRichContent(el);
    if (ctx && ctx.streaming) {
        el.insertAdjacentHTML('beforeend', '<span class="stream-caret"></span>');
    }
}
