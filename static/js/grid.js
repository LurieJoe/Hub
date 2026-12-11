/* Layout engine — ported from daily-hub's app.js.
 *
 * Kept because it encodes three bugs that were already paid for once:
 *
 *  1. Saving on GridStack's 'change' event created a feedback loop. GridStack
 *     auto-reflows on load, 'change' fires async, the nudged layout gets saved,
 *     and the next reload nudges again — tiles drifted down a row every refresh.
 *     Saves fire only on dragstop/resizestop, which are real user gestures.
 *
 *  2. A display:none widget keeps its node in GridStack's engine at its last
 *     cell. Hidden tiles therefore still occupied cells and shoved visible ones
 *     down on every view switch. Non-members must be fully detached with
 *     removeWidget(el, false) — which drops the engine node but keeps the DOM
 *     element — BEFORE members are re-attached, or a lingering node still
 *     collides with the tile being placed.
 *
 *  3. Animation has to stay off until after the initial restore, otherwise
 *     every page load visibly shuffles the tiles into place.
 *
 * What changed from daily-hub: tiles are no longer authored in index.html, so
 * "authored position" became "catalog default", and view membership is a tile
 * property rather than a data-workspace attribute baked into markup.
 */

export const LAYOUT_KEY = 'hub-layout-v1';
export const VIEW_KEY = 'hub-view-v1';
export const ASSIGN_KEY = 'hub-view-assign-v1';
export const PLACED_KEY = 'hub-placed-v1';

let grid = null;
let currentView = 'main';
let switching = false;
const defaultPos = Object.create(null);

export const views = ['main', 'comms', 'work'];

const layoutKey = (view) => `${LAYOUT_KEY}:${view}`;

export function getGrid() { return grid; }
export function getView() { return currentView; }

export function rememberDefault(id, pos) { defaultPos[id] = pos; }

function readJson(key, fallback) {
    try {
        const raw = localStorage.getItem(key);
        return raw ? JSON.parse(raw) : fallback;
    } catch (e) {
        console.warn('[layout] unreadable key', key, e);
        return fallback;
    }
}

function savedPositions(view) {
    const map = Object.create(null);
    const saved = readJson(layoutKey(view), []);
    if (Array.isArray(saved)) {
        saved.forEach((l) => { if (l && l.id) map[l.id] = l; });
    }
    return map;
}

/* Which views a tile belongs to. Defaults to 'main' until the user assigns it. */
export function tileViews(id) {
    const assigns = readJson(ASSIGN_KEY, {});
    const v = assigns[id];
    if (Array.isArray(v) && v.length) return v;
    return ['main'];
}

export function setTileViews(id, list) {
    const assigns = readJson(ASSIGN_KEY, {});
    assigns[id] = list.length ? list : ['main'];
    localStorage.setItem(ASSIGN_KEY, JSON.stringify(assigns));
    applyView(currentView);
}

/* Save on real gestures only — never on programmatic reflow. See note 1. */
function saveLayout() {
    if (switching || !grid) return;
    const layout = grid.getGridItems()
        .filter((el) => el.style.display !== 'none')
        .map((el) => ({
            id: el.getAttribute('gs-id'),
            x: parseInt(el.getAttribute('gs-x'), 10) || 0,
            y: parseInt(el.getAttribute('gs-y'), 10) || 0,
            w: parseInt(el.getAttribute('gs-w'), 10) || 2,
            h: parseInt(el.getAttribute('gs-h'), 10) || 2,
        }))
        .filter((l) => l.id);
    localStorage.setItem(layoutKey(currentView), JSON.stringify(layout));
}

export function applyView(view) {
    currentView = view;
    localStorage.setItem(VIEW_KEY, view);

    document.querySelectorAll('.ws-btn').forEach((btn) => {
        btn.classList.toggle('ws-active', btn.dataset.view === view);
    });
    if (!grid) return;

    const positions = savedPositions(view);
    const tiles = [...document.querySelectorAll('.grid-stack-item[data-tile-id]')];
    const isMember = (el) => tileViews(el.dataset.tileId).includes(view);

    grid.batchUpdate();

    // Pass 1 — detach non-members entirely. Must precede pass 2. See note 2.
    tiles.forEach((el) => {
        if (isMember(el)) return;
        if (el.gridstackNode) grid.removeWidget(el, false);
        el.style.display = 'none';
    });

    // Pass 2 — re-attach members at their saved cell, else their catalog default.
    tiles.forEach((el) => {
        if (!isMember(el)) return;
        const id = el.dataset.tileId;
        const p = positions[id] || defaultPos[id];
        if (p) {
            el.setAttribute('gs-x', p.x ?? 0);
            el.setAttribute('gs-y', Math.max(0, p.y ?? 0));
            el.setAttribute('gs-w', p.w || 2);
            el.setAttribute('gs-h', p.h || 2);
        }
        el.style.display = '';
        if (!el.gridstackNode) {
            grid.makeWidget(el);
        } else if (p) {
            grid.update(el, {
                x: p.x ?? 0, y: Math.max(0, p.y ?? 0),
                w: p.w || 2, h: p.h || 2,
                noMove: false, noResize: false,
            });
        }
    });

    grid.commit();
    document.dispatchEvent(new CustomEvent('hub:view', { detail: { view } }));
}

export function init() {
    grid = GridStack.init({
        column: 12,
        cellHeight: 92,
        margin: 8,
        float: false,
        animate: false,              // see note 3 — enabled after restore
        handle: '.drag-handle',
        resizable: { handles: 'e,se,s,sw,w' },
    }, '#tile-grid');

    grid.on('dragstop', saveLayout);
    grid.on('resizestop', saveLayout);

    currentView = localStorage.getItem(VIEW_KEY) || 'main';

    switching = true;
    applyView(currentView);
    switching = false;

    if (grid.setAnimation) grid.setAnimation(true);
    return grid;
}

export function removeTile(id) {
    const el = document.querySelector(`.grid-stack-item[data-tile-id="${CSS.escape(id)}"]`);
    if (!el || !grid) return;
    grid.removeWidget(el);
    const placed = readJson(PLACED_KEY, {});
    placed[id] = false;
    localStorage.setItem(PLACED_KEY, JSON.stringify(placed));
}

export function isPlaced(id) {
    const placed = readJson(PLACED_KEY, {});
    return placed[id] !== false;
}

export function markPlaced(id) {
    const placed = readJson(PLACED_KEY, {});
    placed[id] = true;
    localStorage.setItem(PLACED_KEY, JSON.stringify(placed));
}

export function resetLayout() {
    views.forEach((v) => localStorage.removeItem(layoutKey(v)));
    [VIEW_KEY, ASSIGN_KEY, PLACED_KEY].forEach((k) => localStorage.removeItem(k));
    location.reload();
}
