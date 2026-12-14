/* Deadlines and renewals — dated items, TLS certs, and domain registrations. */

import { api, esc, spinner, errorBox, placeholder } from '../util.js';

const ICON = { item: '🗓', cert: '🔒', domain: '🌐' };

function countdown(row) {
    if (row.days === null || row.days === undefined) return '—';
    if (row.days < 0) return `${Math.abs(row.days)}d overdue`;
    if (row.days === 0) return 'today';
    if (row.days === 1) return 'tomorrow';
    if (row.days < 90) return `${row.days}d`;
    return `${Math.round(row.days / 30)}mo`;
}

export function longDate(iso) {
    if (!iso) return '';
    return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined,
        { year: 'numeric', month: 'short', day: 'numeric' });
}

/* Second line: "Source | Date — Note".
 *
 * Source answers "who do I renew this with", which the title never does —
 * a certificate row and a registration row for the same domain are renewed in
 * completely different places. It's read off the certificate issuer or the
 * RDAP registrar where we can, and typed in otherwise. */
function subLine(row) {
    const parts = [];
    if (row.source) parts.push(esc(row.source));
    if (row.date) parts.push(esc(longDate(row.date)));
    let line = parts.join(' <span class="dl-sep">|</span> ');
    if (row.note) line += `${line ? ' — ' : ''}${esc(row.note)}`;
    return line || '<span class="dl-sep">no date</span>';
}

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
            data = await api(
                `/api/deadlines${opts.force ? '?refresh=true' : ''}`);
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
        body.innerHTML = data.deadlines.map((row, i) => `
      <div class="mail-item deadline mail-clickable deadline-${esc(row.urgency)}"
           data-kind="${esc(row.kind)}" data-key="${esc(row.key)}"
           data-open-deadline="${i}" title="Click to open">
        <div class="mail-row">
          <span class="mail-sender">${ICON[row.kind] || '•'} ${esc(row.label)}</span>
          <span class="mail-time deadline-days">${esc(countdown(row))}</span>
        </div>
        <div class="mail-subject">${subLine(row)}</div>
        <div class="mail-actions">
          <button data-act="forget" title="Stop tracking">✕</button>
        </div>
      </div>`).join('');
    },

    async action(tile, body, act, target) {
        if (act === 'refresh') {
            // Force past the cache — the usual reason to press this is that
            // something errored and you want it tried again.
            body.innerHTML = spinner('Re-checking…');
            return this.refresh(tile, body, { force: true });
        }
        if (act === 'add') {
            return document.dispatchEvent(new CustomEvent('hub:add-deadline',
                { detail: { tileId: tile.instance_id } }));
        }

        // Open a row — a long note is truncated in the list, so there has to
        // be somewhere to read the whole thing.
        const idx = target?.closest?.('[data-open-deadline]')?.dataset?.openDeadline;
        if (idx !== undefined && !act) {
            const row = (tile._rows || [])[Number(idx)];
            if (row) {
                return document.dispatchEvent(new CustomEvent('hub:read-deadline',
                    { detail: { row, tileId: tile.instance_id } }));
            }
        }
        if (act === 'forget') {
            const row = target.closest('[data-kind]');
            if (!row) return;
            const { kind, key } = row.dataset;
            // A cert and a registration are two rows from one domain, so
            // forgetting either drops the domain itself.
            if (kind === 'item') {
                await api('/api/deadlines/items/remove', {
                    method: 'POST', body: JSON.stringify({ label: key }) });
            } else {
                await api('/api/deadlines/domains/remove', {
                    method: 'POST', body: JSON.stringify({ domain: key }) });
            }
            return this.refresh(tile, body);
        }
    },
};
