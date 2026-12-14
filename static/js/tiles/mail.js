/* Mail tile — one instance per mailbox, with folder browsing and move. */

import { api, esc, ago, spinner, errorBox, placeholder } from '../util.js';

const AI_LABEL = { off: 'AI off', draft: 'AI drafts (log only)', approval: 'AI drafts → review' };
const AI_NEXT = { off: 'draft', draft: 'approval', approval: 'off' };

/* Which folder each tile instance is showing. Empty means the inbox, served
 * from the poll loop; anything else is read on demand. */
const viewing = new Map();
const folderCache = new Map();

function row(m) {
    // The whole row opens the message; the buttons stop propagation themselves.
    return `
    <div class="mail-item mail-clickable${m.unread ? ' mail-unread' : ''}"
         data-msg-id="${esc(m.id)}" data-open="${esc(m.id)}"
         title="Click to read">
      <div class="mail-row">
        <span class="mail-sender">${m.unread ? '<span class="unread-dot"></span>' : ''}${esc(m.sender || m.sender_email)}</span>
        <span class="mail-time">${esc(ago(m.received))}</span>
      </div>
      <div class="mail-subject">${esc(m.subject)}${m.has_attachments ? ' 📎' : ''}</div>
      <div class="mail-actions">
        ${m.unread ? `<button data-act="read" data-id="${esc(m.id)}" title="Mark read">✓</button>` : ''}
        <button data-act="reply"  data-id="${esc(m.id)}" title="Reply">↩</button>
        <button data-act="move"   data-id="${esc(m.id)}" title="Move to folder">📁</button>
        <button data-act="delete" data-id="${esc(m.id)}" title="Delete">🗑</button>
      </div>
    </div>`;
}

/** Everything the reader needs about one message, from the rendered snapshot. */
function findMessage(tile, id) {
    return (tile._messages || []).find((m) => m.id === id) || null;
}

async function folders(accountId) {
    if (folderCache.has(accountId)) return folderCache.get(accountId);
    const { folders: list } = await api(`/api/mail/${encodeURIComponent(accountId)}/folders`);
    folderCache.set(accountId, list || []);
    return list || [];
}

