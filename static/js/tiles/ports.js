/* Ports — what's listening on this Mac, and a way to stop it. */

import { esc, api, spinner, errorBox, placeholder } from '../util.js';

export default {
    type: 'ports',
    icon: '🔌',

    header() {
        return '<button class="tile-btn" data-act="refresh" title="Refresh">↻</button>';
    },

    async mount(tile, body) {
        body.innerHTML = spinner('Looking at open ports…');
        await this.refresh(tile, body);
    },

    async refresh(tile, body) {
        let data;
        try {
            data = await api('/api/ports');
        } catch (e) {
            body.innerHTML = errorBox(e.message);
            return;
        }
        if (!data.ports.length) {
            body.innerHTML = placeholder('Nothing is listening right now.');
            return;
        }
        body.innerHTML = data.ports.map((p) => `
      <div class="mail-item portrow${p.exposed ? ' portrow-exposed' : ''}"
           data-pid="${p.pid}" data-port="${p.port}">
        <div class="mail-row">
          <span class="mail-sender"><span class="portnum">:${p.port}</span>
            ${esc(p.command)}</span>
          <span class="mail-time">${p.hint ? esc(p.hint) : `pid ${p.pid}`}</span>
        </div>
        <div class="mail-subject">
          ${p.exposed
            ? '<span class="port-warn">reachable from the network</span>'
            : '<span class="rm-sep">this Mac only</span>'}
          ${p.hint ? `<span class="rm-sep"> · pid ${p.pid}</span>` : ''}
        </div>
        <div class="mail-actions">
          ${p.can_kill
            ? '<button data-act="kill" title="Stop this process">✕</button>'
            : `<span class="port-locked" title="${esc(p.locked)}">🔒</span>`}
        </div>
      </div>`).join('');
    },

    async action(tile, body, act, target) {
        if (act === 'refresh') {
            body.innerHTML = spinner('Refreshing…');
            return this.refresh(tile, body);
        }
        if (act === 'kill') {
            const row = target.closest('[data-pid]');
            if (!row) return;
            const { pid, port } = row.dataset;
            const name = row.querySelector('.mail-sender').innerText.trim();
            // Stopping a server is not undoable and unsaved work goes with it,
            // so this asks every time rather than relying on aim.
            if (!confirm(`Stop ${name}?\n\nThis ends the process (pid ${pid}). `
                       + `Anything it hasn't saved is lost.`)) return;
            row.classList.add('tile-busy');
            try {
                const res = await api('/api/ports/kill', {
                    method: 'POST',
                    body: JSON.stringify({ pid: Number(pid), port: Number(port) }),
                });
                toast(res.note === 'forced'
                    ? `Stopped ${res.stopped} (it had to be forced).`
                    : `Stopped ${res.stopped}.`);
            } catch (e) {
                document.dispatchEvent(new CustomEvent('hub:toast',
                    { detail: { text: e.message } }));
            }
            return this.refresh(tile, body);
        }
    },
};
