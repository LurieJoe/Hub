/* Reminders — dated things that repeat.
 *
 * Separate from Deadlines because the behaviour differs where it counts: a
 * deadline goes overdue and stays there until dealt with, a reminder rolls to
 * its next occurrence once the day passes. */

import { api, spinner, errorBox, placeholder } from '../util.js';
import { renderRows } from './dated.js';

export default {
    type: 'reminders',
    icon: '🔔',

    header() {
        return `
      <button class="tile-btn" data-act="add" title="Add a reminder">+</button>
      <button class="tile-btn" data-act="refresh" title="Refresh">↻</button>`;
    },

    async mount(tile, body) {
        body.innerHTML = spinner();
        await this.refresh(tile, body);
    },

    async refresh(tile, body) {
        let data;
        try {
            data = await api('/api/reminders');
        } catch (e) {
            body.innerHTML = errorBox(e.message);
            return;
        }
        if (!data.reminders.length) {
            body.innerHTML = placeholder(
                'No reminders yet — use + to add one, repeating or not.');
            return;
        }
        tile._rows = data.reminders;
        // The note lives in the reader for reminders — see subLine in dated.js.
        body.innerHTML = renderRows(data.reminders, { showNote: false });
    },

    async action(tile, body, act, target) {
        if (act === 'refresh') {
            body.innerHTML = spinner('Refreshing…');
            return this.refresh(tile, body);
        }
        if (act === 'add') {
            return document.dispatchEvent(new CustomEvent('hub:add-due',
                { detail: { tileId: tile.instance_id, mode: 'reminders' } }));
        }
        if (act === 'forget') {
            const row = target.closest('[data-key]');
            if (!row) return;
            await api('/api/reminders/items/remove', {
                method: 'POST', body: JSON.stringify({ label: row.dataset.key }) });
            return this.refresh(tile, body);
        }

        const idx = target?.closest?.('[data-open-due]')?.dataset?.openDue;
        if (idx !== undefined && !act) {
            const row = (tile._rows || [])[Number(idx)];
            if (row) {
                return document.dispatchEvent(new CustomEvent('hub:read-due', {
                    detail: { row, tileId: tile.instance_id, mode: 'reminders' },
                }));
            }
        }
    },
};
