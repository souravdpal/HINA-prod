// ============================================================
// js/chat/attachments.js
// Drag-and-drop, clipboard paste, file picker, /upload, chips
// ============================================================

import { escapeHtml } from '../shared/utils.js';

function fileIconClass(name) {
    const ext = (name.split('.').pop() || '').toLowerCase();
    const map = {
        js: 'fa-solid fa-file-code', ts: 'fa-solid fa-file-code', jsx: 'fa-solid fa-file-code',
        tsx: 'fa-solid fa-file-code', py: 'fa-brands fa-python', html: 'fa-brands fa-html5',
        css: 'fa-brands fa-css3', json: 'fa-solid fa-file-code', md: 'fa-solid fa-file-lines',
        pdf: 'fa-solid fa-file-pdf', zip: 'fa-solid fa-file-zipper', csv: 'fa-solid fa-file-csv',
        xlsx: 'fa-solid fa-file-excel', doc: 'fa-solid fa-file-word', docx: 'fa-solid fa-file-word',
        txt: 'fa-solid fa-file-lines'
    };
    return map[ext] || 'fa-solid fa-file';
}

export function createAttachmentManager({ attachBtn, fileInput, chipRow, dropOverlay, composerForm, promptInput, onChange }) {
    const pendingAttachments = new Map();
    let attachSeq = 0;
    let dragDepth = 0;

    function renderChips() {
        const items = Array.from(pendingAttachments.values());
        if (!items.length) {
            chipRow.classList.add('hidden');
            chipRow.innerHTML = '';
            return;
        }
        chipRow.classList.remove('hidden');
        chipRow.innerHTML = items.map((it) => {
            const isImg = it.file.type.startsWith('image/');
            const thumb = isImg
                ? `<img class="attach-chip-thumb" src="${it.localUrl}" alt="">`
                : `<div class="attach-chip-icon"><i class="${fileIconClass(it.file.name)}"></i></div>`;
            return `<div class="attach-chip ${it.status === 'uploading' ? 'uploading' : ''}" data-id="${it.id}">
                ${thumb}
                <span class="attach-chip-name" title="${escapeHtml(it.file.name)}">${escapeHtml(it.file.name)}</span>
                <button type="button" class="attach-chip-remove" data-remove="${it.id}">&times;</button>
            </div>`;
        }).join('');
        chipRow.querySelectorAll('[data-remove]').forEach((btn) => {
            btn.addEventListener('click', () => {
                const it = pendingAttachments.get(btn.dataset.remove);
                if (it && it.localUrl) URL.revokeObjectURL(it.localUrl);
                pendingAttachments.delete(btn.dataset.remove);
                renderChips();
                if (onChange) onChange();
            });
        });
    }

    async function uploadFile(id) {
        const it = pendingAttachments.get(id);
        if (!it) return;
        const fd = new FormData();
        fd.append('files', it.file);
        try {
            const res = await fetch('/upload', { method: 'POST', body: fd });
            if (!res.ok) throw new Error(`upload failed (${res.status})`);
            const data = await res.json();
            const saved = data.files && data.files[0];
            if (!saved) throw new Error('no file returned');
            const cur = pendingAttachments.get(id);
            if (!cur) return;
            cur.status = 'done';
            cur.saved = saved;
            pendingAttachments.set(id, cur);
        } catch (err) {
            console.error('[UPLOAD ERR]', err);
            const cur = pendingAttachments.get(id);
            if (cur) { cur.status = 'error'; pendingAttachments.set(id, cur); }
        } finally {
            renderChips();
        }
    }

    function addFiles(fileList) {
        const files = Array.from(fileList || []);
        if (!files.length) return;
        files.forEach((file) => {
            const id = `att-${Date.now()}-${attachSeq++}`;
            const localUrl = file.type.startsWith('image/') ? URL.createObjectURL(file) : null;
            pendingAttachments.set(id, { id, file, localUrl, status: 'uploading', saved: null });
            uploadFile(id);
        });
        renderChips();
        if (onChange) onChange();
    }

    attachBtn.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', () => {
        addFiles(fileInput.files);
        fileInput.value = '';
    });

    promptInput.addEventListener('paste', (e) => {
        const items = (e.clipboardData && e.clipboardData.files) || [];
        if (items.length) addFiles(items);
    });

    composerForm.addEventListener('dragenter', (e) => {
        e.preventDefault();
        dragDepth++;
        dropOverlay.classList.remove('hidden');
    });
    composerForm.addEventListener('dragover', (e) => e.preventDefault());
    composerForm.addEventListener('dragleave', (e) => {
        e.preventDefault();
        dragDepth = Math.max(0, dragDepth - 1);
        if (dragDepth === 0) dropOverlay.classList.add('hidden');
    });
    composerForm.addEventListener('drop', (e) => {
        e.preventDefault();
        dragDepth = 0;
        dropOverlay.classList.add('hidden');
        if (e.dataTransfer && e.dataTransfer.files) addFiles(e.dataTransfer.files);
    });

    async function waitForReady() {
        const stillUploading = () => Array.from(pendingAttachments.values()).some(it => it.status === 'uploading');
        while (stillUploading()) {
            await new Promise(r => setTimeout(r, 150));
        }
        return Array.from(pendingAttachments.values())
            .filter(it => it.status === 'done' && it.saved)
            .map(it => it.saved);
    }

    function clear() {
        pendingAttachments.forEach((it) => { if (it.localUrl) URL.revokeObjectURL(it.localUrl); });
        pendingAttachments.clear();
        renderChips();
    }

    return {
        hasAny: () => pendingAttachments.size > 0,
        waitForReady,
        clear
    };
}
