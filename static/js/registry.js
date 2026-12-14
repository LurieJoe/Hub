/* Front-end tile registry.
 *
 * daily-hub mapped tile ids to behavior with a literal object and a chain of
 * if-branches, which meant one tile per type. Here a tile type is a module and
 * a tile is an instance of one, so five mailboxes are five instances of the
 * same module with different config. */

import { esc } from './util.js';
import * as layout from './grid.js';
import * as privacy from './privacy.js';

import mail from './tiles/mail.js';
import shortcuts from './tiles/shortcuts.js';
import files from './tiles/files.js';
import drafts from './tiles/drafts.js';
import calendar from './tiles/calendar.js';
import deadlines from './tiles/deadlines.js';
import ports from './tiles/ports.js';
import shopify from './tiles/shopify.js';
import github from './tiles/github.js';
import reminders from './tiles/reminders.js';
import notes from './tiles/notes.js';

const TYPES = Object.fromEntries(
    [mail, shortcuts, files, drafts, notes, calendar, deadlines, reminders, ports, shopify, github]
        .map((m) => [m.type, m]),
);

/** instance_id -> {tile, module, bodyEl} */
const mounted = new Map();

/* Default placement. Without this every tile defaulted to x:0,y:0 and the board
 * stacked into a single column on a fresh profile. Flow them across the 12
 * columns instead, wrapping to a new row when the next tile won't fit. */
const COLUMNS = 12;
let cursorX = 0;
let cursorY = 0;
let rowHeight = 0;

export function resetFlow() {
    cursorX = 0;
    cursorY = 0;
    rowHeight = 0;
}

function nextSlot(w, h) {
    if (cursorX + w > COLUMNS) {
        cursorX = 0;
        cursorY += rowHeight;
        rowHeight = 0;
    }
    const slot = { x: cursorX, y: cursorY, w, h };
    cursorX += w;
    rowHeight = Math.max(rowHeight, h);
    return slot;
}

export function moduleFor(type) { return TYPES[type]; }
export function getMounted(id) { return mounted.get(id); }
export function allMounted() { return [...mounted.values()]; }
export function unmount(id) { mounted.delete(id); }

/* The control strip, in one place. It used to be written out twice. */
function controlsHtml(tile, mod) {
    return `
    ${mod.header ? mod.header(tile) : ''}
    <button class="tile-btn" data-act="privacy" title="Always hide this tile">👁</button>
    <button class="tile-btn" data-act="assign" title="Which views show this tile">⊞</button>
    <button class="tile-btn" data-act="close" title="Remove tile">✕</button>`;
}

/* Custom tile names.
 *
 * Display only — nothing keys off the label, so renaming a mail tile doesn't
 * touch the account behind it. Kept per tile instance and global rather than
 * per view: one tile shown on three views is still the same tile, and having
 * it answer to three different names would be worse than useless.
 */
const TITLES_KEY = 'hub-titles-v2';

function readTitles() {
    try {
        return JSON.parse(localStorage.getItem(TITLES_KEY) || '{}');
    } catch { return {}; }
}

export function customName(id) {
    const name = readTitles()[id];
    return typeof name === 'string' && name.trim() ? name : null;
}

export function setCustomName(id, name) {
    const titles = readTitles();
    // An empty name means "give me the original back", not "call it nothing".
    if (name && name.trim()) titles[id] = name.trim();
    else delete titles[id];
    try {
        localStorage.setItem(TITLES_KEY, JSON.stringify(titles));
    } catch { /* private window — the rename just won't persist */ }
}

/** The name a tile was born with, whatever it's called now. */
export function defaultName(id) {
    const entry = mounted.get(id);
    return entry ? entry.tile.label : id;
}

function shell(tile, mod) {
    const accent = tile.config.accent
        ? ` style="border-top:2px solid ${esc(tile.config.accent)}"` : '';
    return `
    <div class="grid-stack-item-content tile"${accent}>
      <div class="tile-header drag-handle">
        <span class="tile-title">
          ${esc(mod.icon || '▣')}
          <span class="tile-name" data-name
                title="Double-click to rename">${
            esc(customName(tile.instance_id) || tile.label)}</span>
          <span class="tile-badge"></span>
        </span>
        <span class="tile-controls" data-controls>${controlsHtml(tile, mod)}</span>
      </div>
      <div class="tile-body" data-body></div>
    </div>`;
}

