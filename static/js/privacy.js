/* Privacy mode — blank tile contents for screen sharing.
 *
 * Two independent switches:
 *   per-tile  — this tile is always hidden (a mailbox you never want on screen)
 *   global    — hide everything right now, for a demo
 *
 * Contents are removed from the render rather than blurred. A blur still shows
 * shapes and lengths, and anyone recording the screen can sharpen it; this way
 * there is nothing on screen to recover.
 *
 * Tile titles stay visible — you need to know which tile is which, and a title
 * is a label you chose, not the mail inside it.
 */

const GLOBAL_KEY = 'hub-privacy-global-v1';
const TILES_KEY = 'hub-privacy-tiles-v1';

function readTiles() {
    try {
        return JSON.parse(localStorage.getItem(TILES_KEY) || '{}');
    } catch (e) {
        return {};
    }
}

export function isGlobal() {
    return localStorage.getItem(GLOBAL_KEY) === '1';
}

export function setGlobal(on) {
    localStorage.setItem(GLOBAL_KEY, on ? '1' : '0');
    applyAll();
    document.dispatchEvent(new CustomEvent('hub:privacy', { detail: { global: on } }));
}

export function toggleGlobal() {
    setGlobal(!isGlobal());
    return isGlobal();
}

export function isTileHidden(id) {
    return readTiles()[id] === true;
}

export function toggleTile(id) {
    const tiles = readTiles();
    tiles[id] = !tiles[id];
    localStorage.setItem(TILES_KEY, JSON.stringify(tiles));
    applyAll();
    return tiles[id];
}

/** A tile is blanked if the global switch is on, or it's hidden on its own. */
export function isHidden(id) {
    return isGlobal() || isTileHidden(id);
}

export function applyAll() {
    const global = isGlobal();
    const tiles = readTiles();

    document.querySelectorAll('.grid-stack-item[data-tile-id]').forEach((el) => {
        const id = el.dataset.tileId;
        el.classList.toggle('tile-private', global || tiles[id] === true);
        // Show on the per-tile button whether this one is pinned hidden,
        // independently of the global switch.
        const btn = el.querySelector('[data-act="privacy"]');
        if (btn) {
            btn.textContent = tiles[id] === true ? '🙈' : '👁';
            btn.title = tiles[id] === true
                ? 'Always hide this tile (on)'
                : 'Always hide this tile (off)';
        }
    });

    const gbtn = document.getElementById('privacy-btn');
    if (gbtn) {
        gbtn.textContent = global ? '🙈 Privacy on' : '👁 Privacy';
        gbtn.classList.toggle('privacy-active', global);
    }
}
