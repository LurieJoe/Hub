/* Row rendering shared by the Deadlines and Reminders tiles.
 *
 * They look identical in the list and differ only in what they track and how
 * dates behave — deadlines go overdue and stay there, reminders roll to their
 * next occurrence — so the markup lives here once rather than in two copies
 * that drift apart.
 */

import { esc } from '../util.js';

export const ICON = { item: '🗓', cert: '🔒', domain: '🌐' };

export function countdown(row) {
    if (row.days === null || row.days === undefined) return '—';
    if (row.days < 0) return `${Math.abs(row.days)}d overdue`;
    if (row.days === 0) return 'today';
    if (row.days === 1) return 'tomorrow';
    if (row.days < 90) return `${row.days}d`;
    return `${Math.round(row.days / 30)}mo`;
}

export function longDate(iso) {
    if (!iso) return '';
    return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined,
        { year: 'numeric', month: 'short', day: 'numeric' });
}

/* Second line: "Source | Date", plus the note where the tile wants it.
 *
 * Source answers "who do I renew this with", which the title never does: a
 * certificate row and a registration row for one domain are renewed in
 * completely different places.
 *
 * Deadlines show the note inline — a renewal's note is usually a short "what
 * this costs" worth seeing at a glance. Reminders don't: a reminder's note
 * tends to be the detail you need only once you're acting on it, and inline it
 * crowds the row and gets truncated anyway. It's one click away in both. */
export function subLine(row, showNote = true) {
    const parts = [];
    if (row.source) parts.push(esc(row.source));
    if (row.date) parts.push(esc(longDate(row.date)));
    let line = parts.join(' <span class="rm-sep">|</span> ');
    if (showNote && row.note) line += `${line ? ' — ' : ''}${esc(row.note)}`;
    // With the note hidden there's nothing to say the row holds one, so mark
    // it — otherwise a note you wrote is a note you forget you wrote.
    if (!showNote && row.note) {
        line += `<span class="duerow-hasnote" title="Has a note — click to read">`
             + `···</span>`;
    }
    return line || '<span class="rm-sep">no date</span>';
}

export function rowHtml(row, index, showNote = true) {
    return `
    <div class="mail-item duerow mail-clickable duerow-${esc(row.urgency)}"
         data-kind="${esc(row.kind)}" data-key="${esc(row.key)}"
         data-open-due="${index}" title="Click to open">
      <div class="mail-row">
        <span class="mail-sender">${ICON[row.kind] || '•'} ${esc(row.label)}</span>
        <span class="mail-time duerow-days">${row.recurrence_label
            ? `<span class="recur-mark" title="Repeats ${esc(row.recurrence_label)}">↻</span> `
            : ''}${esc(countdown(row))}</span>
      </div>
      <div class="mail-subject">${subLine(row, showNote)}</div>
      <div class="mail-actions">
        <button data-act="forget" title="Stop tracking">✕</button>
      </div>
    </div>`;
}

export function renderRows(rows, { showNote = true } = {}) {
    // Not rows.map(rowHtml): map passes the array as a third argument, which
    // would land in showNote and read as truthy.
    return rows.map((row, i) => rowHtml(row, i, showNote)).join('');
}
