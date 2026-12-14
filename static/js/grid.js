/* Layout engine + views.
 *
 * Views are virtual desktops. Each one holds its own set of tiles and its own
 * saved positions; a tile can sit in several views or none. Adding a tile adds
 * it to the view you're looking at, and closing it removes it from that view
 * only — the same tile stays put everywhere else.
 *
 * (The first cut treated views as a property of each tile, with a global
 * "is this tile placed" flag. That made Add Tile useless on an empty tab: every
 * tile counted as placed because it was on Main, so the picker offered nothing.)
 *
 * Three fixes ported from daily-hub are preserved here, each paid for once:
 *
 *  1. Saving on GridStack's 'change' event created a feedback loop. GridStack
 *     auto-reflows on load, 'change' fires async, the nudged layout gets saved,
 *     and the next reload nudges again — tiles drifted down a row every refresh.
 *     Saves fire only on dragstop/resizestop, which are real user gestures.
 *
 *  2. A display:none widget keeps its node in GridStack's engine at its last
 *     cell, so hidden tiles still occupied cells and shoved visible ones down on
 *     every view switch. Non-members are fully detached with removeWidget(el,
 *     false) — which drops the engine node but keeps the DOM element — and that
 *     must happen BEFORE members are re-attached, or a lingering node still
 *     collides with the tile being placed.
 *
 *  3. Animation stays off until after the initial restore, otherwise every page
 *     load visibly shuffles the tiles into place.
 *
 *  4. Saving only on dragstop/resizestop (fix 1) meant adding or closing a tile
 *     never persisted. A tile you added had no saved cell, so the next load
 *     fell through to GridStack's own placement. attach/detach save explicitly.
 *     These are user gestures like a drag, so they don't reopen the feedback
 *     loop fix 1 closed, which came from GridStack's own async reflow events.
 *
 *  5. Pass 2 restored tiles in DOM order, which is mount order: mail accounts
 *     first, notes last. With float:false each tile is placed against the board
 *     as it stands at that instant, not the finished layout, so a tile whose
 *     cell was still empty got pulled upward into it and the tile that owned
 *     that cell was pushed down. Two tiles in one column swapped on every
 *     reload, and re-dragging them saved a layout that restored the same way.
 *     Placement now runs in board order — by target row, then column — so
 *     every cell above a tile is already occupied before it is placed.
 *     Sorting alone wasn't enough: updating a tile that still had a live node
 *     re-compacted the whole board each time. Members are detached first, so
 *     each one is a fresh insert and the result depends only on the layout.
 */

const LAYOUT_KEY = 'hub-layout-v2';
const VIEW_KEY = 'hub-view-v2';
const VIEWS_KEY = 'hub-views-v2';
const MEMBERS_KEY = 'hub-members-v2';

const DEFAULT_VIEWS = [
    { id: 'main', name: 'Main' },
    { id: 'comms', name: 'Comms' },
    { id: 'work', name: 'Work' },
];

let grid = null;
let currentView = 'main';
let switching = false;
const defaultPos = Object.create(null);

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

/* --- views --- */

export function listViews() {
    const v = readJson(VIEWS_KEY, null);
    if (Array.isArray(v) && v.length) return v;
    localStorage.setItem(VIEWS_KEY, JSON.stringify(DEFAULT_VIEWS));
    return [...DEFAULT_VIEWS];
}

function writeViews(views) {
    localStorage.setItem(VIEWS_KEY, JSON.stringify(views));
}

function slug(name) {
    const base = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
    return base || `view-${Date.now().toString(36)}`;
}

export function addView(name) {
    const views = listViews();
    let id = slug(name);
    let n = 2;
    while (views.some((v) => v.id === id)) id = `${slug(name)}-${n++}`;
    views.push({ id, name: name.trim() || id });
    writeViews(views);
    return id;
}

export function renameView(id, name) {
    const views = listViews();
    const v = views.find((x) => x.id === id);
    if (!v) return false;
    v.name = name.trim() || v.name;
    writeViews(views);
    return true;
}

export function deleteView(id) {
    let views = listViews();
    if (views.length <= 1) return false;          // never leave zero views
    views = views.filter((v) => v.id !== id);
    writeViews(views);

    const members = readJson(MEMBERS_KEY, {});
    delete members[id];
    localStorage.setItem(MEMBERS_KEY, JSON.stringify(members));
    localStorage.removeItem(layoutKey(id));

    if (currentView === id) currentView = views[0].id;
    return true;
}

/* --- membership --- */

function readMembers() {
    return readJson(MEMBERS_KEY, {});
}

function writeMembers(m) {
    localStorage.setItem(MEMBERS_KEY, JSON.stringify(m));
}

/** Seed the first view with everything, so a fresh install isn't a blank board. */
export function seedMembers(tileIds) {
    const members = readMembers();
    if (Object.keys(members).length) return;
    const first = listViews()[0].id;
    members[first] = [...tileIds];
    writeMembers(members);
}

