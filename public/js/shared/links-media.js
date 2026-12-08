// ============================================================
// js/shared/links-media.js
// Inline link chips, YouTube/Vimeo/native video embeds, HINA
// generated file cards, and the full-screen code-view modal.
// ============================================================

import {
    URL_RE, escapeHtml, stripTrailingPunct, sanitizeUrl,
    hostnameOf, faviconUrl, fileExtOf, fileNameOf
} from './utils.js';
import { buildCodeCanvas, wireCodeCanvasButtons } from './code-canvas.js';

let videoPlayerCounter = 0;
let hinaFileCardCounter = 0;
let hinaFileModalEl = null;

export const LOCAL_VIDEO_PATH_RE = /^(?:[a-zA-Z]:\\|\/|\.\.?\/)[^\s<>"'`]*\.(mp4|webm|ogg|ogv|mov|m4v|mkv)$/i;
const VIDEO_FILE_RE = /\.(mp4|webm|ogg|ogv|mov|m4v|mkv)(\?.*)?$/i;
const HINA_FILE_LINK_RE = /\/download\/hina\/files\/([^\/?#\s"'<>]+)\/?$/i;

export const FILE_EXT_LANG = {
    js: 'javascript', jsx: 'jsx', ts: 'typescript', tsx: 'tsx',
    py: 'python', rb: 'ruby', go: 'go', rs: 'rust', java: 'java',
    c: 'c', h: 'c', cpp: 'cpp', cc: 'cpp', cs: 'csharp',
    php: 'php', sh: 'bash', bash: 'bash', zsh: 'bash',
    html: 'xml', htm: 'xml', xml: 'xml', css: 'css', scss: 'scss',
    json: 'json', yml: 'yaml', yaml: 'yaml', sql: 'sql',
    md: 'markdown', txt: 'plaintext', csv: 'plaintext',
    kt: 'kotlin', swift: 'swift', dart: 'dart', lua: 'lua'
};

export const FILE_EXT_ICON = {
    js: 'fa-js', jsx: 'fa-react', ts: 'fa-js', tsx: 'fa-react',
    py: 'fa-python', html: 'fa-html5', htm: 'fa-html5',
    css: 'fa-css3-alt', scss: 'fa-css3-alt', java: 'fa-java',
    php: 'fa-php', sh: 'fa-terminal', bash: 'fa-terminal',
    md: 'fa-markdown', json: 'fa-code'
};

export function buildInlineLinkChip(rawUrl) {
    const safe = sanitizeUrl(rawUrl);
    if (!safe) return escapeHtml(rawUrl);
    const host = hostnameOf(safe);
    return `<a class="text-link-chip" href="${escapeHtml(safe)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(safe)}">` +
        `<img class="text-link-favicon" src="${faviconUrl(safe)}" alt="" loading="lazy" onerror="this.style.display='none'">` +
        `<span>${escapeHtml(host)}</span>` +
        `<i class="fa-solid fa-arrow-up-right-from-square"></i></a>`;
}

function extractYouTubeId(url) {
    try {
        const u = new URL(url);
        const host = u.hostname.replace(/^www\./, '');
        if (host === 'youtu.be') {
            const id = u.pathname.slice(1).split('/')[0];
            return id || null;
        }
        if (host === 'youtube.com' || host === 'm.youtube.com' || host === 'music.youtube.com') {
            if (u.pathname === '/watch') return u.searchParams.get('v');
            const shortsMatch = u.pathname.match(/^\/(shorts|embed|live)\/([^/?]+)/);
            if (shortsMatch) return shortsMatch[2];
        }
    } catch (e) {}
    return null;
}

function extractVimeoId(url) {
    try {
        const u = new URL(url);
        const host = u.hostname.replace(/^www\./, '');
        if (host !== 'vimeo.com' && host !== 'player.vimeo.com') return null;
        const m = u.pathname.match(/(\d{6,})/);
        return m ? m[1] : null;
    } catch (e) { return null; }
}

function buildPlayerChrome(iconClass, label, bodyHtml, extraClass) {
    const safeLabel = escapeHtml(label);
    return `<div class="video-embed-wrap ${extraClass || ''}">
        <div class="video-embed-titlebar">
            <span class="video-embed-dots"><i></i><i></i><i></i></span>
            <i class="${iconClass} video-embed-titleicon"></i>
            <span class="video-embed-title" title="${safeLabel}">${safeLabel}</span>
        </div>
        <div class="video-embed-body">${bodyHtml}</div>
    </div>`;
}

function buildYouTubeEmbed(videoId) {
    const src = `https://www.youtube-nocookie.com/embed/${encodeURIComponent(videoId)}?rel=0&modestbranding=1`;
    const body = `<div class="video-embed-ratio">
            <iframe src="${src}" title="YouTube video player" loading="lazy"
                allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
                referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe>
        </div>`;
    return buildPlayerChrome('fa-brands fa-youtube', 'YouTube', body, 'video-embed-site');
}

function buildVimeoEmbed(videoId) {
    const src = `https://player.vimeo.com/video/${encodeURIComponent(videoId)}`;
    const body = `<div class="video-embed-ratio">
            <iframe src="${src}" title="Vimeo video player" loading="lazy"
                allow="autoplay; fullscreen; picture-in-picture; clipboard-write" allowfullscreen></iframe>
        </div>`;
    return buildPlayerChrome('fa-brands fa-vimeo-v', 'Vimeo', body, 'video-embed-site');
}

function buildNativeVideoEmbed(src, displayLabel) {
    const id = `hina-video-${Date.now()}-${videoPlayerCounter++}`;
    const safeSrc = escapeHtml(src);
    const body = `<div class="video-embed-ratio video-embed-native-ratio">
            <video id="${id}" class="video-embed-native-el" controls preload="metadata" playsinline>
                <source src="${safeSrc}">
                Your browser can't play this video file directly.
            </video>
        </div>`;
    return buildPlayerChrome('fa-solid fa-play', displayLabel, body, 'video-embed-native');
}

export function buildVideoEmbedIfApplicable(rawUrl) {
    if (typeof rawUrl !== 'string' || !rawUrl.trim()) return null;
    const trimmed = stripTrailingPunct(rawUrl.trim());

    if (LOCAL_VIDEO_PATH_RE.test(trimmed)) {
        return buildNativeVideoEmbed(trimmed, fileNameOf(trimmed));
    }

    let u;
    try { u = new URL(trimmed); } catch (e) { return null; }

    if (u.protocol === 'file:') {
        return buildNativeVideoEmbed(trimmed, fileNameOf(u.pathname));
    }
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;

    const ytId = extractYouTubeId(trimmed);
    if (ytId) return buildYouTubeEmbed(ytId);

    const vimeoId = extractVimeoId(trimmed);
    if (vimeoId) return buildVimeoEmbed(vimeoId);

    if (VIDEO_FILE_RE.test(trimmed)) {
        return buildNativeVideoEmbed(trimmed, fileNameOf(trimmed));
    }

    return null;
}

export function buildHinaFileCardIfApplicable(rawUrl, displayName) {
    if (typeof rawUrl !== 'string' || !rawUrl.trim()) return null;
    const trimmed = stripTrailingPunct(rawUrl.trim());
    const safe = sanitizeUrl(trimmed);
    if (!safe) return null;
    const m = HINA_FILE_LINK_RE.exec(safe);
    if (!m) return null;

    const rawFilename = decodeURIComponent(m[1]);
    const label = (typeof displayName === 'string' && displayName.trim()) ? displayName.trim() : rawFilename;
    const ext = fileExtOf(label) || fileExtOf(rawFilename);
    const iconClass = FILE_EXT_ICON[ext] || 'fa-file-lines';
    const cardId = `hina-file-${Date.now()}-${hinaFileCardCounter++}`;
    const downloadUrl = safe.replace(/\/?$/, '') + '/save';

    return `<div class="hina-file-card" id="${cardId}" data-view-url="${escapeHtml(safe)}" data-download-url="${escapeHtml(downloadUrl)}" data-filename="${escapeHtml(label)}" data-ext="${escapeHtml(ext)}">
        <div class="hina-file-icon"><i class="fa-solid ${iconClass}"></i></div>
        <div class="hina-file-info">
            <div class="hina-file-name">${escapeHtml(label)}</div>
            <div class="hina-file-sub">${ext ? escapeHtml(ext.toUpperCase()) + ' file' : 'File'} · from HINA</div>
        </div>
        <div class="hina-file-actions">
            <button type="button" class="hina-file-btn hina-file-view-btn" data-target="${cardId}" title="View">
                <i class="fa-solid fa-eye"></i><span>view</span>
            </button>
            <a class="hina-file-btn hina-file-download-btn" href="${escapeHtml(downloadUrl)}" title="Download" download="${escapeHtml(label)}">
                <i class="fa-solid fa-download"></i><span>download</span>
            </a>
        </div>
    </div>`;
}

function ensureHinaFileModal() {
    if (hinaFileModalEl) return hinaFileModalEl;
    const el = document.createElement('div');
    el.className = 'hina-file-modal hidden';
    el.innerHTML = `
        <div class="hina-file-modal-backdrop"></div>
        <div class="hina-file-modal-panel">
            <div class="hina-file-modal-head">
                <span class="hina-file-modal-name"></span>
                <div class="hina-file-modal-actions">
                    <button type="button" class="code-btn hina-file-modal-copy" title="Copy code">
                        <i class="fa-solid fa-copy"></i><span>copy</span>
                    </button>
                    <a class="code-btn hina-file-modal-download" title="Download" download>
                        <i class="fa-solid fa-download"></i><span>download</span>
                    </a>
                    <button type="button" class="code-btn hina-file-modal-close" title="Close">
                        <i class="fa-solid fa-xmark"></i>
                    </button>
                </div>
            </div>
            <div class="hina-file-modal-body"></div>
        </div>`;
    document.body.appendChild(el);

    const close = () => el.classList.add('hidden');
    el.querySelector('.hina-file-modal-backdrop').addEventListener('click', close);
    el.querySelector('.hina-file-modal-close').addEventListener('click', close);
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && !el.classList.contains('hidden')) close();
    });

    hinaFileModalEl = el;
    return el;
}

