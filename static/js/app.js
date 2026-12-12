/* Bootstrap: fetch the catalog, place tiles, wire the chrome. */

import { api, esc } from './util.js';
import * as layout from './grid.js';
import * as registry from './registry.js';
import * as privacy from './privacy.js';

let catalog = [];

const THEME_KEY = 'hub-theme-v1';

/* style.css ships eight palettes as theme-* classes (plus bare dark as the
 * :root default), so the picker just swaps one class. */
const THEMES = ['dark', 'theme-light', 'theme-purple', 'theme-green',
                'theme-orange', 'theme-teal', 'theme-berry', 'theme-cranberry'];

function applyTheme(theme) {
    if (!THEMES.includes(theme)) theme = 'dark';
    THEMES.forEach((t) => { if (t !== 'dark') document.body.classList.remove(t); });
    if (theme !== 'dark') document.body.classList.add(theme);
    localStorage.setItem(THEME_KEY, theme);
    const select = document.getElementById('theme-select');
    if (select && select.value !== theme) select.value = theme;
}

function toast(text) {
    const el = document.getElementById('toast');
    if (!el) return;
    el.textContent = text;
    el.classList.remove('hidden');
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.add('hidden'), 3200);
}

/* --- views (virtual desktops) --- */

function renderViewTabs() {
    const host = document.getElementById('view-tabs');
    if (!host) return;
    const current = layout.getView();
    host.innerHTML = layout.listViews().map((v) => `
      <button class="ws-btn${v.id === current ? ' ws-active' : ''}"
              data-view="${esc(v.id)}" title="Double-click to rename">${esc(v.name)}</button>`
    ).join('') + '<button class="ws-btn" id="add-view-btn" title="New view">+</button>';
}

function openViewModal(mode, viewId) {
    const modal = document.getElementById('view-modal');
    const input = modal.querySelector('[name=view-name]');
    const del = modal.querySelector('#view-delete');
    modal.dataset.mode = mode;
    modal.dataset.viewId = viewId || '';
    modal.querySelector('[data-view-title]').textContent =
        mode === 'rename' ? 'Rename view' : 'New view';
    const existing = layout.listViews().find((v) => v.id === viewId);
    input.value = mode === 'rename' && existing ? existing.name : '';
    del.classList.toggle('hidden',
        mode !== 'rename' || layout.listViews().length <= 1);
    modal.classList.remove('hidden');
    setTimeout(() => input.focus(), 50);
}

function saveViewModal() {
    const modal = document.getElementById('view-modal');
    const name = modal.querySelector('[name=view-name]').value.trim();
    if (!name) return toast('Give the view a name.');

    if (modal.dataset.mode === 'rename') {
        layout.renameView(modal.dataset.viewId, name);
    } else {
        const id = layout.addView(name);
        layout.applyView(id);
    }
    renderViewTabs();
    layout.applyView(layout.getView());
    modal.classList.add('hidden');
}

function deleteCurrentModalView() {
    const modal = document.getElementById('view-modal');
    const id = modal.dataset.viewId;
    const v = layout.listViews().find((x) => x.id === id);
    if (!confirm(`Delete the "${v ? v.name : id}" view? Its tiles stay in other views.`)) return;
    if (!layout.deleteView(id)) return toast("That's the last view — Hub needs one.");
    modal.classList.add('hidden');
    renderViewTabs();
    layout.applyView(layout.getView());
    toast('View deleted.');
}

/* --- add-tile picker --- */

