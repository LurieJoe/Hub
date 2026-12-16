/* Bootstrap: fetch the catalog, place tiles, wire the chrome. */

import { api, esc, linkify, meetingUrl, findUrls, quoteReply } from './util.js';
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

function openCompose({ accountId, messageId, quoted, label, message }) {
    const modal = document.getElementById('compose-modal');
    modal.dataset.accountId = accountId;
    modal.dataset.messageId = messageId || '';
    modal.querySelector('[data-compose-title]').textContent =
        messageId ? `Reply — ${label}` : `New email — ${label}`;
    modal.querySelector('[name=to]').value = '';
    modal.querySelector('[name=subject]').value = '';
    // Quote like a mail client: attribution line, "> " prefixes, and the
    // cursor at the top so you type above the quote.
    const bodyField = modal.querySelector('[name=body]');
    bodyField.value = messageId ? quoteReply(quoted, message) : '';

    if (messageId && message) {
        modal.querySelector('[name=to]').value =
            message.sender_email || message.sender || '';
        const subject = message.subject || '';
        modal.querySelector('[name=subject]').value =
            /^re:/i.test(subject) ? subject : `Re: ${subject}`;
    }
    // Show To and Subject even on a reply — they're prefilled, and being able
    // to see and correct them is the point of a reply box.
    modal.querySelector('[name=to]').parentElement.style.display = '';
    modal.querySelector('[name=subject]').parentElement.style.display = '';

    modal.classList.remove('hidden');
    bodyField.focus();
    bodyField.setSelectionRange(0, 0);
    bodyField.scrollTop = 0;
}

