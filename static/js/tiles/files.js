/* Recent files tile — Spotlight-backed, with hiding.
 *
 * Two kinds of hiding, because they solve different problems:
 *   ✕  hides one file, for a one-off you don't want in the list
 *   🚫 excludes its whole folder, for a client project or anything personal —
 *      including files created there later
 */

import { api, esc, ago, spinner, errorBox, placeholder } from '../util.js';

export default {
    type: 'files',
    icon: '📄',

    header() {
        return `
      <button class="tile-btn" data-act="manage" title="Manage hidden files">🙈</button>
      <button class="tile-btn" data-act="refresh" title="Refresh">↻</button>`;
    },

    async mount(tile, body) {
        body.innerHTML = spinner('Asking Spotlight…');
        await this.refresh(tile, body);
    },

    async refresh(tile, body) {
        try {
            const { files, skipped } = await api('/api/files/recent?limit=20');
            if (!files.length) {
                body.innerHTML = placeholder(
                    skipped ? `Nothing to show — ${skipped} hidden.`
                            : 'No recent documents found.');
                return;
            }
            const note = skipped
                ? `<div class="folder-crumb">${skipped} hidden
                     <button data-act="manage">manage</button></div>`
                : '';
            body.innerHTML = note + files.map((f) => `
        <div class="mail-item" data-path="${esc(f.path)}">
          <div class="mail-row">
            <span class="mail-sender">
              <span class="file-badge" style="background:${esc(f.color)}">${esc(f.badge)}</span>
              ${esc(f.name)}
            </span>
            <span class="mail-time">${esc(ago(f.modified))}</span>
          </div>
          <div class="mail-subject">${esc(f.folder)}</div>
          <div class="mail-actions">
            <button data-act="reveal"  title="Show in Finder">📁</button>
            <button data-act="hide"    title="Hide this file">✕</button>
            <button data-act="exclude" title="Hide everything in this folder">🚫</button>
          </div>
        </div>`).join('');
        } catch (e) {
            body.innerHTML = errorBox(e.message);
        }
    },

    async action(tile, body, act, target) {
        const path = target?.closest('[data-path]')?.dataset?.path;

        if (act === 'refresh') return this.refresh(tile, body);
        if (act === 'manage') {
            return document.dispatchEvent(new CustomEvent('hub:hidden-files',
                { detail: { tileId: tile.instance_id } }));
        }
        if (act === 'reveal' && path) {
            return api('/api/launcher/reveal', {
                method: 'POST', body: JSON.stringify({ path }),
            });
        }
        if (act === 'hide' && path) {
            await api('/api/files/hide', {
                method: 'POST', body: JSON.stringify({ path }),
            });
            return this.refresh(tile, body);
        }
        if (act === 'exclude' && path) {
            // Exclude the containing folder, not the file.
            const dir = path.replace(/\/[^/]+$/, '');
            if (!dir || dir === path) return;
            document.dispatchEvent(new CustomEvent('hub:toast',
                { detail: { text: `Hiding everything in ${dir.split('/').pop()}` } }));
            await api('/api/files/exclude', {
                method: 'POST', body: JSON.stringify({ path: dir }),
            });
            return this.refresh(tile, body);
        }
        if (!act && path) {
            return api('/api/launcher/open', {
                method: 'POST', body: JSON.stringify({ path }),
            });
        }
    },
};