export default {
    type: 'mail',
    icon: '📧',

    header(tile) {
        const mode = tile.config.ai_mode || 'off';
        return `
      <button class="tile-btn" data-act="folders" title="Switch folder">📁</button>
      <button class="tile-btn" data-act="ai-toggle" title="${esc(AI_LABEL[mode])}">
        ${mode === 'off' ? '🤖' : (mode === 'approval' ? '🤖✅' : '🤖📝')}
      </button>
      <button class="tile-btn" data-act="compose" title="New email">✎</button>
      <button class="tile-btn" data-act="refresh" title="Refresh">↻</button>`;
    },

    async mount(tile, body) {
        body.innerHTML = spinner('Connecting…');
        await this.refresh(tile, body);
    },

    async refresh(tile, body) {
        const id = tile.config.account_id;
        const folder = viewing.get(tile.instance_id) || '';
        const qs = folder ? `?folder=${encodeURIComponent(folder)}` : '';

        try {
            const data = await api(`/api/mail/${encodeURIComponent(id)}/messages${qs}`);
            const crumb = folder
                ? `<div class="folder-crumb">📁 ${esc(folder)}
                     <button data-act="back-to-inbox">← Inbox</button></div>`
                : '';

            if (!data.ok && (!data.messages || !data.messages.length)) {
                body.innerHTML = crumb + errorBox(data.detail || 'Not connected');
                return;
            }
            if (!data.messages.length) {
                body.innerHTML = crumb + placeholder(
                    folder ? 'Nothing in this folder.' : 'Inbox zero.');
                return;
            }
            tile._messages = data.messages;
            body.innerHTML = crumb + data.messages.map(row).join('');

            const badge = document.querySelector(
                `[data-tile-id="${CSS.escape(tile.instance_id)}"] .tile-badge`);
            if (badge) badge.textContent = (!folder && data.unread) ? String(data.unread) : '';
        } catch (e) {
            body.innerHTML = errorBox(e.message);
        }
    },

    async action(tile, body, act, target) {
        const accountId = tile.config.account_id;
        const base = `/api/mail/${encodeURIComponent(accountId)}`;
        const msgId = target?.dataset?.id;
        const folder = viewing.get(tile.instance_id) || '';
        const fq = folder ? `?folder=${encodeURIComponent(folder)}` : '';

        if (act === 'refresh') {
            body.innerHTML = spinner('Refreshing…');
            if (!folder) await api(`${base}/refresh`, { method: 'POST' });
            return this.refresh(tile, body);
        }

        if (act === 'folders') {
            body.innerHTML = spinner('Reading folders…');
            let list;
            try {
                list = await folders(accountId);
            } catch (e) {
                body.innerHTML = errorBox(e.message);
                return;
            }
            if (!list.length) {
                body.innerHTML = placeholder('No folders reported by this server.');
                return;
            }
            body.innerHTML = `
        <div class="folder-crumb">Pick a folder
          <button data-act="back-to-inbox">← Inbox</button></div>`
                + list.map((f) => `
          <div class="mail-item folder-row" data-folder="${esc(f.raw)}"
               style="padding-left:${12 + f.depth * 14}px">
            <div class="mail-row">
              <span class="mail-sender">📁 ${esc(f.leaf)}</span>
              <span class="mail-time">→</span>
            </div>
          </div>`).join('');
            return;
        }

        if (act === 'back-to-inbox') {
            viewing.delete(tile.instance_id);
            // Replace the folder list straight away — leaving it on screen
            // during the refetch is what made this look like a dead button.
            body.innerHTML = spinner('Loading inbox…');
            return this.refresh(tile, body);
        }

        if (act === 'ai-toggle') {
            const next = AI_NEXT[tile.config.ai_mode || 'off'];
            const res = await api(`${base}/ai-mode`, {
                method: 'POST', body: JSON.stringify({ mode: next }),
            });
            tile.config.ai_mode = res.ai_mode;
            document.dispatchEvent(new CustomEvent('hub:toast',
                { detail: { text: `${tile.label}: ${AI_LABEL[res.ai_mode]}` } }));
            return document.dispatchEvent(new CustomEvent('hub:rerender-header',
                { detail: { id: tile.instance_id } }));
        }

        if (act === 'read' && msgId) {
            await api(`${base}/messages/${encodeURIComponent(msgId)}/read${fq}`,
                      { method: 'POST' });
            return this.refresh(tile, body);
        }

        if (act === 'delete' && msgId) {
            await api(`${base}/messages/${encodeURIComponent(msgId)}${fq}`,
                      { method: 'DELETE' });
            return this.refresh(tile, body);
        }

        if (act === 'move' && msgId) {
            let list;
            try {
                list = await folders(accountId);
            } catch (e) {
                return document.dispatchEvent(new CustomEvent('hub:toast',
                    { detail: { text: e.message } }));
            }
            return document.dispatchEvent(new CustomEvent('hub:move', {
                detail: {
                    accountId, messageId: msgId, folders: list, from: folder,
                    label: tile.label, tileId: tile.instance_id,
                },
            }));
        }

        if (act === 'reply' && msgId) {
            const data = await api(
                `${base}/messages/${encodeURIComponent(msgId)}/body${fq}`);
            const msg = findMessage(tile, msgId);
            return document.dispatchEvent(new CustomEvent('hub:compose', {
                detail: {
                    accountId, messageId: msgId, quoted: data.body || '',
                    label: tile.label, message: msg, folder,
                },
            }));
        }

        // Open the message for reading.
        const openId = target?.closest?.('[data-open]')?.dataset?.open;
        if (openId) {
            const msg = findMessage(tile, openId);
            const data = await api(
                `${base}/messages/${encodeURIComponent(openId)}/content${fq}`);
            return document.dispatchEvent(new CustomEvent('hub:read-mail', {
                detail: {
                    accountId, messageId: openId,
                    text: data.text || '', html: data.html || '',
                    blocked_images: data.blocked_images || 0,
                    // Replies quote the plain text, never the markup.
                    body: data.text || '',
                    message: msg, label: tile.label, folder,
                    tileId: tile.instance_id,
                },
            }));
        }

        if (act === 'compose') {
            return document.dispatchEvent(new CustomEvent('hub:compose',
                { detail: { accountId, label: tile.label } }));
        }

        // Bare click on a folder row opens that folder.
        const folderRow = target?.closest?.('[data-folder]');
        if (folderRow) {
            viewing.set(tile.instance_id, folderRow.dataset.folder);
            body.innerHTML = spinner('Opening…');
            return this.refresh(tile, body);
        }
    },
};
