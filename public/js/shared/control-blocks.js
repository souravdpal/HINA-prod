// ============================================================
// js/shared/control-blocks.js
// Extracts ~~{...}~~ / ~~[...]~~ inline control blocks & converts
// Python dict/list literals to JSON when needed.
// ============================================================

export function pyLiteralToJson(src) {
    let out = '';
    let i = 0;
    const n = src.length;
    while (i < n) {
        const ch = src[i];
        if (ch === "'" || ch === '"') {
            const quote = ch;
            let j = i + 1;
            let body = '';
            while (j < n && src[j] !== quote) {
                if (src[j] === '\\' && j + 1 < n) { body += src[j] + src[j + 1]; j += 2; continue; }
                body += src[j]; j++;
            }
            if (j >= n) throw new Error('unterminated string');
            let jsonBody = '';
            for (let k = 0; k < body.length; k++) {
                const c = body[k];
                if (c === '\\' && k + 1 < body.length) {
                    const c2 = body[k + 1];
                    if (c2 === "'") { jsonBody += "'"; k++; continue; }
                    if (c2 === '"') { jsonBody += '\\"'; k++; continue; }
                    jsonBody += c + c2; k++; continue;
                }
                if (c === '"') { jsonBody += '\\"'; continue; }
                jsonBody += c;
            }
            out += '"' + jsonBody + '"';
            i = j + 1;
            continue;
        }
        if (/[A-Za-z_]/.test(ch)) {
            let j = i;
            while (j < n && /[A-Za-z_]/.test(src[j])) j++;
            const word = src.slice(i, j);
            if (word === 'True') out += 'true';
            else if (word === 'False') out += 'false';
            else if (word === 'None') out += 'null';
            else throw new Error('unexpected bareword: ' + word);
            i = j;
            continue;
        }
        out += ch;
        i++;
    }
    return out;
}

export function extractInlineControlBlocks(rawText) {
    if (typeof rawText !== 'string' || rawText.indexOf('~~') === -1) {
        return { clean: rawText, blocks: [] };
    }
    const blocks = [];
    const clean = rawText.replace(/~~([\s\S]*?)~~/g, (match, inner) => {
        const trimmed = inner.trim();
        const looksLikeJson =
            (trimmed.startsWith('{') && trimmed.endsWith('}')) ||
            (trimmed.startsWith('[') && trimmed.endsWith(']'));
        if (!looksLikeJson) return match;

        let parsed;
        try {
            parsed = JSON.parse(trimmed);
        } catch (e) {
            try { parsed = JSON.parse(pyLiteralToJson(trimmed)); }
            catch (e2) { return match; }
        }

        (Array.isArray(parsed) ? parsed : [parsed]).forEach(item => {
            if (item && typeof item === 'object') blocks.push(item);
        });
        return '';
    });
    return { clean: clean.trim(), blocks };
}
