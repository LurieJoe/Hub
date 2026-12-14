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

        const head = data.unfulfilled
            ? `<div class="shop-summary">${data.unfulfilled} paid and waiting to ship</div>`
            : '<div class="shop-summary shop-clear">Nothing waiting to ship</div>';

        body.innerHTML = head + data.orders.map((o) => `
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
        const row = target?.closest?.('[data-url]');
        if (row && !act) window.open(row.dataset.url, '_blank', 'noopener');
    },
};
