/* Calendar tile — every configured source merged, colour-coded by calendar. */

import { api, esc, spinner, errorBox, placeholder, meetingUrl } from '../util.js';

function hasMeeting(ev) {
    return Boolean(meetingUrl(ev.notes, ev.location, ev.url, ev.title));
}

function dayLabel(iso) {
    const d = new Date(`${iso}T00:00:00`);
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const diff = Math.round((d - today) / 86400000);
    if (diff === 0) return 'Today';
    if (diff === 1) return 'Tomorrow';
    return d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
}

function clock(ev) {
    if (ev.all_day) return 'all day';
    const opts = { hour: 'numeric', minute: '2-digit' };
    const from = new Date(ev.start).toLocaleTimeString(undefined, opts).replace(':00', '');
    if (!ev.end) return from;
    const to = new Date(ev.end).toLocaleTimeString(undefined, opts).replace(':00', '');
    return `${from}–${to}`;
}

/** Minutes until it starts, or null once underway or further off than an hour. */
function startsIn(ev) {
    if (ev.all_day) return null;
    const mins = Math.round((new Date(ev.start) - Date.now()) / 60000);
    return mins > 0 && mins <= 60 ? mins : null;
}

export default {
    type: 'calendar',
    icon: '📅',

    header() {
        return `
      <button class="tile-btn" data-act="add-source" title="Add a calendar account">+</button>
      <button class="tile-btn" data-act="refresh" title="Refresh">↻</button>`;
    },

    async mount(tile, body) {
        body.innerHTML = spinner('Reading your calendars…');
        await this.refresh(tile, body);
        // "starts in 12 min" goes stale on its own, so repaint on a slow tick.
        clearInterval(tile._timer);
        tile._timer = setInterval(() => this.refresh(tile, body), 5 * 60 * 1000);
    },

    async refresh(tile, body, opts = {}) {
        let data;
        try {
            data = await api(`/api/calendar/events${opts.force ? '?refresh=true' : ''}`);
        } catch (e) {
            body.innerHTML = errorBox(e.message);
            return;
        }

        // A source that failed is reported without hiding the ones that worked.
        const broken = (data.sources || []).filter((s) => !s.ok);
        const warnings = broken.map((s) => `
      <div class="cal-warning" title="${esc(s.detail)}">
        ⚠ ${esc(s.label)}: ${esc(s.detail.slice(0, 90))}
      </div>`).join('');

        const legend = (data.legend || []).length > 1 ? `
      <div class="cal-legend">
        ${data.legend.map((l) => `
          <span class="cal-legend-item" title="${esc(l.source)}">
            <span class="cal-dot" style="background:${esc(l.color || '#888')}"></span>
            ${esc(l.display || l.calendar || l.source)}
          </span>`).join('')}
      </div>` : '';

        if (!data.events.length) {
            body.innerHTML = warnings + legend
                + placeholder(broken.length ? 'No events from the sources that worked.'
                                            : 'Nothing scheduled.');
            return;
        }

        const byDay = new Map();
        data.events.forEach((ev) => {
            if (!byDay.has(ev.day)) byDay.set(ev.day, []);
            byDay.get(ev.day).push(ev);
        });

        tile._events = data.events;
        body.innerHTML = warnings + legend + [...byDay.entries()].map(([day, events]) => `
      <div class="section-label">${esc(dayLabel(day))}</div>
      ${events.map((ev) => {
          const soon = startsIn(ev);
          const where = [ev.location, ev.calendar].filter(Boolean).join(' · ');
          return `
        <div class="mail-item cal-event mail-clickable${ev.past ? ' cal-past' : ''}"
             data-open-event="${esc(ev.start)}|${esc(ev.title)}" title="Click to open">
          <div class="mail-row">
            <span class="mail-sender">
              <span class="cal-dot" style="background:${esc(ev.color || '#888')}"></span>
              ${esc(ev.title)}
            </span>
            <span class="mail-time">${esc(clock(ev))}</span>
          </div>
          ${where || soon ? `
          <div class="mail-subject">
            ${soon ? `<span class="cal-soon">in ${soon} min</span> ` : ''}${esc(where)}
            ${hasMeeting(ev) ? '<span class="cal-join-hint">· join link</span>' : ''}
          </div>` : ''}
        </div>`;
      }).join('')}`).join('');
    },

    async action(tile, body, act, target) {
        // Bare click on an event row opens it.
        const key = target?.closest?.('[data-open-event]')?.dataset?.openEvent;
        if (key && !act) {
            const [start, ...rest] = key.split('|');
            const title = rest.join('|');
            const ev = (tile._events || []).find(
                (e) => e.start === start && e.title === title);
            if (ev) {
                return document.dispatchEvent(new CustomEvent('hub:read-event',
                    { detail: { event: ev } }));
            }
        }
        if (act === 'refresh') {
            body.innerHTML = spinner('Refreshing…');
            return this.refresh(tile, body, { force: true });
        }
        if (act === 'add-source') {
            return document.dispatchEvent(new CustomEvent('hub:add-calendar',
                { detail: { tileId: tile.instance_id } }));
        }
    },
};