export async function openHinaFileModal(card) {
    const viewUrl = card.dataset.viewUrl;
    const downloadUrl = card.dataset.downloadUrl;
    const filename = card.dataset.filename;
    const ext = card.dataset.ext;

    const modal = ensureHinaFileModal();
    const body = modal.querySelector('.hina-file-modal-body');
    modal.querySelector('.hina-file-modal-name').textContent = filename;
    const dl = modal.querySelector('.hina-file-modal-download');
    dl.href = downloadUrl;
    dl.setAttribute('download', filename);
    body.innerHTML = '<div class="hina-file-modal-loading"><i class="fa-solid fa-spinner fa-spin"></i> Loading…</div>';
    modal.classList.remove('hidden');

    let raw;
    try {
        const resp = await fetch(viewUrl);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        raw = await resp.text();
    } catch (err) {
        body.innerHTML = `<div class="hina-file-modal-error"><i class="fa-solid fa-triangle-exclamation"></i> Couldn't load file: ${escapeHtml(err.message)}</div>`;
        return;
    }

    const lang = FILE_EXT_LANG[ext] || '';
    body.innerHTML = buildCodeCanvas(lang, raw);
    wireCodeCanvasButtons(body);

    const copyBtn = modal.querySelector('.hina-file-modal-copy');
    copyBtn.onclick = () => {
        navigator.clipboard.writeText(raw).then(() => {
            const original = copyBtn.innerHTML;
            copyBtn.innerHTML = '<i class="fa-solid fa-check"></i><span>copied</span>';
            setTimeout(() => { copyBtn.innerHTML = original; }, 1200);
        });
    };
}

export function wireHinaFileCards(root) {
    root.querySelectorAll('.hina-file-view-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            const card = document.getElementById(btn.dataset.target);
            if (card) openHinaFileModal(card);
        });
    });
}

export function linkifyEscaped(text) {
    if (typeof text !== 'string' || !text) return escapeHtml(text || '');
    let out = '';
    let last = 0;
    let m;
    URL_RE.lastIndex = 0;
    while ((m = URL_RE.exec(text)) !== null) {
        out += escapeHtml(text.slice(last, m.index));
        const rawMatch = m[0];
        const trimmedUrl = stripTrailingPunct(rawMatch);
        const trailing = rawMatch.slice(trimmedUrl.length);
        const fileCard = buildHinaFileCardIfApplicable(trimmedUrl);
        const videoEmbed = fileCard ? null : buildVideoEmbedIfApplicable(trimmedUrl);
        out += fileCard || videoEmbed || buildInlineLinkChip(trimmedUrl);
        out += escapeHtml(trailing);
        last = m.index + rawMatch.length;
    }
    out += escapeHtml(text.slice(last));
    return out;
}