export function viewMembers(view = currentView) {
    const m = readMembers();
    return Array.isArray(m[view]) ? m[view] : [];
}

export function isInView(tileId, view = currentView) {
    return viewMembers(view).includes(tileId);
}

export function addToView(tileId, view = currentView) {
    const m = readMembers();
    const list = Array.isArray(m[view]) ? m[view] : [];
    if (!list.includes(tileId)) list.push(tileId);
    m[view] = list;
    writeMembers(m);
}

export function removeFromView(tileId, view = currentView) {
    const m = readMembers();
    m[view] = (Array.isArray(m[view]) ? m[view] : []).filter((id) => id !== tileId);
    writeMembers(m);
}

/** Drop a tile from every view — used when its account is deleted. */
export function forgetTile(tileId) {
    const m = readMembers();
    Object.keys(m).forEach((v) => {
        m[v] = (m[v] || []).filter((id) => id !== tileId);
    });
    writeMembers(m);
}

/* --- layout --- */

function savedPositions(view) {
    const map = Object.create(null);
    const saved = readJson(layoutKey(view), []);
    if (Array.isArray(saved)) saved.forEach((l) => { if (l && l.id) map[l.id] = l; });
    return map;
}

/* A tile with nothing saved and nothing remembered goes below everything that
 * does have a position, rather than wherever GridStack finds a gap — a gap is
 * usually a cell another tile is about to claim. */
function nextFreeRow(positions, members) {
    let bottom = 0;
    members.forEach((id) => {
        const p = positions[id] || defaultPos[id];
        if (p) bottom = Math.max(bottom, (p.y ?? 0) + (p.h || 2));
    });
    return { x: 0, y: bottom, w: 3, h: 3 };
}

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
    const members = viewMembers(view);
    const tiles = [...document.querySelectorAll('.grid-stack-item[data-tile-id]')];

    grid.batchUpdate();

    // Pass 1 — clear the engine completely: hide non-members, and detach
    // members too (note 5). Updating a live node re-compacts the board against
    // whatever is on it at that instant, so each update fights the one before.
    // Starting empty makes placement depend only on the saved layout.
    tiles.forEach((el) => {
        if (el.gridstackNode) grid.removeWidget(el, false);
        if (!members.includes(el.dataset.tileId)) el.style.display = 'none';
    });

    // Pass 2 — re-attach members at their saved cell, else their catalog
    // default. Order matters: see note 5. Top-to-bottom, left-to-right, by the
    // cell each tile is headed for — not the order they happen to sit in the
    // DOM.
    const placeable = tiles
        .filter((el) => members.includes(el.dataset.tileId))
        .map((el) => {
            const id = el.dataset.tileId;
            return { el, id,
                     p: positions[id] || defaultPos[id]
                        || nextFreeRow(positions, members) };
        })
        .sort((a, b) => ((a.p.y ?? 0) - (b.p.y ?? 0))
                     || ((a.p.x ?? 0) - (b.p.x ?? 0)));

    placeable.forEach(({ el, p }) => {
        el.setAttribute('gs-x', p.x ?? 0);
        el.setAttribute('gs-y', Math.max(0, p.y ?? 0));
        el.setAttribute('gs-w', p.w || 2);
        el.setAttribute('gs-h', p.h || 2);
        el.style.display = '';
        // Every member was detached above, so this is always a fresh insert
        // into a board that already holds everything above and left of it.
        grid.makeWidget(el);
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
        animate: false,               // note 3 — enabled after restore
        handle: '.drag-handle',
        resizable: { handles: 'e,se,s,sw,w' },
    }, '#tile-grid');

    grid.on('dragstop', saveLayout);
    grid.on('resizestop', saveLayout);

    const stored = localStorage.getItem(VIEW_KEY);
    currentView = listViews().some((v) => v.id === stored) ? stored : listViews()[0].id;

    switching = true;
    applyView(currentView);
    switching = false;

    if (grid.setAnimation) grid.setAnimation(true);
    return grid;
}

/** Put a tile on the current view's board at the next free slot. */
export function attach(el) {
    if (grid && !el.gridstackNode) {
        grid.makeWidget(el);
        // Record where it landed, or the next load places it from scratch.
        saveLayout();
    }
}

/** Pause dragging for one tile — used while its title is being edited, since
 *  the title sits inside the drag handle. */
export function setMovable(el, on) {
    if (grid && el.gridstackNode) grid.movable(el, on);
}

export function detach(el) {
    if (grid && el.gridstackNode) {
        grid.removeWidget(el, false);
        saveLayout();
    }
    el.style.display = 'none';
}

export function resetLayout() {
    listViews().forEach((v) => localStorage.removeItem(layoutKey(v.id)));
    [VIEW_KEY, VIEWS_KEY, MEMBERS_KEY].forEach((k) => localStorage.removeItem(k));
    location.reload();
}