function openAddTile() {
    const list = document.getElementById('add-tile-list');
    // Offer what isn't on THIS view — a tile sitting on another view is still
    // available here. The first version asked "is this tile placed anywhere",
    // which made the picker useless on an empty tab.
    const absent = catalog.filter((t) => !layout.isInView(t.instance_id));
    const viewName = (layout.listViews().find((v) => v.id === layout.getView()) || {}).name
        || layout.getView();

    const newAccount = `
      <div class="mail-item" data-new-account style="cursor:pointer">
        <div class="mail-row">
          <span class="mail-sender">➕ New mail account…</span>
          <span class="mail-time">setup</span>
        </div>
        <div class="mail-subject">Add a mailbox without editing any files</div>
      </div>`;

    const rows = absent.length
        ? absent.map((t) => {
            const mod = registry.moduleFor(t.type);
            return `
          <div class="mail-item" data-add="${esc(t.instance_id)}" style="cursor:pointer">
            <div class="mail-row">
              <span class="mail-sender">${esc(mod?.icon || '▣')} ${esc(t.label)}</span>
              <span class="mail-time">${esc(t.type)}</span>
            </div>
          </div>`;
        }).join('')
        : `<p class="tile-placeholder">Every tile is already on ${esc(viewName)}.</p>`;

    // Existing mailboxes, so account management lives in one place rather than
    // in accounts.json.
    const accounts = catalog.filter((t) => t.type === 'mail').map((t) => `
      <div class="mail-item">
        <div class="mail-row">
          <span class="mail-sender">📧 ${esc(t.label)}</span>
          <span class="mail-time">
            <button data-forget="${esc(t.config.account_id)}"
                    data-label="${esc(t.label)}">Remove</button>
          </span>
        </div>
        <div class="mail-subject">${esc(t.config.address || '')}</div>
      </div>`).join('');

    list.innerHTML = `<div class="section-label">Add to ${esc(viewName)}</div>`
        + rows
        + '<div class="section-label">Mailboxes</div>'
        + accounts + newAccount;
    document.getElementById('add-tile-modal').classList.remove('hidden');
}

/* --- compose / reply --- */

function openCompose({ accountId, messageId, quoted, label }) {
    const modal = document.getElementById('compose-modal');
    modal.dataset.accountId = accountId;
    modal.dataset.messageId = messageId || '';
    modal.querySelector('[data-compose-title]').textContent =
        messageId ? `Reply — ${label}` : `New email — ${label}`;
    modal.querySelector('[name=to]').value = '';
    modal.querySelector('[name=subject]').value = '';
    modal.querySelector('[name=body]').value = quoted
        ? `\n\n---\n${quoted.slice(0, 2000)}`
        : '';
    modal.querySelector('[name=to]').parentElement.style.display = messageId ? 'none' : '';
    modal.querySelector('[name=subject]').parentElement.style.display = messageId ? 'none' : '';
    modal.classList.remove('hidden');
    modal.querySelector('[name=body]').focus();
}

async function sendCompose() {
    const modal = document.getElementById('compose-modal');
    const accountId = modal.dataset.accountId;
    const messageId = modal.dataset.messageId;
    const body = modal.querySelector('[name=body]').value.trim();
    if (!body) return toast('Nothing to send.');

    const payload = messageId
        ? { to: ['-'], subject: '', body, in_reply_to: messageId }
        : {
            to: modal.querySelector('[name=to]').value.split(',')
                .map((s) => s.trim()).filter(Boolean),
            subject: modal.querySelector('[name=subject]').value,
            body,
        };
    if (!messageId && !payload.to.length) return toast('Add a recipient.');

    try {
        await api(`/api/mail/${encodeURIComponent(accountId)}/send`, {
            method: 'POST', body: JSON.stringify(payload),
        });
        modal.classList.add('hidden');
        toast('Sent.');
    } catch (e) {
        toast(e.message);
    }
}


async function forgetAccount(accountId, label) {
    if (!confirm(`Remove "${label}" from Hub?\n\n`
        + 'The mailbox itself is untouched — this only stops Hub reading it. '
        + 'Your saved password stays in the Keychain.')) return;
    try {
        const res = await api(
            `/api/tiles/accounts/mail/${encodeURIComponent(accountId)}`,
            { method: 'DELETE' });
        layout.forgetTile(res.instance_id);
        const entry = registry.getMounted(res.instance_id);
        if (entry) {
            layout.detach(entry.el);
            entry.el.remove();
            registry.unmount(res.instance_id);
        }
        const data = await api('/api/tiles/catalog');
        catalog = data.tiles || [];
        openAddTile();
        toast(`Removed ${label}.`);
    } catch (e) {
        toast(e.message);
    }
}

/* --- new mail account --- */

function openAccountForm() {
    const modal = document.getElementById('account-modal');
    modal.querySelectorAll('input').forEach((i) => { i.value = ''; });
    modal.querySelector('[name=provider]').value = 'imap';
    modal.querySelector('[name=tenant]').value = 'consumers';
    modal.querySelector('[name=scopes]').value = 'full';
    modal.querySelector('[name=trash_folder]').value = 'Trash';
    syncAccountFields();
    modal.classList.remove('hidden');
    setTimeout(() => modal.querySelector('[name=label]').focus(), 50);
}

function syncAccountFields() {
    const modal = document.getElementById('account-modal');
    const imap = modal.querySelector('[name=provider]').value === 'imap';
    modal.querySelectorAll('[data-when="imap"]')
        .forEach((el) => el.classList.toggle('hidden', !imap));
    modal.querySelectorAll('[data-when="graph"]')
        .forEach((el) => el.classList.toggle('hidden', imap));
}