export function createTile(tile) {
    const mod = TYPES[tile.type];
    if (!mod) {
        console.warn('[registry] unknown tile type', tile.type);
        return null;
    }

    const d = tile.default || {};
    const slot = nextSlot(d.w || 3, d.h || 3);

    const el = document.createElement('div');
    el.className = 'grid-stack-item';
    el.dataset.tileId = tile.instance_id;
    el.setAttribute('gs-id', tile.instance_id);
    el.setAttribute('gs-x', slot.x);
    el.setAttribute('gs-y', slot.y);
    el.setAttribute('gs-w', slot.w);
    el.setAttribute('gs-h', slot.h);
    el.setAttribute('gs-min-w', 2);
    el.setAttribute('gs-min-h', 2);
    el.innerHTML = shell(tile, mod);

    document.getElementById('tile-grid').appendChild(el);
    layout.rememberDefault(tile.instance_id, slot);

    const bodyEl = el.querySelector('[data-body]');
    mounted.set(tile.instance_id, { tile, module: mod, bodyEl, el });

    // One delegated listener per tile rather than per row — the row markup is
    // replaced on every refresh, so per-row listeners would leak.
    el.addEventListener('click', async (ev) => {
        const btn = ev.target.closest('[data-act]');
        const act = btn ? btn.dataset.act : null;

        if (!act) {
            // A bare click on a clickable row means "open it" — a file path, a
            // mail folder, whatever the tile marked up as selectable.
            const row = ev.target.closest(
                '[data-path], [data-folder], [data-open], [data-open-event],'
                + ' [data-open-due]');
            if (row && mod.action) {
                el.classList.add('tile-busy');
                try {
                    await mod.action(tile, bodyEl, '', ev.target);
                } catch (e) {
                    toast(e.message);
                } finally {
                    el.classList.remove('tile-busy');
                }
            }
            return;
        }
        ev.stopPropagation();

        if (act === 'assign') return openAssign(tile);
        if (act === 'close') {
            // Removes the tile from THIS view only; other views keep it.
            layout.removeFromView(tile.instance_id);
            layout.detach(el);
            return toast(`Removed "${tile.label}" from this view.`);
        }
        if (act === 'privacy') {
            const now = privacy.toggleTile(tile.instance_id);
            return toast(now
                ? `"${tile.label}" stays hidden until you turn it back on.`
                : `"${tile.label}" is visible again.`);
        }

        if (!mod.action) return;

        // Every tile action that reaches the network needs to say so. Without
        // this, a click on ← Inbox or ✓ left the old content sitting there
        // while IMAP reconnected — indistinguishable from a dead button. It
        // also blocks a second click landing on a row that's about to change.
        el.classList.add('tile-busy');
        try {
            await mod.action(tile, bodyEl, act, ev.target);
        } catch (e) {
            toast(e.message);
        } finally {
            el.classList.remove('tile-busy');
        }
    });

    return el;
}

function toast(text) {
    document.dispatchEvent(new CustomEvent('hub:toast', { detail: { text } }));
}


/* Which views show this tile. Edits the same per-view membership that Add Tile
 * and ✕ use — it's just the quick way to set several at once. */
function openAssign(tile) {
    const modal = document.getElementById('assign-modal');
    const current = layout.getView();
    const rows = layout.listViews().map((v) => {
        const on = layout.isInView(tile.instance_id, v.id);
        return `
      <label class="assign-row">
        <input type="checkbox" value="${esc(v.id)}" ${on ? 'checked' : ''}>
        <span class="assign-name">${esc(v.name)}</span>
        ${v.id === current ? '<span class="assign-current">viewing</span>' : ''}
      </label>`;
    }).join('');

    modal.querySelector('[data-assign-title]').textContent = `Show "${tile.label}" on`;
    modal.querySelector('[data-assign-body]').innerHTML = rows;
    modal.dataset.tileId = tile.instance_id;
    modal.classList.remove('hidden');
}

export async function mountAll(tiles) {
    resetFlow();
    // Every tile gets a DOM node; the view decides which are attached to the
    // grid. That way switching views never has to build markup.
    layout.seedMembers(tiles.map((t) => t.instance_id));
    for (const tile of tiles) createTile(tile);
    layout.init();
    privacy.applyAll();

    // Mount bodies after the grid exists, so a slow tile can't hold up layout.
    for (const entry of mounted.values()) {
        entry.module.mount(entry.tile, entry.bodyEl).catch((e) => {
            entry.bodyEl.innerHTML =
                `<p class="tile-placeholder" style="color:#f87171">${esc(e.message)}</p>`;
        });
    }
}

export function rerenderHeader(instanceId) {
    const entry = mounted.get(instanceId);
    if (!entry) return;
    const controls = entry.el.querySelector('[data-controls]');
    if (!controls) return;
    controls.innerHTML = controlsHtml(entry.tile, entry.module);
    privacy.applyAll();
}
