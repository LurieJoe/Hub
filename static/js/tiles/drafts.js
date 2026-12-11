/* AI drafts review queue.
 *
 * Every AI-written reply lands here first. Editing before sending is the normal
 * path, not the exception — AI gets tone right more often than it gets facts
 * right. Nothing in the app sends without a click in this tile. */

import { api, esc, ago, spinner, errorBox, placeholder } from '../util.js';

export default {
    type: 'drafts',
    icon: '🤖',

    header() {
        return `<button class="tile-btn" data-act="refresh" title="Refresh">↻</button>`;
    },

    async mount(tile, body) {
        body.innerHTML = spinner();
        await this.refresh(tile, body);
    },

    async refresh(tile, body) {
        try {
            const { drafts } = await api('/api/drafts?pending_only=true');
            if (!drafts.length) {
                body.innerHTML = placeholder('No drafts waiting.');
                return;
            }
            body.innerHTML = drafts.map((d) => `
        <div class="mail-item" data-draft-id="${esc(d.id)}">
          <div class="mail-row">
            <span class="mail-sender">Re: ${esc(d.sender)}</span>
            <span class="mail-time">${esc(ago(d.created))}</span>
          </div>
          <div class="mail-subject">${esc(d.subject)}</div>
          <textarea class="draft-body" rows="5">${esc(d.body)}</textarea>
          <div class="mail-actions">
            <button data-act="send"    title="Send this reply">Send</button>
            <button data-act="discard" title="Throw it away">Discard</button>
          </div>
        </div>`).join('');
        } catch (e) {
            body.innerHTML = errorBox(e.message);
        }
    },

    async action(tile, body, act, target) {
        const card = target?.closest('[data-draft-id]');
        const id = card?.dataset?.draftId;
        if (act === 'refresh') return this.refresh(tile, body);
        if (!id) return;

        if (act === 'send') {
            const edited = card.querySelector('.draft-body')?.value ?? '';
            await api(`/api/drafts/${encodeURIComponent(id)}`, {
                method: 'PATCH', body: JSON.stringify({ body: edited }),
            });
            await api(`/api/drafts/${encodeURIComponent(id)}/send`, { method: 'POST' });
            document.dispatchEvent(new CustomEvent('hub:toast',
                { detail: { text: 'Reply sent.' } }));
            return this.refresh(tile, body);
        }
        if (act === 'discard') {
            await api(`/api/drafts/${encodeURIComponent(id)}/discard`, { method: 'POST' });
            return this.refresh(tile, body);
        }
    },
};