async function submitAccountForm() {
    const modal = document.getElementById('account-modal');
    const val = (n) => modal.querySelector(`[name=${n}]`).value.trim();
    const payload = {
        label: val('label'),
        address: val('address'),
        provider: val('provider'),
        imap_host: val('imap_host'),
        smtp_host: val('smtp_host'),
        username: val('username'),
        password: modal.querySelector('[name=password]').value,
        trash_folder: val('trash_folder') || 'Trash',
        client_id: val('client_id'),
        tenant: val('tenant') || 'consumers',
        scopes: val('scopes') || 'full',
        accent: val('accent'),
    };

    const btn = document.getElementById('account-save');
    btn.disabled = true;
    btn.textContent = 'Adding…';
    try {
        const res = await api('/api/tiles/accounts/mail', {
            method: 'POST', body: JSON.stringify(payload),
        });
        modal.querySelector('[name=password]').value = '';
        modal.classList.add('hidden');

        // Pull the catalog again so the new tile exists, then drop it on this view.
        const data = await api('/api/tiles/catalog');
        catalog = data.tiles || [];
        const tile = catalog.find((t) => t.instance_id === res.instance_id);
        if (tile) {
            layout.addToView(tile.instance_id);
            const el = registry.createTile(tile);
            if (el) {
                layout.attach(el);
                const entry = registry.getMounted(tile.instance_id);
                entry.module.mount(entry.tile, entry.bodyEl).catch((e) => toast(e.message));
            }
        }
        toast(res.provider === 'graph'
            ? `${res.label} added — open the tile and sign in.`
            : `${res.label} added.`);
    } catch (e) {
        toast(e.message);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Add mailbox';
    }
}

/* --- move to folder --- */

function openMove({ accountId, messageId, folders, from, label, tileId }) {
    const modal = document.getElementById('move-modal');
    modal.dataset.accountId = accountId;
    modal.dataset.messageId = messageId;
    modal.dataset.from = from || '';
    modal.dataset.tileId = tileId;
    modal.querySelector('[data-move-title]').textContent = `Move — ${label}`;
    modal.querySelector('[data-move-body]').innerHTML = folders.length
        ? folders.map((f) => `
        <div class="mail-item" data-dest="${esc(f.raw)}"
             style="cursor:pointer;padding-left:${12 + f.depth * 14}px">
          <div class="mail-row">
            <span class="mail-sender">📁 ${esc(f.leaf)}</span>
            <span class="mail-time">→</span>
          </div>
        </div>`).join('')
        : '<p class="tile-placeholder">No folders reported by this server.</p>';
    modal.classList.remove('hidden');
}

async function doMove(dest) {
    const modal = document.getElementById('move-modal');
    const { accountId, messageId, from, tileId } = modal.dataset;
    try {
        await api(`/api/mail/${encodeURIComponent(accountId)}/messages/`
                  + `${encodeURIComponent(messageId)}/move`, {
            method: 'POST',
            body: JSON.stringify({ destination: dest, folder: from || null }),
        });
        modal.classList.add('hidden');
        toast('Moved.');
        const entry = registry.getMounted(tileId);
        if (entry) entry.module.refresh(entry.tile, entry.bodyEl);
    } catch (e) {
        toast(e.message);
    }
}

/* --- hidden files manager --- */

async function openHiddenFiles(tileId) {
    const modal = document.getElementById('hidden-modal');
    modal.dataset.tileId = tileId || '';
    const bodyEl = modal.querySelector('[data-hidden-body]');
    bodyEl.innerHTML = '<p class="tile-placeholder">Loading…</p>';
    modal.classList.remove('hidden');

    try {
        const { hidden, exclude } = await api('/api/files/hidden');
        const fileRows = hidden.length
            ? hidden.map((h) => `
          <div class="mail-item">
            <div class="mail-row">
              <span class="mail-sender">${esc(h.split('/').pop())}</span>
              <span class="mail-time">
                <button data-act="unhide" data-path="${esc(h)}">Restore</button>
              </span>
            </div>
            <div class="mail-subject">${esc(h)}</div>
          </div>`).join('')
            : '<p class="tile-placeholder">No individually hidden files.</p>';

        const ruleRows = exclude.length
            ? exclude.map((r) => `
          <div class="mail-item">
            <div class="mail-row">
              <span class="mail-sender">🚫 ${esc(r)}</span>
              <span class="mail-time">
                <button data-act="unexclude" data-path="${esc(r)}">Remove</button>
              </span>
            </div>
          </div>`).join('')
            : '<p class="tile-placeholder">No folder exclusions.</p>';

        bodyEl.innerHTML = `
      <div class="section-label">Hidden folders</div>${ruleRows}
      <div class="section-label">Hidden files</div>${fileRows}`;
    } catch (e) {
        bodyEl.innerHTML = `<p class="tile-placeholder" style="color:#f87171">${esc(e.message)}</p>`;
    }
}

