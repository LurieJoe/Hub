/* GitHub — recently pushed repos, and what's open on them. */

import { esc, api, spinner, errorBox, placeholder } from '../util.js';

function pushed(days) {
    if (days === null || days === undefined) return '';
    if (days < 0.04) return 'just now';
    if (days < 1) return `${Math.round(days * 24)}h ago`;
    if (days < 30) return `${Math.round(days)}d ago`;
    if (days < 365) return `${Math.round(days / 30)}mo ago`;
    return `${(days / 365).toFixed(1)}y ago`;
}

export default {
    type: 'github',
    icon: '🐙',

    header() {
        return `
      <button class="tile-btn" data-act="connect" title="Save a token">⚙</button>
      <button class="tile-btn" data-act="refresh" title="Refresh">↻</button>`;
    },

    async mount(tile, body) {
        body.innerHTML = spinner('Checking repos…');
        await this.refresh(tile, body);
    },

    async refresh(tile, body, opts = {}) {
        let data;
        try {
            data = await api(`/api/github/activity${opts.force ? '?refresh=true' : ''}`);
        } catch (e) {
            body.innerHTML = errorBox(e.message);
            return;
        }
        if (!data.configured) {
            body.innerHTML = placeholder('No token saved — use ⚙ to add one.');
            return;
        }
        if (!data.repos.length) {
            body.innerHTML = placeholder('No repos visible to this token.');
            return;
        }
        // Only shown when the token is close to lapsing — see the provider.
        const warn = data.token_warning
            ? `<div class="gh-expiry">⚠ This token expires in ${
                Math.max(0, Math.round(data.token_expires_days))} day${
                Math.round(data.token_expires_days) === 1 ? '' : 's'
              } — issue a new one and paste it with ⚙</div>`
            : '';

        body.innerHTML = warn + data.repos.map((r) => `
      <div class="mail-item ghrow" data-url="${esc(r.url)}"
           title="Open on GitHub">
        <div class="mail-row">
          <span class="mail-sender">${r.private ? '🔒 ' : ''}${esc(r.name)}</span>
          <span class="mail-time">${esc(pushed(r.days))}</span>
        </div>
        <div class="mail-subject">
          ${r.language ? `<span class="gh-lang">${esc(r.language)}</span>` : ''}
          ${r.open_prs ? `<span class="gh-pill gh-pr">${r.open_prs} PR${
            r.open_prs === 1 ? '' : 's'}</span>` : ''}
          ${r.open_issues ? `<span class="gh-pill gh-issue">${r.open_issues} issue${
            r.open_issues === 1 ? '' : 's'}</span>` : ''}
          ${!r.open_prs && !r.open_issues
            ? '<span class="rm-sep">nothing open</span>' : ''}
        </div>
      </div>`).join('');
    },

    async action(tile, body, act, target) {
        if (act === 'refresh') {
            body.innerHTML = spinner('Refreshing…');
            return this.refresh(tile, body, { force: true });
        }
        if (act === 'connect') {
            return document.dispatchEvent(new CustomEvent('hub:connect-github',
                { detail: { tileId: tile.instance_id } }));
        }
        const row = target?.closest?.('[data-url]');
        if (row && !act) window.open(row.dataset.url, '_blank', 'noopener');
    },
};
