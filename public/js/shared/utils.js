// ============================================================
// js/shared/utils.js
// Pure string, URL, and type utilities shared across pages
// ============================================================

export const URL_RE = /\bhttps?:\/\/[^\s<>"'`)\]]+/gi;

export function escapeHtml(str) {
    return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

export function stripTrailingPunct(url) {
    return url.replace(/[).,;:!?\]}'"]+$/, '');
}

export function sanitizeUrl(raw) {
    if (typeof raw !== 'string') return null;
    const trimmed = stripTrailingPunct(raw.trim());
    try {
        const u = new URL(trimmed);
        if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
        return u.href;
    } catch (e) { return null; }
}

export function looksLikeBareUrl(str) {
    if (typeof str !== 'string') return false;
    return /^https?:\/\/\S+$/i.test(str.trim());
}

export function hostnameOf(url) {
    try { return new URL(url).hostname.replace(/^www\./, ''); }
    catch (e) { return url; }
}

export function faviconUrl(url) {
    try { return `https://www.google.com/s2/favicons?sz=64&domain=${new URL(url).hostname}`; }
    catch (e) { return ''; }
}

export function fileExtOf(filename) {
    const m = /\.([a-z0-9]+)$/i.exec(filename || '');
    return m ? m[1].toLowerCase() : '';
}

export function fileNameOf(pathOrUrl) {
    try {
        const clean = pathOrUrl.split(/[?#]/)[0];
        const parts = clean.split(/[\\/]/);
        return parts[parts.length - 1] || pathOrUrl;
    } catch (e) { return pathOrUrl; }
}

export function isPlainObject(v) {
    return v !== null && typeof v === 'object' && !Array.isArray(v);
}

export function preferHttps(url) {
    if (typeof url !== 'string') return url;
    if (window.location.protocol === 'https:' && url.startsWith('http://')) {
        return 'https://' + url.slice('http://'.length);
    }
    return url;
}
