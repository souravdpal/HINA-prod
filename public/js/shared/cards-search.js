// ============================================================
// js/shared/cards-search.js
// Search result cards, link cards, image galleries, lightbox,
// and title/image-link item extraction.
// ============================================================

import { escapeHtml, sanitizeUrl, hostnameOf, faviconUrl } from './utils.js';
import { pyLiteralToJson } from './control-blocks.js';
import { splitThinkBlocks, buildThinkBlock } from './think-block.js';
import { renderInline } from './markdown.js';

let lightboxEl = null;

export function tryDetectSearchPayload(rawText) {
    if (typeof rawText !== 'string') return null;
    const trimmed = rawText.trim();
    if (!trimmed.startsWith('{')) return null;
    let obj;
    try { obj = JSON.parse(trimmed); } catch (e) { return null; }
    if (obj && typeof obj === 'object' &&
        (Array.isArray(obj.ai_links) || Array.isArray(obj.organic_results))) {
        return obj;
    }
    return null;
}

function cleanOverviewLines(raw) {
    return raw.split('\n').map(l => l.trim()).filter(l => {
        if (!l) return false;
        const words = l.split(/\s+/).filter(Boolean);
        const endsPunct = /[.!?:]$/.test(l);
        const looksLikeBadge = l.length <= 28 && words.length <= 4 && !endsPunct &&
            (/^\+\d+$/.test(l) || /^[A-Z][\w.&'· -]*$/.test(l));
        return !looksLikeBadge;
    });
}

function buildOverviewHtml(rawOverview) {
    const { text: withoutThink, blocks } = splitThinkBlocks(rawOverview);
    const thinkHtml = blocks
        .map(b => buildThinkBlock(b.inner, b.open, null, null, false))
        .join('');
    const cleanOverview = withoutThink.replace(/\u0001TH\d+\u0001/g, '').trim();

    const lines = cleanOverviewLines(cleanOverview);
    let html = '', buf = [], list = [];
    const flushPara = () => { if (buf.length) { html += `<p>${renderInline(buf.join(' '))}</p>`; buf = []; } };
    const flushList = () => {
        if (list.length) html += `<ul class="md-list">${list.map(it => `<li>${renderInline(it)}</li>`).join('')}</ul>`;
        list = [];
    };
    for (let i = 0; i < lines.length; i++) {
        const l = lines[i];
        const next = lines[i + 1];

        const bullet = l.match(/^\s*[-*•]\s+(.*)$/);
        if (bullet) { flushPara(); list.push(bullet[1].trim()); continue; }
        flushList();

        const stripped = l.replace(/^\*+\s*/, '').replace(/\s*\*+$/, '');
        const words = stripped.split(/\s+/).filter(Boolean).length;
        const isHeading = words <= 6 && !/[.!?:]$/.test(stripped) && next && next.split(/\s+/).filter(Boolean).length >= 5;
        if (isHeading) { flushPara(); html += `<h4 class="search-overview-heading">${escapeHtml(stripped)}</h4>`; }
        else buf.push(stripped);
    }
    flushPara();
    flushList();
    return thinkHtml + html;
}

export function buildLinkCard(url, title) {
    const safe = sanitizeUrl(url);
    if (!safe) return '';
    const host = hostnameOf(safe);
    const label = (title && title.trim()) ? title.trim() : host;
    return `<a class="search-link-card" href="${escapeHtml(safe)}" target="_blank" rel="noopener noreferrer">
        <img class="search-link-favicon" src="${faviconUrl(safe)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">
        <div class="search-link-body">
            <div class="search-link-title">${escapeHtml(label)}</div>
            <div class="search-link-host"><i class="fa-solid fa-link"></i>${escapeHtml(host)}</div>
        </div>
        <i class="fa-solid fa-arrow-up-right-from-square search-link-go"></i>
    </a>`;
}

function upscaleImageUrl(url) {
    try {
        const u = new URL(url);
        const inner = u.searchParams.get('u');
        if (inner) {
            const innerUrl = new URL(decodeURIComponent(inner));
            if (innerUrl.searchParams.has('w')) innerUrl.searchParams.set('w', '1200');
            if (innerUrl.searchParams.has('h')) innerUrl.searchParams.set('h', '1200');
            if (innerUrl.searchParams.has('pid')) innerUrl.searchParams.set('pid', 'Api');
            u.searchParams.set('u', encodeURIComponent(innerUrl.href));
        }
        return u.href;
    } catch (e) { return url; }
}

export function buildImageGallery(imageLinks, sourceItems) {
    const safeImages = imageLinks.map(sanitizeUrl).filter(Boolean);
    if (!safeImages.length) return '';

    const cards = safeImages.map((raw, i) => {
        const hq = upscaleImageUrl(raw);
        const source = sourceItems[i] || null;
        const host = source ? hostnameOf(source.url) : '';
        return `<button type="button" class="gallery-thumb"
            data-full="${escapeHtml(hq)}"
            data-source="${source ? escapeHtml(source.url) : ''}"
            title="${escapeHtml(source && source.title ? source.title : 'Open image')}">
            <img src="${escapeHtml(raw)}" data-hq="${escapeHtml(hq)}" alt="" loading="lazy"
                 onerror="this.onerror=null;this.src=this.dataset.hq;">
            <span class="gallery-thumb-overlay">
                <i class="fa-solid fa-up-right-and-down-left-from-center"></i>
                ${host ? `<span class="gallery-thumb-host">${escapeHtml(host)}</span>` : ''}
            </span>
        </button>`;
    }).join('');

    return `<div class="search-links-heading"><i class="fa-solid fa-images"></i> Images <span class="search-links-count">${safeImages.length}</span></div>
    <div class="gallery-grid">${cards}</div>`;
}

function ensureLightbox() {
    if (lightboxEl) return lightboxEl;
    lightboxEl = document.createElement('div');
    lightboxEl.className = 'img-lightbox hidden';
    lightboxEl.innerHTML = `
        <div class="img-lightbox-backdrop"></div>
        <div class="img-lightbox-content">
            <button type="button" class="img-lightbox-close" aria-label="Close"><i class="fa-solid fa-xmark"></i></button>
            <img class="img-lightbox-img" src="" alt="">
            <a class="img-lightbox-visit" href="#" target="_blank" rel="noopener noreferrer">
                <i class="fa-solid fa-arrow-up-right-from-square"></i> Open source
            </a>
        </div>`;
    document.body.appendChild(lightboxEl);
    const close = () => lightboxEl.classList.add('hidden');
    lightboxEl.querySelector('.img-lightbox-backdrop').addEventListener('click', close);
    lightboxEl.querySelector('.img-lightbox-close').addEventListener('click', close);
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
    return lightboxEl;
}

export function openLightbox(fullUrl, sourceUrl) {
    const box = ensureLightbox();
    const img = box.querySelector('.img-lightbox-img');
    const visit = box.querySelector('.img-lightbox-visit');
    img.src = fullUrl;
    visit.href = sourceUrl || fullUrl;
    visit.classList.toggle('hidden', !sourceUrl && !fullUrl);
    box.classList.remove('hidden');
}

export function wireGallery(root) {
    root.querySelectorAll('.gallery-thumb').forEach(btn => {
        if (btn.dataset.full) {
            btn.addEventListener('click', () => {
                openLightbox(btn.dataset.full, btn.dataset.source || null);
            });
        }
    });
}

function extractJsonObjectStrings(rawText) {
    const objs = [];
    let depth = 0, start = -1, inStr = false, esc = false;
    for (let i = 0; i < rawText.length; i++) {
        const c = rawText[i];
        if (inStr) {
            if (esc) esc = false;
            else if (c === '\\') esc = true;
            else if (c === '"') inStr = false;
            continue;
        }
        if (c === '"') { inStr = true; continue; }
        if (c === '{') { if (depth === 0) start = i; depth++; }
        else if (c === '}') {
            depth = Math.max(0, depth - 1);
            if (depth === 0 && start !== -1) { objs.push(rawText.slice(start, i + 1)); start = -1; }
        }
    }
    return objs;
}

function normalizeLooseEscapes(s) {
    return s.replace(/\\n/g, '\n').replace(/\\t/g, ' ').replace(/\\r/g, '');
}

export function tryDetectTitleLinkItems(rawText) {
    if (typeof rawText !== 'string' || !rawText.includes('{')) return null;
    const candidates = extractJsonObjectStrings(rawText);
    if (!candidates.length) return null;

    const items = [];
    candidates.forEach(str => {
        let obj = null;
        try { obj = JSON.parse(str); }
        catch (e) {
            try { obj = JSON.parse(normalizeLooseEscapes(str)); }
            catch (e2) {
                try { obj = JSON.parse(pyLiteralToJson(str)); } catch (e3) {}
            }
        }
        if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return;

        const title = obj.title || obj.name || obj.label || obj.caption;
        const url = obj.image_url || obj.imageUrl || obj.url || obj.link || obj.href;
        if (typeof url !== 'string') return;
        const safeUrl = sanitizeUrl(url);
        if (!safeUrl) return;

        const isImage = /\.(png|jpe?g|gif|webp|avif|svg)(\?|~|$)/i.test(safeUrl) ||
            /image/i.test(String(obj.image_url || obj.imageUrl || ''));
        items.push({ title: title ? String(title) : '', url: safeUrl, isImage });
    });

    return items.length >= 1 ? items : null;
}

export function buildTitleLinkCards(items) {
    const cards = items.map(it => {
        if (it.isImage) {
            return `<a class="link-media-card" href="${escapeHtml(it.url)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(it.title || 'Open image')}">
                <div class="link-media-thumb">
                    <img src="${escapeHtml(it.url)}" alt="${escapeHtml(it.title || '')}" loading="lazy"
                         onerror="this.closest('.link-media-card').classList.add('link-media-broken')">
                </div>
                ${it.title ? `<div class="link-media-title">${escapeHtml(it.title)}</div>` : ''}
                <i class="fa-solid fa-arrow-up-right-from-square link-media-go"></i>
            </a>`;
        }
        return buildLinkCard(it.url, it.title);
    }).filter(Boolean).join('');

    return `<div class="search-links-heading"><i class="fa-solid fa-images"></i> Results <span class="search-links-count">${items.length}</span></div>
    <div class="link-media-grid">${cards}</div>`;
}

export function buildSearchResultsCard(data) {
    const query = typeof data.query === 'string' ? data.query : '';
    const overviewHtml = typeof data.ai_overview_text === 'string' ? buildOverviewHtml(data.ai_overview_text) : '';

    const seen = new Set();
    const items = [];
    (Array.isArray(data.organic_results) ? data.organic_results : []).forEach(r => {
        if (r && r.link && !seen.has(r.link)) { seen.add(r.link); items.push({ url: r.link, title: r.title }); }
    });
    (Array.isArray(data.ai_links) ? data.ai_links : []).forEach(u => {
        if (u && !seen.has(u)) { seen.add(u); items.push({ url: u, title: '' }); }
    });
    const linksHtml = items.map(it => buildLinkCard(it.url, it.title)).filter(Boolean).join('');

    const imageLinks = Array.isArray(data.image_links) ? data.image_links : [];
    const galleryHtml = buildImageGallery(imageLinks, items);

    return `<div class="search-card">
        <div class="search-card-head">
            <span class="search-card-badge"><i class="fa-solid fa-magnifying-glass"></i> Web results${query ? ` for "${escapeHtml(query)}"` : ''}</span>
        </div>
        ${overviewHtml ? `<div class="search-overview">${overviewHtml}</div>` : ''}
        ${galleryHtml}
        ${linksHtml ? `<div class="search-links-heading"><i class="fa-solid fa-layer-group"></i> Sources <span class="search-links-count">${items.length}</span></div>
        <div class="search-links-grid">${linksHtml}</div>` : ''}
    </div>`;
}
