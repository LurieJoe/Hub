/* Deadlines — fixed dates that go overdue: certificates, domain
 * registrations, and one-off dated items. Repeating things live in the
 * Reminders tile instead. */

import { api, spinner, errorBox, placeholder } from '../util.js';
import { renderRows } from './dated.js';

export default {
    type: 'deadlines',
    icon: '⏳',

    header() {
        return `
      <button class="tile-btn" data-act="add" title="Add a deadline or domain">+</button>
      <button class="tile-btn" data-act="refresh" title="Refresh">↻</button>`;
    },

    async mount(tile, body) {
        body.innerHTML = spinner('Checking certificates and registrations…');
        await this.refresh(tile, body);
    },

    async refresh(tile, body, opts = {}) {
        let data;
        try {
            data = await api(`/api/deadlines${opts.force ? '?refresh=true' : ''}`);
        } catch (e) {
            body.innerHTML = errorBox(e.message);
            return;
        }
        if (!data.deadlines.length) {
            body.innerHTML = placeholder(
                'Nothing tracked yet — use + to add a date or a domain.');
            return;
        }
        tile._rows = data.deadlines;
        body.innerHTML = renderRows(data.deadlines);
    },

    async action(tile, body, act, target) {
        if (act === 'refresh') {
            // Force past the cache — the usual reason to press this is that
            // something errored and you want it tried again.
            body.innerHTML = spinner('Re-checking…');
            return this.refresh(tile, body, { force: true });
        }
        if (act === 'add') {
            return document.dispatchEvent(new CustomEvent('hub:add-due',
                { detail: { tileId: tile.instance_id, mode: 'deadlines' } }));
        }
        if (act === 'forget') {
            const row = target.closest('[data-kind]');
            if (!row) return;
            const { kind, key } = row.dataset;
            // A cert and a registration are two rows from one domain, so
            // forgetting either drops the domain itself.
            const path = kind === 'item' ? 'items/remove' : 'domains/remove';
            const payload = kind === 'item' ? { label: key } : { domain: key };
            await api(`/api/deadlines/${path}`, {
                method: 'POST', body: JSON.stringify(payload) });
            return this.refresh(tile, body);
        }

        const idx = target?.closest?.('[data-open-due]')?.dataset?.openDue;
        if (idx !== undefined && !act) {
            const row = (tile._rows || [])[Number(idx)];
            if (row) {
                return document.dispatchEvent(new CustomEvent('hub:read-due', {
                    detail: { row, tileId: tile.instance_id, mode: 'deadlines' },
                }));
            }
        }
    },
};
