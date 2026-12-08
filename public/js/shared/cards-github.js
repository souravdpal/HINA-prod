// ============================================================
// js/shared/cards-github.js
// GitHub MCP structured cards (repo, issues, PRs, actions, etc.)
// ============================================================

import { escapeHtml, sanitizeUrl } from './utils.js';
import { renderMarkup } from './markdown.js';

function ghBadge(iconClass, label) {
    return `<span class="gh-card-badge"><i class="fa-brands ${iconClass}"></i> ${escapeHtml(label)}</span>`;
}

function ghShell(badgeHtml, bodyHtml) {
    return `<div class="gh-card">
        <div class="gh-card-head">${badgeHtml}</div>
        <div class="gh-card-body">${bodyHtml}</div>
    </div>`;
}

function ghLink(url, label) {
    const safe = sanitizeUrl(url);
    if (!safe) return escapeHtml(label || '');
    return `<a href="${escapeHtml(safe)}" target="_blank" rel="noopener" class="gh-link">${escapeHtml(label || safe)}</a>`;
}

function ghRelTime(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (isNaN(d.getTime())) return '';
    const diffMs = Date.now() - d.getTime();
    const mins = Math.round(diffMs / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.round(mins / 60);
    if (hrs < 24) return `${hrs}h ago`;
    const days = Math.round(hrs / 24);
    if (days < 30) return `${days}d ago`;
    return d.toLocaleDateString();
}

function ghStateChip(state) {
    const s = String(state || '').toLowerCase();
    const cls = s === 'open' ? 'gh-chip-open'
        : s === 'closed' ? 'gh-chip-closed'
        : s === 'merged' ? 'gh-chip-merged'
        : 'gh-chip-neutral';
    return `<span class="gh-chip ${cls}">${escapeHtml(state || '')}</span>`;
}

function ghLabels(labels) {
    if (!Array.isArray(labels) || !labels.length) return '';
    return `<div class="gh-labels">${labels.map(l => `<span class="gh-label">${escapeHtml(String(l))}</span>`).join('')}</div>`;
}

function ghEmpty(msg) {
    return `<div class="gh-empty">${escapeHtml(msg)}</div>`;
}

export function buildGithubCard(data, buildGenericValue) {
    if (!data || typeof data !== 'object') return ghShell(ghBadge('fa-github', 'GitHub'), ghEmpty('No data.'));
    const kind = data.kind || 'generic';

    switch (kind) {
        case 'error':
            return ghShell(
                `<span class="gh-card-badge gh-card-badge-error"><i class="fa-solid fa-triangle-exclamation"></i> GitHub Error</span>`,
                `<div class="gh-error-msg">${escapeHtml(data.message || 'Something went wrong.')}</div>
                 ${data.detail ? `<div class="gh-error-detail">${escapeHtml(data.detail)}</div>` : ''}`
            );

        case 'repo': {
            const langs = data.languages && typeof data.languages === 'object' ? Object.keys(data.languages) : [];
            const stats = `
                <div class="gh-stat-row">
                    <span class="gh-stat"><i class="fa-solid fa-star"></i> ${escapeHtml(String(data.stars ?? 0))}</span>
                    <span class="gh-stat"><i class="fa-solid fa-code-fork"></i> ${escapeHtml(String(data.forks ?? 0))}</span>
                    <span class="gh-stat"><i class="fa-solid fa-eye"></i> ${escapeHtml(String(data.watchers ?? 0))}</span>
                    <span class="gh-stat"><i class="fa-solid fa-circle-dot"></i> ${escapeHtml(String(data.open_issues ?? 0))} issues</span>
                    ${data.license ? `<span class="gh-stat"><i class="fa-solid fa-scale-balanced"></i> ${escapeHtml(data.license)}</span>` : ''}
                </div>`;
            return ghShell(
                ghBadge('fa-github', data.name || 'Repository'),
                `<div class="gh-repo-title">${ghLink(data.url, data.name)}</div>
                 ${data.description ? `<div class="gh-repo-desc">${escapeHtml(data.description)}</div>` : ''}
                 ${stats}
                 ${langs.length ? `<div class="gh-chip-row">${langs.map(l => `<span class="gh-chip gh-chip-neutral">${escapeHtml(l)}</span>`).join('')}</div>` : ''}
                 ${Array.isArray(data.topics) && data.topics.length ? ghLabels(data.topics) : ''}
                 ${data.readme_snippet ? `<div class="gh-readme">${renderMarkup(data.readme_snippet)}</div>` : ''}`
            );
        }

        case 'repo_search': {
            const results = Array.isArray(data.results) ? data.results : [];
            if (!results.length) return ghShell(ghBadge('fa-github', 'Repo Search'), ghEmpty('No repositories found.'));
            const rows = results.map(r => `
                <div class="gh-row">
                    <div class="gh-row-main">${ghLink(r.url, r.name)}</div>
                    ${r.description ? `<div class="gh-row-sub">${escapeHtml(r.description)}</div>` : ''}
                    <div class="gh-row-meta">
                        <span class="gh-stat"><i class="fa-solid fa-star"></i> ${escapeHtml(String(r.stars ?? 0))}</span>
                        ${r.language ? `<span class="gh-chip gh-chip-neutral">${escapeHtml(r.language)}</span>` : ''}
                    </div>
                </div>`).join('');
            return ghShell(ghBadge('fa-github', `Repos matching "${data.query || ''}"`), rows);
        }

        case 'issue_list': {
            const issues = Array.isArray(data.issues) ? data.issues : [];
            if (!issues.length) return ghShell(ghBadge('fa-github', data.repo || 'Issues'), ghEmpty('No open issues.'));
            const rows = issues.map(i => `
                <div class="gh-row">
                    <div class="gh-row-main">${ghLink(i.url, `#${i.number} ${i.title}`)}</div>
                    ${ghLabels(i.labels)}
                    <div class="gh-row-meta">
                        <span class="gh-row-author">@${escapeHtml(i.user || '')}</span>
                        <span><i class="fa-regular fa-comment"></i> ${escapeHtml(String(i.comments ?? 0))}</span>
                        <span>${ghRelTime(i.created_at)}</span>
                    </div>
                </div>`).join('');
            return ghShell(ghBadge('fa-code-branch', `${data.repo || ''} · Issues`), rows);
        }

        case 'issue_detail': {
            const comments = Array.isArray(data.comments) ? data.comments : [];
            const commentsHtml = comments.length
                ? `<div class="gh-comments">${comments.map(c => `
                    <div class="gh-comment">
                        <div class="gh-comment-head">@${escapeHtml(c.user || '')} <span>${ghRelTime(c.created_at)}</span></div>
                        <div class="gh-comment-body">${renderMarkup(c.body || '')}</div>
                    </div>`).join('')}</div>`
                : '';
            return ghShell(
                ghBadge('fa-github', `${data.repo || ''} #${data.number ?? ''}`),
                `<div class="gh-repo-title">${ghLink(data.url, data.title)} ${ghStateChip(data.state)}</div>
                 <div class="gh-row-meta"><span class="gh-row-author">@${escapeHtml(data.user || '')}</span></div>
                 ${ghLabels(data.labels)}
                 ${data.body ? `<div class="gh-readme">${renderMarkup(data.body)}</div>` : ''}
                 ${commentsHtml}`
            );
        }

        case 'issue_result':
        case 'pr_result':
            return ghShell(
                ghBadge('fa-circle-check', 'GitHub'),
                `<div class="gh-result-line">
                    <i class="fa-solid fa-circle-check gh-result-icon"></i>
                    <span>${escapeHtml(data.action || 'done')}${data.number ? ` — #${escapeHtml(String(data.number))}` : ''}${data.repo ? ` (${escapeHtml(data.repo)})` : ''}</span>
                 </div>
                 ${data.url ? `<div class="gh-row-meta">${ghLink(data.url, data.title || data.url)}</div>` : ''}
                 ${data.message ? `<div class="gh-row-sub">${escapeHtml(data.message)}</div>` : ''}`
            );

        case 'pr_list': {
            const prs = Array.isArray(data.pull_requests) ? data.pull_requests : [];
            if (!prs.length) return ghShell(ghBadge('fa-code-pull-request', data.repo || 'Pull Requests'), ghEmpty('No open pull requests.'));
            const rows = prs.map(p => `
                <div class="gh-row">
                    <div class="gh-row-main">${ghLink(p.url, `#${p.number} ${p.title}`)} ${p.draft ? '<span class="gh-chip gh-chip-neutral">draft</span>' : ''}</div>
                    <div class="gh-row-meta">
                        <span class="gh-row-author">@${escapeHtml(p.user || '')}</span>
                        <span><i class="fa-solid fa-code-branch"></i> ${escapeHtml(p.head || '')} → ${escapeHtml(p.base || '')}</span>
                        <span>${ghRelTime(p.created_at)}</span>
                    </div>
                </div>`).join('');
            return ghShell(ghBadge('fa-code-pull-request', `${data.repo || ''} · Pull Requests`), rows);
        }

        case 'pr_detail': {
            const files = Array.isArray(data.changed_files) ? data.changed_files : [];
            const filesHtml = files.length
                ? `<div class="gh-files">${files.map(f => `
                    <div class="gh-file">
                        <div class="gh-file-head">
                            <span class="gh-file-name">${escapeHtml(f.filename || '')}</span>
                            <span class="gh-file-stats"><span class="gh-add">+${escapeHtml(String(f.additions ?? 0))}</span> <span class="gh-del">-${escapeHtml(String(f.deletions ?? 0))}</span></span>
                        </div>
                        ${f.patch ? `<pre class="gh-patch">${escapeHtml(f.patch)}</pre>` : ''}
                    </div>`).join('')}</div>`
                : '';
            return ghShell(
                ghBadge('fa-code-pull-request', `${data.repo || ''} #${data.number ?? ''}`),
                `<div class="gh-repo-title">${ghLink(data.url, data.title)}</div>
                 <div class="gh-row-meta">
                    <span class="gh-row-author">@${escapeHtml(data.user || '')}</span>
                    <span><i class="fa-solid fa-code-branch"></i> ${escapeHtml(data.head || '')} → ${escapeHtml(data.base || '')}</span>
                    <span class="gh-add">+${escapeHtml(String(data.additions ?? 0))}</span>
                    <span class="gh-del">-${escapeHtml(String(data.deletions ?? 0))}</span>
                 </div>
                 ${data.body ? `<div class="gh-readme">${renderMarkup(data.body)}</div>` : ''}
                 ${filesHtml}`
            );
        }

        case 'actions_runs': {
            const runs = Array.isArray(data.runs) ? data.runs : [];
            if (!runs.length) return ghShell(ghBadge('fa-circle-play', `${data.repo || ''} · Actions`), ghEmpty(`No workflow runs (status: ${data.status || 'any'}).`));
            const rows = runs.map(r => {
                const ok = r.conclusion === 'success';
                const bad = r.conclusion === 'failure';
                const cls = ok ? 'gh-chip-open' : bad ? 'gh-chip-closed' : 'gh-chip-neutral';
                return `<div class="gh-row">
                    <div class="gh-row-main">${ghLink(r.url, `${r.name || 'workflow'} #${r.run_number ?? ''}`)} <span class="gh-chip ${cls}">${escapeHtml(r.conclusion || r.status || '')}</span></div>
                    <div class="gh-row-meta">
                        <span><i class="fa-solid fa-code-branch"></i> ${escapeHtml(r.branch || '')}</span>
                        <span>${escapeHtml(r.event || '')}</span>
                        <span>${ghRelTime(r.created_at)}</span>
                    </div>
                </div>`;
            }).join('');
            return ghShell(ghBadge('fa-circle-play', `${data.repo || ''} · Actions (${data.status || ''})`), rows);
        }

        case 'commits': {
            const commits = Array.isArray(data.commits) ? data.commits : [];
            if (!commits.length) return ghShell(ghBadge('fa-code-commit', data.repo || 'Commits'), ghEmpty('No commits found.'));
            const rows = commits.map(c => `
                <div class="gh-row">
                    <div class="gh-row-main"><span class="gh-sha">${escapeHtml(c.sha || '')}</span> ${ghLink(c.url, c.message || '(no message)')}</div>
                    <div class="gh-row-meta"><span class="gh-row-author">@${escapeHtml(c.author || '')}</span><span>${ghRelTime(c.date)}</span></div>
                </div>`).join('');
            return ghShell(ghBadge('fa-code-commit', `${data.repo || ''} · ${data.branch || 'commits'}`), rows);
        }

        case 'branches': {
            const branches = Array.isArray(data.branches) ? data.branches : [];
            if (!branches.length) return ghShell(ghBadge('fa-code-branch', data.repo || 'Branches'), ghEmpty('No branches found.'));
            const rows = branches.map(b => `
                <div class="gh-row gh-row-compact">
                    <span class="gh-row-main">${escapeHtml(b.name || '')} ${b.is_default ? '<span class="gh-chip gh-chip-open">default</span>' : ''} ${b.protected ? '<span class="gh-chip gh-chip-neutral">protected</span>' : ''}</span>
                    <span class="gh-sha">${escapeHtml(b.sha || '')}</span>
                </div>`).join('');
            return ghShell(ghBadge('fa-code-branch', `${data.repo || ''} · Branches`), rows);
        }

        case 'releases': {
            const releases = Array.isArray(data.releases) ? data.releases : [];
            if (!releases.length) return ghShell(ghBadge('fa-tag', data.repo || 'Releases'), ghEmpty('No releases found.'));
            const rows = releases.map(r => `
                <div class="gh-row">
                    <div class="gh-row-main">${ghLink(r.url, r.name || r.tag)} ${r.prerelease ? '<span class="gh-chip gh-chip-neutral">pre-release</span>' : ''}</div>
                    <div class="gh-row-meta"><span class="gh-sha">${escapeHtml(r.tag || '')}</span><span>${ghRelTime(r.published_at)}</span></div>
                    ${r.notes ? `<div class="gh-row-sub">${escapeHtml(r.notes)}</div>` : ''}
                </div>`).join('');
            return ghShell(ghBadge('fa-tag', `${data.repo || ''} · Releases`), rows);
        }

        case 'file': {
            if (data.is_dir) {
                const entries = Array.isArray(data.entries) ? data.entries : [];
                const rows = entries.map(e => `<div class="gh-row gh-row-compact">
                    <span class="gh-row-main"><i class="fa-solid ${e.type === 'dir' ? 'fa-folder' : 'fa-file'}"></i> ${escapeHtml(e.name || '')}</span>
                </div>`).join('');
                return ghShell(ghBadge('fa-folder-open', data.path || data.repo || 'Directory'), rows || ghEmpty('Empty directory.'));
            }
            const body = data.is_binary
                ? ghEmpty(`Binary file (${escapeHtml(String(data.size ?? '?'))} bytes) — ${ghLink(data.url, 'view on GitHub')}`)
                : `<pre class="gh-patch gh-file-content">${escapeHtml(data.content || '')}</pre>`;
            return ghShell(
                ghBadge('fa-file-code', data.path || 'File'),
                `<div class="gh-row-meta"><span>${escapeHtml(data.repo || '')}</span><span>${escapeHtml(data.ref || '')}</span>${data.url ? `<span>${ghLink(data.url, 'open')}</span>` : ''}</div>${body}`
            );
        }

        case 'code_search': {
            const results = Array.isArray(data.results) ? data.results : [];
            if (!results.length) return ghShell(ghBadge('fa-magnifying-glass', 'Code Search'), ghEmpty('No matches found.'));
            const rows = results.map(r => `<div class="gh-row gh-row-compact">
                <span class="gh-row-main"><i class="fa-solid fa-file-code"></i> ${ghLink(r.url, r.path)}</span>
                <span class="gh-sha">${escapeHtml(r.sha || '')}</span>
            </div>`).join('');
            return ghShell(ghBadge('fa-magnifying-glass', `"${data.query || ''}" in ${data.repo || ''}`), rows);
        }

        case 'notifications': {
            const notifs = Array.isArray(data.notifications) ? data.notifications : [];
            if (!notifs.length) return ghShell(ghBadge('fa-bell', 'Notifications'), ghEmpty('No notifications.'));
            const rows = notifs.map(n => `<div class="gh-row">
                <div class="gh-row-main">${n.unread ? '<i class="fa-solid fa-circle gh-unread-dot"></i> ' : ''}${escapeHtml(n.title || '')}</div>
                <div class="gh-row-meta"><span>${escapeHtml(n.repo || '')}</span><span class="gh-chip gh-chip-neutral">${escapeHtml(n.reason || '')}</span><span>${ghRelTime(n.updated_at)}</span></div>
            </div>`).join('');
            return ghShell(ghBadge('fa-bell', 'Notifications'), rows);
        }

        default:
            return ghShell(ghBadge('fa-github', 'GitHub'), buildGenericValue ? buildGenericValue(data, 0) : '');
    }
}
