// ============================================================
// js/chat/composer.js
// Composer textarea, @mcp dropdown, voice toggle, mic launch,
// and form submission.
// ============================================================

export function initComposer({ ui, attachments, onSubmit }) {
    const mcpDropdown = document.getElementById('mcp-dropdown');
    const mcpPill = document.getElementById('mcp-pill');
    const mcpPillIcon = document.getElementById('mcp-pill-icon');
    const mcpPillLabel = document.getElementById('mcp-pill-label');
    const mcpPillRemove = document.getElementById('mcp-pill-remove');
    const micBtn = document.getElementById('mic-btn');
    const voiceToggleBtn = document.getElementById('voice-toggle-btn');
    const form = document.getElementById('input-form');

    let mcpServers = [];
    let selectedMcpServer = null;

    const MCP_FALLBACK = [
        { name: 'github', label: 'GitHub', icon: 'fa-brands fa-github', description: '(fallback — /mcp/list unreachable)' },
        { name: 'web_search', label: 'Web Search', icon: 'fa-solid fa-magnifying-glass', description: '(fallback — /mcp/list unreachable)' }
    ];

    fetch('/mcp/list')
        .then(r => { if (!r.ok) throw new Error(`/mcp/list returned ${r.status}`); return r.json(); })
        .then((list) => { mcpServers = Array.isArray(list) && list.length ? list : MCP_FALLBACK; })
        .catch((err) => { console.error('[MCP] failed to load /mcp/list, using fallback:', err); mcpServers = MCP_FALLBACK; });

    function autoResize() {
        if (!ui.input.value) {
            ui.input.style.height = '';
            ui.input.style.overflowY = 'hidden';
            return;
        }
        ui.input.style.height = 'auto';
        const cap = parseFloat(getComputedStyle(ui.input).maxHeight) || 180;
        const next = Math.min(ui.input.scrollHeight, cap);
        ui.input.style.height = next + 'px';
        ui.input.style.overflowY = next >= cap ? 'auto' : 'hidden';
    }

    function refreshSendState() {
        const hasText = ui.input.value.trim().length > 0;
        ui.sendBtn.disabled = !hasText && !attachments.hasAny();
    }

    const narrowPlaceholderMq = window.matchMedia('(max-width: 640px)');
    function syncComposerPlaceholder() {
        ui.input.placeholder = narrowPlaceholderMq.matches
            ? 'Type @ or let hina do by herself…'
            : 'Message HINA… (type @ to bring in a tool, drop or paste a file)';
    }
    syncComposerPlaceholder();
    if (narrowPlaceholderMq.addEventListener) {
        narrowPlaceholderMq.addEventListener('change', syncComposerPlaceholder);
    }

    autoResize();
    window.addEventListener('resize', autoResize);

    ui.input.addEventListener('input', () => {
        autoResize();
        refreshSendState();
        const val = ui.input.value;
        const at = val.lastIndexOf('@');
        if (at !== -1 && !val.slice(at).includes(' ')) showMcpDropdown(val.slice(at + 1));
        else mcpDropdown.classList.add('hidden');
    });

    ui.input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey && mcpDropdown.classList.contains('hidden')) {
            e.preventDefault();
            form.requestSubmit();
        }
    });

    function showMcpDropdown(filterText) {
        if (!mcpServers.length) { mcpDropdown.classList.add('hidden'); return; }
        const matches = mcpServers.filter(s =>
            s.name.toLowerCase().includes(filterText.toLowerCase()) ||
            s.label.toLowerCase().includes(filterText.toLowerCase())
        );
        if (!matches.length) { mcpDropdown.classList.add('hidden'); return; }

        mcpDropdown.innerHTML = matches.map(s => `
            <div class="mcp-option" data-name="${s.name}" data-label="${s.label}" data-icon="${s.icon}">
                <i class="${s.icon}"></i>
                <div>
                    <div class="mcp-option-label">${s.label}</div>
                    <div class="mcp-option-desc">${s.description || ''}</div>
                </div>
            </div>
        `).join('');
        mcpDropdown.classList.remove('hidden');
        mcpDropdown.querySelectorAll('.mcp-option').forEach((opt) => {
            opt.addEventListener('click', () => selectMcpServer(opt.dataset.name, opt.dataset.label, opt.dataset.icon));
        });
    }

    function selectMcpServer(name, label, icon) {
        selectedMcpServer = name;
        mcpPillIcon.className = icon;
        mcpPillLabel.textContent = label;
        mcpPill.classList.remove('hidden');
        mcpDropdown.classList.add('hidden');
        const val = ui.input.value;
        const at = val.lastIndexOf('@');
        if (at !== -1) ui.input.value = val.slice(0, at);
        ui.input.focus();
        refreshSendState();
    }

    mcpPillRemove.addEventListener('click', () => {
        selectedMcpServer = null;
        mcpPill.classList.add('hidden');
    });

    document.addEventListener('click', (e) => {
        if (!mcpDropdown.contains(e.target) && e.target !== ui.input) mcpDropdown.classList.add('hidden');
    });

    // Mic button -> /live
    micBtn.title = 'Voice mode';
    micBtn.addEventListener('click', () => {
        window.location.href = '/live';
    });

    // Voice reply toggle
    const VOICE_CACHE_KEY = 'hina_voice_enabled';
    function setVoiceToggleUI(enabled) {
        voiceToggleBtn.setAttribute('aria-checked', enabled ? 'true' : 'false');
        voiceToggleBtn.title = enabled ? 'Voice replies: on' : 'Voice replies: off';
    }

    const cachedVoice = localStorage.getItem(VOICE_CACHE_KEY);
    if (cachedVoice !== null) setVoiceToggleUI(cachedVoice === '1');

    fetch('/voice/status')
        .then(r => r.json())
        .then(({ voice_enabled }) => {
            localStorage.setItem(VOICE_CACHE_KEY, voice_enabled ? '1' : '0');
            setVoiceToggleUI(voice_enabled);
        })
        .catch(err => console.error('[VOICE] failed to load /voice/status:', err));

    voiceToggleBtn.addEventListener('click', () => {
        const next = voiceToggleBtn.getAttribute('aria-checked') !== 'true';
        setVoiceToggleUI(next);
        localStorage.setItem(VOICE_CACHE_KEY, next ? '1' : '0');
        voiceToggleBtn.classList.add('syncing');

        fetch('/voice/toggle', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ enabled: next })
        })
            .then(r => { if (!r.ok) throw new Error(`toggle failed: ${r.status}`); return r.json(); })
            .then(({ voice_enabled }) => {
                localStorage.setItem(VOICE_CACHE_KEY, voice_enabled ? '1' : '0');
                setVoiceToggleUI(voice_enabled);
            })
            .catch(err => {
                console.error('[VOICE] toggle sync failed, reverting:', err);
                const prev = !next;
                setVoiceToggleUI(prev);
                localStorage.setItem(VOICE_CACHE_KEY, prev ? '1' : '0');
            })
            .finally(() => voiceToggleBtn.classList.remove('syncing'));
    });

    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const prompt = ui.input.value.trim();
        const hasAttachments = attachments.hasAny();
        if (!prompt && !hasAttachments) return;

        let savedAttachments = [];
        if (hasAttachments) {
            ui.sendBtn.disabled = true;
            savedAttachments = await attachments.waitForReady();
        }

        const dispatchServer = selectedMcpServer;
        selectedMcpServer = null;
        mcpPill.classList.add('hidden');

        ui.input.value = '';
        autoResize();
        attachments.clear();
        refreshSendState();

        onSubmit({ prompt, mcpServer: dispatchServer, attachments: savedAttachments });
    });

    return { refreshSendState };
}
