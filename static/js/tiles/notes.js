/* Notes tile — local scratchpad, kept in localStorage. No backend. */

import { esc } from '../util.js';

const KEY = 'hub-notes-v1';

export default {
    type: 'notes',
    icon: '📝',

    header() {
        // Not ✕ — that's the tile-close button two slots along, and two
        // identical ✕ in one header is a note waiting to be lost.
        return `<button class="tile-btn" data-act="clear" title="Clear the note">🧹</button>`;
    },

    async mount(tile, body) {
        const saved = localStorage.getItem(KEY) || '';
        body.innerHTML = `<textarea class="notes-area"
        placeholder="Jot anything — saved as you type.">${esc(saved)}</textarea>`;
        const area = body.querySelector('.notes-area');
        let timer = null;
        area.addEventListener('input', () => {
            clearTimeout(timer);
            timer = setTimeout(() => localStorage.setItem(KEY, area.value), 300);
        });
    },

    async refresh(tile, body) { /* nothing to poll */ },

    async action(tile, body, act) {
        if (act === 'clear') {
            const existing = localStorage.getItem(KEY);
            if (existing && existing.trim()
                && !confirm('Clear this note? It is not recoverable.')) return;
            localStorage.removeItem(KEY);
            return this.mount(tile, body);
        }
    },
};
