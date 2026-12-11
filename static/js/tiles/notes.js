/* Notes tile — local scratchpad, kept in localStorage. No backend. */

import { esc } from '../util.js';

const KEY = 'hub-notes-v1';

export default {
    type: 'notes',
    icon: '📝',

    header() {
        return `<button class="tile-btn" data-act="clear" title="Clear">✕</button>`;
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
            localStorage.removeItem(KEY);
            return this.mount(tile, body);
        }
    },
};
