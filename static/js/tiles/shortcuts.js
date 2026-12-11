/* Shortcuts tile — Terminal comes preloaded; + adds more via a native picker. */

import { api, esc, spinner, errorBox, placeholder } from '../util.js';

export default {
    type: 'shortcuts',
    icon: '⚡',

    header() {
        return `<button class="tile-btn" data-act="add" title="Add a shortcut">+</button>`;
    },

    async mount(tile, body) {
        body.innerHTML = spinner();
        await this.refresh(tile, body);
    },

    async refresh(tile, body) {
        try {
            const { shortcuts } = await api('/api/tiles/shortcuts');
            if (!shortcuts.length) {
                body.innerHTML = placeholder('Nothing here yet — click + to add an app.');
                return;
            }
            body.innerHTML = shortcuts.map((s) => `
        <div class="mail-item" data-path="${esc(s.path)}">
          <div class="mail-row">
            <span class="mail-sender">${esc(s.icon || '▸')} ${esc(s.label)}</span>
            <span class="mail-time">
              <button data-act="launch" title="Open">↗</button>
              <button data-act="forget" title="Remove">✕</button>
            </span>
          </div>
        </div>`).join('');
        } catch (e) {
            body.innerHTML = errorBox(e.message);
        }
    },

    async action(tile, body, act, target) {
        const path = target?.closest('[data-path]')?.dataset?.path;

        if (act === 'add') {
            const picked = await api('/api/launcher/browse', { method: 'POST' });
            if (picked.cancelled) return;
            await api('/api/tiles/shortcuts', {
                method: 'POST',
                body: JSON.stringify({ label: picked.label, path: picked.path }),
            });
            return this.refresh(tile, body);
        }
        if (act === 'launch' && path) {
            return api('/api/launcher/open', {
                method: 'POST', body: JSON.stringify({ path }),
            });
        }
        if (act === 'forget' && path) {
            await api(`/api/tiles/shortcuts?path=${encodeURIComponent(path)}`,
                      { method: 'DELETE' });
            return this.refresh(tile, body);
        }
    },
};
