/* Shared helpers. Every tile builds markup through esc() — the one habit worth
 * enforcing, since daily-hub interpolated subject lines straight into innerHTML
 * in 91 places. */

export function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, (c) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
}

export async function api(path, options = {}) {
    const res = await fetch(path, {
        headers: { 'Content-Type': 'application/json' },
        ...options,
    });
    if (!res.ok) {
        let detail = `HTTP ${res.status}`;
        try {
            const body = await res.json();
            if (body && body.detail) detail = body.detail;
        } catch (e) { /* keep the status line */ }
        throw new Error(detail);
    }
    if (res.status === 204) return null;
    return res.json();
}

export function ago(iso) {
    if (!iso) return '';
    const then = new Date(iso).getTime();
    if (Number.isNaN(then)) return '';
    const mins = Math.round((Date.now() - then) / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins}m`;
    const hours = Math.round(mins / 60);
    if (hours < 24) return `${hours}h`;
    const days = Math.round(hours / 24);
    if (days < 7) return `${days}d`;
    return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

export function placeholder(text) {
    return `<p class="tile-placeholder">${esc(text)}</p>`;
}

export function errorBox(text) {
    // Connection failures can run to several lines of stack-ish detail. Show a
    // readable first line and keep the rest in the tooltip.
    const full = String(text ?? '');
    const short = full.length > 150 ? `${full.slice(0, 150)}…` : full;
    return `<p class="tile-placeholder" style="color:#f87171" title="${esc(full)}">`
        + `${esc(short)}</p>`;
}

export function spinner(text = 'Loading…') {
    return `<p class="tile-placeholder" style="animation:pulse 1.5s infinite">${esc(text)}</p>`;
}


/* --- links --- */

const URL_RE = /\b((?:https?:\/\/|www\.)[^\s<>"'`]+[^\s<>"'`.,;:!?)\]}])/gi;

// Hosts whose links are "join the meeting now" rather than "read more later".
const MEETING_HOSTS = [
    'zoom.us', 'teams.microsoft.com', 'teams.live.com', 'meet.google.com',
    'webex.com', 'gotomeeting.com', 'bluejeans.com', 'whereby.com',
    'chime.aws', 'meet.jit.si', 'ringcentral.com',
];

export function findUrls(text) {
    if (!text) return [];
    return [...String(text).matchAll(URL_RE)]
        .map((m) => (m[1].startsWith('www.') ? `https://${m[1]}` : m[1]));
}

export function meetingUrl(...texts) {
    for (const text of texts) {
        for (const url of findUrls(text)) {
            let host = '';
            try { host = new URL(url).hostname.toLowerCase(); } catch (e) { continue; }
            if (MEETING_HOSTS.some((h) => host === h || host.endsWith(`.${h}`))) {
                return url;
            }
        }
    }
    return '';
}

/** Escape first, then make URLs clickable — never the other way round. */
export function linkify(text) {
    return esc(text).replace(URL_RE, (match) => {
        const href = match.startsWith('www.') ? `https://${match}` : match;
        return `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(match)}</a>`;
    });
}

/** Quote an original message the way a mail client does. */
export function quoteReply(body, message) {
    const who = message?.sender || message?.sender_email || 'they';
    const addr = message?.sender_email && message.sender_email !== message.sender
        ? ` <${message.sender_email}>` : '';
    let when = '';
    if (message?.received) {
        const d = new Date(message.received);
        if (!Number.isNaN(d.getTime())) {
            when = d.toLocaleString(undefined, {
                weekday: 'short', year: 'numeric', month: 'short',
                day: 'numeric', hour: 'numeric', minute: '2-digit',
            });
        }
    }
    const attribution = when
        ? `On ${when}, ${who}${addr} wrote:`
        : `${who}${addr} wrote:`;
    const quoted = String(body || '')
        .replace(/\r\n/g, '\n')
        .trimEnd()
        .split('\n')
        .map((line) => (line ? `> ${line}` : '>'))
        .join('\n');
    return `\n\n${attribution}\n${quoted}\n`;
}
