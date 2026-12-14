/* Shopify orders — what's come in lately, and what still needs fulfilling. */

import { esc, api, spinner, errorBox, placeholder, ago } from '../util.js';

export default {
    type: 'shopify',
    icon: '🛒',

    header() {
        return `
      <button class="tile-btn" data-act="connect" title="Connect a store">⚙</button>
      <button class="tile-btn" data-act="refresh" title="Refresh">↻</button>`;
    },

    async mount(tile, body) {
        body.innerHTML = spinner('Checking orders…');
        await this.refresh(tile, body);
    },

    /* Settled orders stop being news. Anything still waiting to ship stays
     * whatever its age — that's the part of this tile that's actionable. */
    _showAll(tile) {
        try {
            return localStorage.getItem(`hub-shop-all:${tile.instance_id}`) === '1';
        } catch { return false; }
    },

    _setShowAll(tile, on) {
        try {
            localStorage.setItem(`hub-shop-all:${tile.instance_id}`, on ? '1' : '0');
        } catch { /* private window — the toggle just won't persist */ }
    },

    async refresh(tile, body, opts = {}) {
        let data;
        try {
            data = await api(`/api/shopify/orders${opts.force ? '?refresh=true' : ''}`);
        } catch (e) {
            body.innerHTML = errorBox(e.message);
            return;
        }
        if (!data.configured) {
            body.innerHTML = placeholder(
                'No store connected — use ⚙ to add one.');
            return;
        }
        if (!data.orders.length) {
            body.innerHTML = placeholder(`No orders yet. ${esc(data.note || '')}`);
            return;
        }

        const days = data.hide_fulfilled_after_days ?? 7;
        const cutoff = Date.now() - days * 86400000;
        const showAll = this._showAll(tile);

        const stale = (o) => {
            if (o.fulfillment_status !== 'fulfilled') return false;
            const when = Date.parse(o.fulfilled_at || o.created_at);
            return Number.isFinite(when) && when < cutoff;
        };
        const hidden = data.orders.filter(stale).length;
        const rows = showAll ? data.orders : data.orders.filter((o) => !stale(o));

        const head = data.unfulfilled
            ? `<div class="shop-summary">${data.unfulfilled} paid and waiting to ship</div>`
            : '<div class="shop-summary shop-clear">Nothing waiting to ship</div>';

        // Never drop rows silently — say how many and offer them back.
        const note = hidden
            ? `<div class="shop-hidden">
                 ${showAll
                    ? `showing ${hidden} shipped over ${days} days ago`
                    : `${hidden} shipped over ${days} days ago hidden`}
                 <button data-act="toggle-old">${showAll ? 'hide' : 'show'}</button>
               </div>`
            : '';

        if (!rows.length) {
            body.innerHTML = head + note
                + `<div class="tile-placeholder">Nothing from the last ${days} days.</div>`;
            return;
        }

        body.innerHTML = head + note + rows.map((o) => `
      <div class="mail-item shoprow${o.needs_action ? ' shoprow-action' : ''}"
           data-url="${esc(o.admin_url)}" title="Open in Shopify admin">
        <div class="mail-row">
          <span class="mail-sender">${esc(o.name)} — ${esc(o.customer)}</span>
          <span class="mail-time">${esc(o.total)}</span>
        </div>
        <div class="mail-subject">
          <span class="shop-status shop-${esc(o.fulfillment_status)}">${
            esc(o.fulfillment_status)}</span>
          <span class="rm-sep"> · </span>${esc(o.financial_status)}
          <span class="rm-sep"> · </span>${o.units} item${o.units === 1 ? '' : 's'}
          <span class="rm-sep"> · ${esc(ago(o.created_at))}</span>
        </div>
      </div>`).join('');
    },

    async action(tile, body, act, target) {
        if (act === 'refresh') {
            body.innerHTML = spinner('Refreshing…');
            return this.refresh(tile, body, { force: true });
        }
        if (act === 'connect') {
            return document.dispatchEvent(new CustomEvent('hub:connect-shopify',
                { detail: { tileId: tile.instance_id } }));
        }
        if (act === 'toggle-old') {
            this._setShowAll(tile, !this._showAll(tile));
            // Re-render from the cached response rather than re-fetching —
            // this is a view change, not new data.
            return this.refresh(tile, body);
        }
        const row = target?.closest?.('[data-url]');
        if (row && !act) window.open(row.dataset.url, '_blank', 'noopener');
    },
};
