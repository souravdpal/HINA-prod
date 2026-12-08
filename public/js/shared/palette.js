// ============================================================
// js/shared/palette.js
// Canonical send_state color palette & payload sanitizer
// ============================================================

export const COLOR_PALETTE = {
    idle:     '110,113,122',
    think:    '124,138,255',
    reason:   '168,140,255',
    tool:     '59,157,246',
    search:   '45,190,190',
    success:  '52,199,140',
    warn:     '235,158,52',
    error:    '235,90,100',
    voice:    '45,209,230',
    creative: '214,110,235'
};

export const PALETTE_FALLBACK_ORDER = Object.values(COLOR_PALETTE);

export function sanitizePayload(raw) {
    const data = (raw && typeof raw === 'object') ? raw : {};

    const agent_name = typeof data.agent_name === 'string' && data.agent_name.trim() ? data.agent_name.trim() : 'SYSTEM';
    const state = typeof data.state === 'string' && data.state.trim() ? data.state.trim() : 'PROCESSING';
    const msg = typeof data.msg === 'string' ? data.msg : '';
    const text = typeof data.text === 'string' ? data.text : null;
    const icon = typeof data.icon === 'string' && data.icon.trim() ? data.icon.trim() : 'fa-solid fa-circle-notch';

    const ui_type = typeof data.ui_type === 'string' && data.ui_type.trim() ? data.ui_type.trim().toLowerCase() : null;
    const ui_data = (data.ui_data && typeof data.ui_data === 'object') ? data.ui_data : null;

    let color = null;
    if (typeof data.color === 'string' && /^\d+,\s*\d+,\s*\d+$/.test(data.color)) {
        color = data.color;
    } else if (typeof data.color_name === 'string' && COLOR_PALETTE[data.color_name]) {
        color = COLOR_PALETTE[data.color_name];
    }
    if (!color) {
        let hash = 0;
        for (let i = 0; i < agent_name.length; i++) hash = agent_name.charCodeAt(i) + ((hash << 5) - hash);
        color = PALETTE_FALLBACK_ORDER[Math.abs(hash) % PALETTE_FALLBACK_ORDER.length];
    }

    const is_voice = data.is_voice === true;
    const done = data.done === true || state === 'SYS_DONE';

    return { agent_name, state, msg, text, icon, color, is_voice, done, ui_type, ui_data };
}