async function sendCompose() {
    const modal = document.getElementById('compose-modal');
    const accountId = modal.dataset.accountId;
    const messageId = modal.dataset.messageId;
    const body = modal.querySelector('[name=body]').value.trim();
    if (!body) return toast('Nothing to send.');

    const to = modal.querySelector('[name=to]').value.split(',')
        .map((s) => s.trim()).filter(Boolean);
    const payload = {
        to,
        subject: modal.querySelector('[name=subject]').value,
        body,
        in_reply_to: messageId || null,
    };
    if (!to.length) return toast('Add a recipient.');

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

/* --- reading a message --- */

let readerContext = null;

function openReader(detail) {
    readerContext = detail;
    const { message, body, label, messageId } = detail;
    const modal = document.getElementById('reader-modal');

    modal.querySelector('[data-reader-title]').textContent =
        message?.subject || '(no subject)';

    const received = message?.received
        ? new Date(message.received).toLocaleString(undefined, {
            weekday: 'short', month: 'short', day: 'numeric',
            hour: 'numeric', minute: '2-digit' })
        : '';
    modal.querySelector('[data-reader-meta]').innerHTML = `
    <div class="reader-line"><span class="reader-key">From</span>
      <span class="reader-from">${esc(message?.sender || '')}</span>
      ${message?.sender_email ? `<span>&lt;${esc(message.sender_email)}&gt;</span>` : ''}
    </div>
    <div class="reader-line"><span class="reader-key">To</span>
      <span>${esc(label)}</span></div>
    ${received ? `<div class="reader-line"><span class="reader-key">When</span>
      <span>${esc(received)}</span></div>` : ''}`;

    renderMessageBody(modal.querySelector('[data-reader-body]'), detail);

    // A Join button goes in the footer with the other actions, not wedged
    // into the top of the message text.
    const join = meetingUrl(body, message?.subject);
    const foot = modal.querySelector('.modal-foot');
    foot.querySelector('.join-btn')?.remove();
    if (join) {
        const a = document.createElement('a');
        a.className = 'join-btn';
        a.href = join;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.textContent = 'Join meeting';
        a.style.cssText = 'text-decoration:none;padding:6px 14px;border-radius:6px;'
            + 'font-size:0.82rem;margin-right:auto';
        foot.prepend(a);
    }

    modal.classList.remove('hidden');

    // Opening a message marks it read, the way any mail client does.
    if (message?.unread) {
        api(`/api/mail/${encodeURIComponent(detail.accountId)}/messages/`
            + `${encodeURIComponent(messageId)}/read`
            + (detail.folder ? `?folder=${encodeURIComponent(detail.folder)}` : ''),
            { method: 'POST' })
            .then(() => refreshTile(detail.tileId))
            .catch(() => { /* reading still worked; leave it unread */ });
    }
}

function refreshTile(tileId) {
    const entry = registry.getMounted(tileId);
    if (entry) entry.module.refresh(entry.tile, entry.bodyEl);
}

async function readerAction(what) {
    if (!readerContext) return;
    const { accountId, messageId, folder, tileId, message, body, label } = readerContext;
    const base = `/api/mail/${encodeURIComponent(accountId)}`;
    const fq = folder ? `?folder=${encodeURIComponent(folder)}` : '';
    const modal = document.getElementById('reader-modal');

    try {
        if (what === 'reply') {
            modal.classList.add('hidden');
            return openCompose({ accountId, messageId, quoted: body, label, message });
        }
        if (what === 'delete') {
            if (!confirm('Delete this message?')) return;
            await api(`${base}/messages/${encodeURIComponent(messageId)}${fq}`,
                      { method: 'DELETE' });
            modal.classList.add('hidden');
            refreshTile(tileId);
            return toast('Deleted.');
        }
        if (what === 'move') {
            const { folders } = await api(`${base}/folders`);
            modal.classList.add('hidden');
            return openMove({ accountId, messageId, folders, from: folder,
                              label, tileId });
        }
    } catch (e) {
        toast(e.message);
    }
}

/* Render a message body: real HTML where there is any, text otherwise.
 *
 * HTML goes in a sandboxed iframe rather than straight into the page. It is
 * already sanitized server-side, but an iframe with no allow-scripts means
 * nothing in an email can execute even if something slipped through, and it
 * keeps the sender's CSS from leaking out and restyling Hub. */
function renderMessageBody(host, detail) {
    const { html, text, blocked_images: blocked } = detail;

    // pre-wrap is right for plain text and wrong for markup: the newlines in
    // the template below would render as blank lines above the frame.
    host.classList.toggle('reader-html', Boolean(html));

    if (!html) {
        host.innerHTML = text ? linkify(text) : '<em>(no text content)</em>';
        return;
    }

    host.innerHTML = `
    ${blocked ? `<div class="images-blocked">
        <span>${blocked} remote image${blocked === 1 ? '' : 's'} not loaded —
          they can tell the sender you opened this.</span>
        <button data-act="show-images">Show images</button>
      </div>` : ''}
    <iframe class="mail-frame" sandbox="allow-same-origin allow-popups
        allow-popups-to-escape-sandbox" referrerpolicy="no-referrer"></iframe>`;

    const frame = host.querySelector('.mail-frame');
    paintFrame(frame, html, false);

    host.querySelector('[data-act="show-images"]')?.addEventListener('click', (ev) => {
        paintFrame(frame, html, true);
        ev.target.closest('.images-blocked').remove();
    });
}

function paintFrame(frame, html, withImages) {
    // Put the parked URLs back only when asked.
    const markup = withImages
        ? html.replace(/data-hub-src=/g, 'src=')
        : html;

    // allow-scripts is deliberately absent, so this document can never run JS.
    frame.srcdoc = `<!DOCTYPE html><html><head>
      <meta charset="utf-8">
      <meta name="referrer" content="no-referrer">
      <base target="_blank">
      <style>
        html, body { margin: 0; padding: 0; }
        body {
          font: 14px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
          color: #1a1a1a; background: #fff;
          word-break: break-word; overflow-x: hidden;
        }
        img { max-width: 100%; height: auto; }
        table { max-width: 100%; }
        a { color: #0b57d0; }
      </style></head><body>${markup}</body></html>`;

    // Size the frame to its content. Readable without allow-scripts because
    // allow-same-origin is granted; nothing in the frame can execute.
    frame.onload = () => {
        try {
            const doc = frame.contentDocument;
            const height = Math.max(
                doc.body?.scrollHeight || 0, doc.documentElement?.scrollHeight || 0);
            if (height) frame.style.height = `${Math.min(height + 24, 20000)}px`;
        } catch (e) {
            frame.style.height = '460px';   // cross-origin for some reason
        }
    };
}

/* --- reading an event --- */

function openEventReader(detail) {
    const ev = detail.event;
    const modal = document.getElementById('event-modal');
    modal.querySelector('[data-event-title]').textContent = ev.title || 'Event';

    const fmt = (iso) => new Date(iso).toLocaleString(undefined, {
        weekday: 'short', month: 'short', day: 'numeric',
        hour: 'numeric', minute: '2-digit' });
    const when = ev.all_day
        ? `${new Date(ev.start).toLocaleDateString(undefined,
            { weekday: 'long', month: 'long', day: 'numeric' })} · all day`
        : `${fmt(ev.start)}${ev.end ? ` – ${new Date(ev.end).toLocaleTimeString(undefined,
            { hour: 'numeric', minute: '2-digit' })}` : ''}`;

    modal.querySelector('[data-event-meta]').innerHTML = `
    <div class="reader-line"><span class="reader-key">When</span>
      <span class="reader-from">${esc(when)}</span></div>
    <div class="reader-line"><span class="reader-key">Calendar</span>
      <span><span class="cal-dot" style="background:${esc(ev.color || '#888')}"></span>
      ${esc(ev.calendar || '')}${ev.source_label ? ` · ${esc(ev.source_label)}` : ''}</span></div>
    ${ev.location ? `<div class="reader-line"><span class="reader-key">Where</span>
      <span>${linkify(ev.location)}</span></div>` : ''}
    ${ev.organizer ? `<div class="reader-line"><span class="reader-key">Organizer</span>
      <span>${esc(ev.organizer)}</span></div>` : ''}`;

    const notes = ev.notes || '';
    // The notes are already linkified below, so repeating those URLs in a
    // "Links" list is pure noise. Only surface ones not visible in the body.
    const inNotes = new Set(findUrls(notes));
    const links = [...new Set([...findUrls(ev.location || ''),
                               ...(ev.url ? [ev.url] : [])])]
        .filter((u) => !inNotes.has(u));
    modal.querySelector('[data-event-body]').innerHTML =
        (notes ? linkify(notes) : '<em>(no description)</em>')
        + (links.length ? `<div class="event-links">
             <div class="section-label">Other links</div>
             ${links.map((u) => `<a href="${esc(u)}" target="_blank"
                 rel="noopener noreferrer">${esc(u)}</a>`).join('')}
           </div>` : '');

    // A join button only when something actually looks like a meeting link.
    const join = meetingUrl(notes, ev.location, ev.url, ev.title);
    modal.querySelector('[data-event-foot]').innerHTML =
        (join ? `<a class="join-btn" style="text-decoration:none;padding:6px 14px;
             border-radius:6px;font-size:0.82rem;margin-right:auto"
             href="${esc(join)}" target="_blank" rel="noopener noreferrer">
             Join meeting</a>` : '')
        + '<button data-act="close-modal">Close</button>';

    modal.classList.remove('hidden');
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

/* --- calendar sources --- */

async function openCalendarSources() {
    const modal = document.getElementById('calsource-modal');
    modal.querySelectorAll('input').forEach((i) => { i.value = ''; });
    const kindSel = modal.querySelector('[name=cs-kind]');
    if (kindSel) kindSel.value = 'caldav';
    syncCalendarFields();
    modal.classList.remove('hidden');

    const list = modal.querySelector('#calsource-list');
    const link = modal.querySelector('[name=cs-link]');
    list.innerHTML = '<p class="tile-placeholder">Loading…</p>';
    loadCalendarList();

    try {
        const { sources, mail_accounts } = await api('/api/calendar/sources');
        list.innerHTML = '<div class="section-label">Connected</div>'
            + sources.map((s) => `
          <div class="calsource-row">
            <span class="cal-dot" style="background:${esc(s.color || '#888')}"></span>
            <span class="calsource-name">${esc(s.label)}
              <span class="hint" style="display:inline">${esc(s.type)}</span></span>
            ${s.type === 'macos' ? ''
              : `<button data-remove-source="${esc(s.id)}">Remove</button>`}
          </div>`).join('');

        // Offer any IMAP mailbox whose password is already in the Keychain.
        link.innerHTML = '<option value="">Type it below</option>'
            + mail_accounts.map((a) => `
          <option value="${esc(a.id)}">Reuse ${esc(a.label)} (${esc(a.address)})</option>`
            ).join('');
        syncCalendarFields();
    } catch (e) {
        list.innerHTML = `<p class="tile-placeholder" style="color:#f87171">${esc(e.message)}</p>`;
    }
}

/* Lists every calendar Hub can actually see, per source, with a switch for
 * each. Without this, "my account is connected but its events aren't showing"
 * has no answer you can look at — the calendar could be off, empty for the
 * window, or its source could be erroring. */
async function loadCalendarList() {
    const box = document.getElementById('calsource-calendars');
    if (!box) return;
    box.innerHTML = '<p class="tile-placeholder">Checking…</p>';
    let data;
    try {
        data = await api('/api/calendar/calendars');
    } catch (e) {
        box.innerHTML = `<p class="tile-placeholder">Couldn't list calendars: ${
            esc(e.message)}</p>`;
        return;
    }

    const daysSel = document.getElementById('cs-days');
    if (daysSel) daysSel.value = String(data.days ?? 3);

    const bySource = new Map();
    data.calendars.forEach((c) => {
        if (!bySource.has(c.source)) bySource.set(c.source, []);
        bySource.get(c.source).push(c);
    });

    const errs = (data.errors || []).map((e) => `
      <p class="cal-src-error">⚠ ${esc(e.source)}: ${esc(e.error)}</p>`).join('');

    if (!bySource.size) {
        box.innerHTML = errs
            || '<p class="tile-placeholder">No calendars found in any source.</p>';
        return;
    }

    box.innerHTML = errs + [...bySource.entries()].map(([source, cals]) => `
      <div class="cal-src-group">
        <div class="cal-src-name">${esc(source)}</div>
        ${cals.map((c) => `
          <label class="cal-pick">
            <input type="checkbox" data-cal="${esc(c.title)}"
                   ${c.shown ? 'checked' : ''}>
            <span class="cal-dot" style="background:${esc(c.color)}"></span>
            <span>${esc(c.title)}</span>
          </label>`).join('')}
      </div>`).join('');
}

async function saveCalendarPrefs() {
    const box = document.getElementById('calsource-calendars');
    const daysSel = document.getElementById('cs-days');
    if (!box) return;
    // The stored list is of calendars to hide, so send the unticked ones.
    const exclude = [...box.querySelectorAll('[data-cal]')]
        .filter((i) => !i.checked)
        .map((i) => i.dataset.cal);
    try {
        await api('/api/calendar/prefs', {
            method: 'POST',
            body: JSON.stringify({
                exclude,
                days: daysSel ? Number(daysSel.value) : undefined,
            }),
        });
        refreshCalendarTile();
    } catch (e) {
        toast(e.message);
    }
}

function refreshCalendarTile() {
    const entry = registry.allMounted().find((m) => m.tile.type === 'calendar');
    if (entry) entry.module.refresh(entry.tile, entry.bodyEl, { force: true });
}


/* The calendar dialog serves two kinds of source; show only the fields the
 * chosen one needs. */
function syncCalendarFields() {
    const modal = document.getElementById('calsource-modal');
    if (!modal) return;
    const kind = modal.querySelector('[name=cs-kind]')?.value || 'caldav';
    modal.querySelectorAll('[data-cs="caldav"], [data-cs="ics"]').forEach((el) => {
        el.classList.toggle('hidden', el.dataset.cs !== kind);
    });
    // The typed username/password pair belongs to CalDAV, and only when the
    // password isn't being reused from a saved mailbox.
    const manual = kind === 'caldav'
        && !(modal.querySelector('[name=cs-link]')?.value);
    modal.querySelectorAll('[data-cs="manual"]').forEach((el) => {
        el.classList.toggle('hidden', !manual);
    });
}

async function saveCalendarSource() {
    const modal = document.getElementById('calsource-modal');
    const val = (n) => modal.querySelector(`[name=${n}]`).value.trim();
    const btn = document.getElementById('cs-save');

    const kind = val('cs-kind') || 'caldav';
    const url = kind === 'ics' ? val('cs-feed') : val('cs-url');
    if (!url) {
        return toast(kind === 'ics'
            ? 'Paste the published calendar link.'
            : 'Paste the CalDAV URL.');
    }

    btn.disabled = true;
    btn.textContent = 'Connecting…';
    try {
        const res = await api('/api/calendar/sources', {
            method: 'POST',
            body: JSON.stringify({
                label: val('cs-label'),
                type: kind,
                url,
                // A published feed is anonymous, so it carries no credentials.
                username: kind === 'ics' ? '' : val('cs-username'),
                password: kind === 'ics'
                    ? '' : modal.querySelector('[name=cs-password]').value,
                link_account: kind === 'ics' ? '' : val('cs-link'),
                color: val('cs-color'),
            }),
        });
        modal.querySelector('[name=cs-password]').value = '';
        modal.classList.add('hidden');
        refreshCalendarTile();
        toast(`${res.label} connected — ${res.detail}.`);
    } catch (e) {
        toast(e.message);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Connect';
    }
}

/* --- reading a deadline or reminder --- */

/* One reader and one form serve both tiles. They show the same kind of row and
 * differ only in which endpoint they talk to and whether repeats apply, so
 * `mode` carries that rather than duplicating the whole dialog. */

let dueContext = null;

function openDueReader(detail) {
    dueContext = detail;
    const row = detail.row;
    const modal = document.getElementById('dueread-modal');

    modal.querySelector('[data-dueread-title]').textContent = row.label;

    const date = row.date
        ? new Date(`${row.date}T00:00:00`).toLocaleDateString(undefined,
            { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' })
        : 'no date';
    const countdown = row.days === null || row.days === undefined
        ? 'unknown'
        : row.days < 0 ? `${Math.abs(row.days)} days overdue`
        : row.days === 0 ? 'today'
        : row.days === 1 ? 'tomorrow'
        : `in ${row.days} days`;

    const kindLabel = { item: detail.mode === 'reminders' ? 'Reminder' : 'Deadline',
                        cert: 'TLS certificate',
                        domain: 'Domain registration' }[row.kind] || row.kind;
    const repeats = row.recurrence_label
        ? `↻ Repeats ${row.recurrence_label}`
        : 'Doesn\'t repeat';
    const firstOn = row.recurrence_label && row.anchor
        ? ` · first on ${new Date(`${row.anchor}T00:00:00`).toLocaleDateString(
            undefined, { month: 'short', day: 'numeric', year: 'numeric' })}`
        : '';

    modal.querySelector('[data-dueread-meta]').innerHTML = `
    <div class="reader-line"><span class="reader-key">${
        row.recurrence_label ? 'Next' : 'When'}</span>
      <span class="reader-from">${esc(date)}</span></div>
    <div class="reader-line"><span class="reader-key">Due</span>
      <span class="due-countdown ${esc(row.urgency)}-text">${esc(countdown)}</span></div>
    ${row.source ? `<div class="reader-line"><span class="reader-key">Source</span>
      <span>${esc(row.source)}</span></div>` : ''}
    <div class="reader-line"><span class="reader-key">Type</span>
      <span>${esc(kindLabel)}</span></div>
    ${detail.mode === 'reminders' ? `<div class="reader-line">
      <span class="reader-key">Repeats</span>
      <span>${esc(repeats)}${esc(firstOn)}</span></div>` : ''}`;

    // The note is why this modal exists: one truncated line in the list, the
    // whole thing here.
    modal.querySelector('[data-dueread-body]').innerHTML = row.note
        ? linkify(row.note)
        : '<em>No note.</em>';

    modal.classList.remove('hidden');
}

async function forgetDue() {
    if (!dueContext) return;
    const { row, tileId, mode } = dueContext;
    const what = row.kind === 'item'
        ? (mode === 'reminders' ? 'this reminder' : 'this deadline')
        : `${row.key} (both its certificate and registration rows)`;
    if (!confirm(`Stop tracking ${what}?`)) return;
    try {
        const path = row.kind === 'item' ? 'items/remove' : 'domains/remove';
        const payload = row.kind === 'item' ? { label: row.key } : { domain: row.key };
        await api(`/api/${mode}/${path}`, {
            method: 'POST', body: JSON.stringify(payload) });
        document.getElementById('dueread-modal').classList.add('hidden');
        const entry = registry.getMounted(tileId);
        if (entry) entry.module.refresh(entry.tile, entry.bodyEl);
        toast('Stopped tracking.');
    } catch (e) {
        toast(e.message);
    }
}

/* --- adding a deadline or reminder --- */

let dueFormMode = 'deadlines';

function openDueForm(detail) {
    dueFormMode = detail.mode || 'deadlines';
    const modal = document.getElementById('due-modal');
    modal.dataset.tileId = detail.tileId || '';
    modal.querySelectorAll('input').forEach((i) => { i.value = ''; });
    modal.querySelector('[name=due-recurrence]').value = 'none';

    const isReminder = dueFormMode === 'reminders';
    modal.querySelector('[data-due-title]').textContent =
        isReminder ? '🔔 Add a reminder' : '⏳ Track a deadline';
    modal.querySelector('[data-due-datelabel]').textContent =
        isReminder ? 'First date' : 'Date';

    // Domains belong to deadlines; repeats belong to reminders.
    modal.querySelectorAll('[data-due]').forEach((el) => {
        el.classList.toggle('hidden', el.dataset.due !== dueFormMode);
    });
    modal.querySelector('[name=due-kind]').value = isReminder ? 'item' : 'domain';
    syncDueFields();

    modal.classList.remove('hidden');
    setTimeout(() => {
        const first = isReminder ? '[name=due-label]' : '[name=due-domain]';
        modal.querySelector(first)?.focus();
    }, 50);
}

function syncDueFields() {
    const modal = document.getElementById('due-modal');
    const kind = dueFormMode === 'reminders'
        ? 'item'
        : modal.querySelector('[name=due-kind]').value;
    modal.querySelectorAll('[data-kind]').forEach((el) => {
        el.classList.toggle('hidden', el.dataset.kind !== kind);
    });
    // The repeat picker only belongs to reminders, whatever the kind.
    modal.querySelectorAll('[data-due="reminders"]').forEach((el) => {
        el.classList.toggle('hidden', dueFormMode !== 'reminders');
    });
}

async function saveDue() {
    const modal = document.getElementById('due-modal');
    const val = (n) => modal.querySelector(`[name=${n}]`).value.trim();
    const btn = document.getElementById('due-save');
    const kind = dueFormMode === 'reminders' ? 'item' : val('due-kind');

    btn.disabled = true;
    try {
        if (kind === 'domain') {
            if (!val('due-domain')) return toast('Enter a domain.');
            await api('/api/deadlines/domains', {
                method: 'POST', body: JSON.stringify({ domain: val('due-domain') }) });
        } else {
            if (!val('due-label')) return toast('Give it a title.');
            if (!val('due-date')) return toast('Pick a date.');
            const payload = {
                label: val('due-label'), date: val('due-date'),
                note: val('due-note'), source: val('due-source'),
            };
            if (dueFormMode === 'reminders') payload.recurrence = val('due-recurrence');
            await api(`/api/${dueFormMode}/items`, {
                method: 'POST', body: JSON.stringify(payload) });
        }
        modal.classList.add('hidden');
        const entry = registry.allMounted().find((m) => m.tile.type === dueFormMode);
        if (entry) entry.module.refresh(entry.tile, entry.bodyEl);
        toast('Tracking it.');
    } catch (e) {
        toast(e.message);
    } finally {
        btn.disabled = false;
    }
}

/* --- connecting Shopify and GitHub --- */

function openShopifyForm() {
    const modal = document.getElementById('shopify-modal');
    modal.querySelectorAll('input').forEach((i) => { i.value = ''; });
    modal.querySelector('[name=sh-auth]').value = 'client_credentials';
    syncShopifyFields();
    modal.classList.remove('hidden');
    setTimeout(() => modal.querySelector('[name=sh-label]')?.focus(), 50);
}

function syncShopifyFields() {
    const modal = document.getElementById('shopify-modal');
    const mode = modal.querySelector('[name=sh-auth]').value;
    modal.querySelectorAll('[data-sh]').forEach((el) => {
        el.classList.toggle('hidden', el.dataset.sh !== mode);
    });
}

async function saveShopify() {
    const modal = document.getElementById('shopify-modal');
    const val = (n) => modal.querySelector(`[name=${n}]`).value.trim();
    const btn = document.getElementById('sh-save');
    const mode = val('sh-auth');
    if (!val('sh-shop')) return toast('Enter the store domain.');
    if (mode === 'client_credentials') {
        if (!val('sh-client-id')) return toast('Enter the Client ID.');
        if (!val('sh-client-secret')) return toast('Enter the Client Secret.');
    } else if (!val('sh-token')) {
        return toast('Paste the access token.');
    }

    btn.disabled = true;
    btn.textContent = 'Connecting…';
    try {
        await api('/api/shopify/stores', {
            method: 'POST',
            body: JSON.stringify({
                label: val('sh-label'), shop: val('sh-shop'), auth: mode,
                token: val('sh-token'),
                client_id: val('sh-client-id'),
                client_secret: val('sh-client-secret'),
            }),
        });
        // Clear the credential fields before the modal closes, so nothing
        // secret sits in a DOM node for the rest of the session.
        ['sh-token', 'sh-client-secret'].forEach((n) => {
            const f = modal.querySelector(`[name=${n}]`);
            if (f) f.value = '';
        });
        modal.classList.add('hidden');
        const entry = registry.allMounted().find((m) => m.tile.type === 'shopify');
        if (entry) entry.module.refresh(entry.tile, entry.bodyEl, { force: true });
        toast('Store connected.');
    } catch (e) {
        toast(e.message);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Connect';
    }
}

function openGithubForm() {
    const modal = document.getElementById('github-modal');
    modal.querySelector('[name=gh-token]').value = '';
    modal.classList.remove('hidden');
    setTimeout(() => modal.querySelector('[name=gh-token]')?.focus(), 50);
}

async function saveGithub() {
    const modal = document.getElementById('github-modal');
    const field = modal.querySelector('[name=gh-token]');
    const btn = document.getElementById('gh-save');
    if (!field.value.trim()) return toast('Paste a token.');

    btn.disabled = true;
    btn.textContent = 'Saving…';
    try {
        await api('/api/github/token', {
            method: 'POST', body: JSON.stringify({ token: field.value.trim() }),
        });
        field.value = '';
        modal.classList.add('hidden');
        const entry = registry.allMounted().find((m) => m.tile.type === 'github');
        if (entry) entry.module.refresh(entry.tile, entry.bodyEl, { force: true });
        toast('Token saved.');
    } catch (e) {
        toast(e.message);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Save token';
    }
}

/* --- renaming a tile --- */

/* Double-click a tile's name to rename it, the same gesture as the view tabs.
 * The listener is delegated from the grid because tiles re-render. */
function wireTileRename() {
    const grid = document.querySelector('.grid-stack');
    if (!grid) return;

    grid.addEventListener('dblclick', (ev) => {
        const name = ev.target.closest('.tile-name');
        if (!name || name.isContentEditable) return;
        const item = name.closest('.grid-stack-item');
        if (!item) return;
        ev.preventDefault();
        ev.stopPropagation();
        beginRename(item, name);
    });
}

function beginRename(item, name) {
    const id = item.dataset.tileId;
    const original = name.textContent.trim();

    name.contentEditable = 'true';
    name.spellcheck = false;
    name.classList.add('tile-name-editing');
    // The name lives inside the drag handle, so typing would otherwise start
    // a drag. Dragging resumes when the edit finishes.
    layout.setMovable(item, false);

    const sel = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(name);
    sel.removeAllRanges();
    sel.addRange(range);
    name.focus();

    let done = false;
    const finish = (commit) => {
        if (done) return;
        done = true;
        name.contentEditable = 'false';
        name.classList.remove('tile-name-editing');
        layout.setMovable(item, true);
        name.removeEventListener('keydown', onKey);
        name.removeEventListener('blur', onBlur);

        if (!commit) {
            name.textContent = original;
            return;
        }
        const typed = name.textContent.replace(/\s+/g, ' ').trim();
        registry.setCustomName(id, typed);
        // Empty means revert, so show whatever the tile is called now.
        const shown = registry.customName(id) || registry.defaultName(id);
        name.textContent = shown;
        toast(typed ? `Renamed to "${shown}".` : `Reset to "${shown}".`);
    };

    const onKey = (e) => {
        if (e.key === 'Enter') { e.preventDefault(); finish(true); }
        else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
    };
    const onBlur = () => finish(true);
    name.addEventListener('keydown', onKey);
    name.addEventListener('blur', onBlur);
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
    document.getElementById('reader-reply')?.addEventListener('click', () => readerAction('reply'));
    document.getElementById('reader-delete')?.addEventListener('click', () => readerAction('delete'));
    document.getElementById('reader-move')?.addEventListener('click', () => readerAction('move'));
    document.getElementById('cs-save')?.addEventListener('click', saveCalendarSource);
    document.getElementById('cs-kind')?.addEventListener('change', syncCalendarFields);
    document.getElementById('cs-days')?.addEventListener('change', saveCalendarPrefs);
    document.getElementById('calsource-calendars')
        ?.addEventListener('change', (ev) => {
            if (ev.target.matches('[data-cal]')) saveCalendarPrefs();
        });
    document.getElementById('cs-link')?.addEventListener('change', syncCalendarFields);
    document.getElementById('due-save')?.addEventListener('click', saveDue);
    document.getElementById('sh-save')?.addEventListener('click', saveShopify);
    document.getElementById('shopify-modal')
        ?.querySelector('[name=sh-auth]')
        ?.addEventListener('change', syncShopifyFields);
    document.getElementById('gh-save')?.addEventListener('click', saveGithub);
    document.getElementById('dueread-forget')?.addEventListener('click', forgetDue);
    document.getElementById('due-modal')
        ?.querySelector('[name=due-kind]')
        ?.addEventListener('change', syncDueFields);
    document.getElementById('calsource-modal')
        ?.querySelector('[name=cs-link]')
        ?.addEventListener('change', syncCalendarFields);
    document.getElementById('calsource-list')?.addEventListener('click', async (ev) => {
        const id = ev.target.closest('[data-remove-source]')?.dataset?.removeSource;
        if (!id) return;
        if (!confirm('Remove this calendar account from Hub?')) return;
        try {
            await api('/api/calendar/sources/remove', {
                method: 'POST', body: JSON.stringify({ id }) });
            await openCalendarSources();
            refreshCalendarTile();
            toast('Removed.');
        } catch (e) { toast(e.message); }
    });

    document.addEventListener('hub:toast', (ev) => toast(ev.detail.text));
    document.addEventListener('hub:move', (ev) => openMove(ev.detail));
    document.addEventListener('hub:read-due', (ev) => openDueReader(ev.detail));
    document.addEventListener('hub:add-due', (ev) => openDueForm(ev.detail));
    document.addEventListener('hub:connect-shopify', () => openShopifyForm());
    document.addEventListener('hub:connect-github', () => openGithubForm());
    wireTileRename();
    document.addEventListener('hub:add-calendar', () => openCalendarSources());
    document.addEventListener('hub:hidden-files',
        (ev) => openHiddenFiles(ev.detail.tileId));
    document.addEventListener('hub:compose', (ev) => openCompose(ev.detail));
    document.addEventListener('hub:read-mail', (ev) => openReader(ev.detail));
    document.addEventListener('hub:read-event', (ev) => openEventReader(ev.detail));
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