function refreshFilesTile() {
    const entry = registry.allMounted().find((m) => m.tile.type === 'files');
    if (entry) entry.module.refresh(entry.tile, entry.bodyEl);
}

/* --- live updates --- */

function startSse() {
    const es = new EventSource('/api/events');

    es.addEventListener('mail_update', (ev) => {
        const { account_id } = JSON.parse(ev.data);
        const entry = registry.allMounted()
            .find((m) => m.tile.config.account_id === account_id);
        if (entry) entry.module.refresh(entry.tile, entry.bodyEl);
    });

    es.addEventListener('draft_ready', (ev) => {
        const { subject } = JSON.parse(ev.data);
        toast(`AI drafted a reply to "${subject}" — review it in AI Drafts.`);
        const entry = registry.allMounted().find((m) => m.tile.type === 'drafts');
        if (entry) entry.module.refresh(entry.tile, entry.bodyEl);
    });

    es.addEventListener('mail_error', (ev) => {
        const { account_id, detail } = JSON.parse(ev.data);
        console.warn('[mail]', account_id, detail);
    });

    es.onerror = () => { /* EventSource retries on its own */ };
}

/* --- wiring --- */

function wireChrome() {
    document.getElementById('theme-select')?.addEventListener('change', (ev) => {
        applyTheme(ev.target.value);
    });

    document.getElementById('add-tile-btn')?.addEventListener('click', openAddTile);

    document.getElementById('privacy-btn')?.addEventListener('click', () => {
        const on = privacy.toggleGlobal();
        toast(on
            ? 'Privacy on — every tile is blanked. ⇧⌘H toggles it.'
            : 'Privacy off.');
    });

    // Panic key for when someone walks up mid-demo.
    document.addEventListener('keydown', (ev) => {
        const mod = ev.metaKey || ev.ctrlKey;
        if (mod && ev.shiftKey && (ev.key === 'H' || ev.key === 'h')) {
            ev.preventDefault();
            const on = privacy.toggleGlobal();
            toast(on ? 'Privacy on.' : 'Privacy off.');
        }
    });

    document.getElementById('move-modal')?.addEventListener('click', (ev) => {
        const dest = ev.target.closest('[data-dest]')?.dataset?.dest;
        if (dest) doMove(dest);
    });

    document.getElementById('hidden-modal')?.addEventListener('click', async (ev) => {
        const btn = ev.target.closest('[data-act]');
        if (!btn) return;
        const act = btn.dataset.act;
        const path = btn.dataset.path;
        try {
            if (act === 'unhide') {
                await api('/api/files/unhide', {
                    method: 'POST', body: JSON.stringify({ path }) });
            } else if (act === 'unexclude') {
                await api('/api/files/unexclude', {
                    method: 'POST', body: JSON.stringify({ path }) });
            } else if (act === 'unhide-all') {
                await api('/api/files/unhide-all', { method: 'POST' });
            } else {
                return;
            }
            await openHiddenFiles(document.getElementById('hidden-modal').dataset.tileId);
            refreshFilesTile();
        } catch (e) {
            toast(e.message);
        }
    });

    document.getElementById('reset-btn')?.addEventListener('click', () => {
        if (confirm('Reset the layout? Tiles return to their default positions.')) {
            layout.resetLayout();
        }
    });

    // View tabs are re-rendered, so the listener lives on their container.
    const tabs = document.getElementById('view-tabs');
    tabs?.addEventListener('click', (ev) => {
        if (ev.target.id === 'add-view-btn') return openViewModal('new');
        const view = ev.target.closest('[data-view]')?.dataset?.view;
        if (view) {
            // Don't re-render the strip here: replacing the button between the
            // two clicks of a double-click means dblclick never fires, which
            // killed rename-by-double-click. applyView already moves the
            // active class, so there's nothing to redraw.
            layout.applyView(view);
        }
    });
    tabs?.addEventListener('dblclick', (ev) => {
        const view = ev.target.closest('[data-view]')?.dataset?.view;
        if (view) openViewModal('rename', view);
    });

    document.getElementById('assign-save')?.addEventListener('click', () => {
        const modal = document.getElementById('assign-modal');
        const tileId = modal.dataset.tileId;
        const picked = new Set([...modal.querySelectorAll('input:checked')]
            .map((i) => i.value));

        layout.listViews().forEach((v) => {
            if (picked.has(v.id)) layout.addToView(tileId, v.id);
            else layout.removeFromView(tileId, v.id);
        });

        modal.classList.add('hidden');
        layout.applyView(layout.getView());

        // A tile just ticked onto the view we're looking at needs mounting.
        const entry = registry.getMounted(tileId);
        if (entry && picked.has(layout.getView())) {
            entry.module.mount(entry.tile, entry.bodyEl).catch((e) => toast(e.message));
        }
        toast(picked.size
            ? `Showing on ${picked.size} view${picked.size === 1 ? '' : 's'}.`
            : 'Removed from every view — add it back from + Add Tile.');
    });

    document.getElementById('view-save')?.addEventListener('click', saveViewModal);
    document.getElementById('view-delete')?.addEventListener('click', deleteCurrentModalView);
    document.getElementById('view-modal')?.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') saveViewModal();
    });

    document.getElementById('account-modal')
        ?.querySelector('[name=provider]')
        ?.addEventListener('change', syncAccountFields);
    document.getElementById('account-save')?.addEventListener('click', submitAccountForm);

    // Close any modal via its ✕, its backdrop, or Escape.
    document.querySelectorAll('.modal').forEach((modal) => {
        modal.addEventListener('click', (ev) => {
            if (ev.target === modal || ev.target.dataset.act === 'close-modal') {
                modal.classList.add('hidden');
            }
        });
    });
    document.addEventListener('keydown', (ev) => {
        if (ev.key === 'Escape') {
            document.querySelectorAll('.modal:not(.hidden)')
                .forEach((m) => m.classList.add('hidden'));
        }
    });

    document.getElementById('add-tile-list')?.addEventListener('click', (ev) => {
        if (ev.target.closest('[data-new-account]')) {
            document.getElementById('add-tile-modal').classList.add('hidden');
            return openAccountForm();
        }

        const forget = ev.target.closest('[data-forget]');
        if (forget) {
            ev.stopPropagation();
            return forgetAccount(forget.dataset.forget, forget.dataset.label);
        }
        const id = ev.target.closest('[data-add]')?.dataset?.add;
        if (!id) return;
        const tile = catalog.find((t) => t.instance_id === id);
        if (!tile) return;

        layout.addToView(id);
        // The DOM node already exists (every catalog tile is built at boot);
        // it just isn't attached to this view's grid yet.
        let entry = registry.getMounted(id);
        if (!entry) {
            registry.createTile(tile);
            entry = registry.getMounted(id);
        }
        if (entry) {
            entry.el.style.display = '';
            layout.attach(entry.el);
            entry.module.mount(entry.tile, entry.bodyEl).catch((e) => toast(e.message));
        }
        document.getElementById('add-tile-modal').classList.add('hidden');
    });

    document.getElementById('compose-send')?.addEventListener('click', sendCompose);

    document.addEventListener('hub:toast', (ev) => toast(ev.detail.text));
    document.addEventListener('hub:move', (ev) => openMove(ev.detail));
    document.addEventListener('hub:hidden-files',
        (ev) => openHiddenFiles(ev.detail.tileId));
    document.addEventListener('hub:compose', (ev) => openCompose(ev.detail));
    document.addEventListener('hub:rerender-header',
        (ev) => registry.rerenderHeader(ev.detail.id));
}

async function boot() {
    applyTheme(localStorage.getItem(THEME_KEY) || 'theme-light');
    wireChrome();

    try {
        const data = await api('/api/tiles/catalog');
        catalog = data.tiles || [];
    } catch (e) {
        toast(`Could not load tiles: ${e.message}`);
        return;
    }

    if (!catalog.some((t) => t.type === 'mail')) {
        toast('No mail accounts configured yet — run ./setup.sh to add one.');
    }

    await registry.mountAll(catalog);
    renderViewTabs();
    privacy.applyAll();
    if (privacy.isGlobal()) {
        toast('Privacy mode is on from last time — ⇧⌘H turns it off.');
    }
    startSse();
}

document.addEventListener('DOMContentLoaded', boot);
