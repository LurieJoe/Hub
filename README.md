# Hub

A tiled personal dashboard for macOS — several mailboxes, recent files, and
shortcuts in one window. Tiles drag, resize, close, and come
back from the **+ Add Tile** picker. Layout persists per view.

Successor to [daily-hub](https://github.com/LurieJoe/daily-hub), which only ran
on a Microsoft-managed Windows machine.

---

## Quick start

```bash
cd "~/Developer/My Apps/hub"
./setup.sh      # venv, dependencies, and optionally your first mailbox
./run.sh        # starts on http://127.0.0.1:5055
```

After pulling changes, use `./restart.sh` instead — it stops the old process,
starts the new one, and lists which API routes are live. This matters more than
it sounds: static files reload from disk on a browser refresh, so new buttons
appear right away, but new API routes only exist after Python restarts. A new
button returning **"Not Found"** always means the server is still the old one.

`setup.sh` is safe to re-run; it never overwrites an existing `accounts.json` or `.env`.

---

## What works, and what can't

| Tile | Status |
|---|---|
| **Mail — IMAP** | Works now. Any host that still speaks IMAP: IONOS, Fastmail, cPanel, Gmail with an app password. |
| **Mail — Microsoft personal** | Works with a free Azure app registration. Consumer accounts consent for themselves. |
| **Mail — Microsoft work tenant** | Probably. Mail scopes aren't admin-restricted by default, but a tenant that disables user consent will block it. Test before building on it. |
| **Recent Files** | Works now, via Spotlight. Local files only. Hide individual files, or exclude whole folders. |
| **Shortcuts** | Works now. Terminal is preloaded; **+** opens a native picker. |
| **AI Drafts** | Works wherever mail works. Drafts only — nothing sends itself. |

### Why there's no Teams tile

Worth recording so it doesn't get re-litigated: Microsoft Graph's chat endpoints
list delegated permissions for personal Microsoft accounts as **"Not supported"**
— the Teams APIs are work/school only. For work tenants, the chat scopes
(`Chat.Read`, `ChatMessage.Send`) are admin-restricted, with no alternative
delegated permission that avoids it. Even scopes documented as user-consentable
get blocked in tenants that restrict user consent, which most large enterprises do.

daily-hub got around this with `agency.exe`, Microsoft-internal tooling that rode
existing corporate auth. That isn't available outside Microsoft.

A launcher tile (deep links into Teams) was built and then removed — opening
Teams isn't worth a tile. If you ever administer a tenant, real chat becomes
possible *for that tenant only*, and a tile could be written against it then.


---

## Privacy mode

For when someone's looking at your screen.

- **Per tile** — the 👁 button on any tile keeps that tile blanked until you turn
  it back on. Good for a mailbox you never want on a shared screen.
- **Everything at once** — the **Privacy** button in the header, or **⇧⌘H**
  from anywhere. The shortcut is the point: it works mid-demo without hunting
  for a button.

Both survive a reload, and Hub tells you on startup if privacy was left on, so
you don't spend ten minutes wondering why every tile is empty.

Contents are removed from the page rather than blurred. A blur still leaks
shapes and line lengths, and a screen recording can be sharpened; this way
there's nothing on screen to recover. Tile titles stay visible — you need to
know which tile is which, and the title is a label you chose, not the mail
inside it.

---

## Reading mail

The tile lists recent mail, read and unread alike — unread in bold with a dot,
and the badge counting unread from the server rather than from the page shown.
(It used to fetch only unread, which meant a message vanished the moment you
opened it. That's a notifier, not an inbox.)

Click any message to read it. The reader shows From, To, and When, marks the
message read on open, and offers Reply, Move, and Delete. If the body contains a
meeting link — Zoom, Teams, Meet, Webex and the rest — a **Join meeting** button
appears in the footer.

### HTML mail

Most mail is HTML, and marketing mail is often *only* HTML — sometimes a single
image. Flattening that to text leaves a stray alt attribute and a number, so the
reader renders the real thing, with three precautions:

1. **Sanitized server-side** with nh3 (Rust's ammonia). Scripts, event handlers,
   iframes, forms, `javascript:` URLs, and unknown tags are removed; tables,
   inline styles, and links survive so the mail still looks like itself.
2. **Remote images are not loaded until you ask.** A unique image URL in a
   marketing email is a read receipt — it tells the sender when you opened it
   and roughly where you were. A banner says how many were held back, and
   **Show images** loads them. CSS `url()` is neutralized too, since a
   background image phones home exactly like an `<img>`.
3. **Rendered in a sandboxed iframe** with no `allow-scripts` and
   `referrerpolicy="no-referrer"`, so nothing in an email can execute even if it
   slipped past the sanitizer, and the sender's CSS can't leak out and restyle
   Hub.

Replies quote the plain-text part, never the markup.

**Reply** quotes the original properly: an `On <date>, <sender> wrote:`
attribution followed by the body prefixed with `> `, with the cursor at the top
so you type above the quote. To and Subject are prefilled and stay visible, so
you can correct them before sending.

---

## Mail folders

The 📁 button in a mail tile's header lists the account's folders; click one to
browse it, **← Inbox** to come back. Each message's 📁 button moves it, with a
folder picker.

IMAP operations target messages by **UID**, not sequence number — sequence
numbers renumber themselves whenever anything is expunged, so a move or delete
issued against a stale one hits the wrong message.

---

## Hiding recent files

Two controls, because they solve different problems:

- **✕** hides that one file.
- **🚫** excludes its whole folder, including files added there later. This is
  the one for a client project or anything personal.

The 🙈 button in the tile header lists everything you've hidden, with restore.
Both live in `accounts.json` rather than browser storage, so they're durable and
you can edit them by hand.

---

## AI replies

Each mailbox has a three-rung toggle in its tile header (🤖):

- **off** — no AI involvement. The default.
- **draft** — writes a draft and logs it. Nothing is queued.
- **approval** — writes a draft and queues it in the **AI Drafts** tile for you
  to edit and send.

There's deliberately **no auto-send rung**. The only path that sends an AI reply
requires a draft id you approved by clicking Send. Adding unattended replies
later should be a decision you make on purpose, not a flag already sitting there.

Drafting shells out to the `claude` CLI (set `AI_CMD` in `.env`), so there's no
API key and no per-message cost. If the command isn't on PATH, drafting stays
off and everything else works.

---

## Calendar

Merges every calendar you connect into one list, grouped by day, color-coded
per calendar. Shows all-day events, dims anything already finished, and
highlights what starts within the hour.

Click an event to open it: times, calendar, location, organizer, and the full
invite body with links made clickable. Where the invite contains a meeting link,
a **Join meeting** button appears in the footer, and the event shows a "join
link" hint in the tile so you can see at a glance which meetings you can jump
straight into.

Two kinds of source:

**The Mac's own calendars**, read through EventKit. No account, no API, nothing
leaves the machine. EventKit rather than scripting Calendar.app because
AppleScript is slow over a date range and expands recurring events badly — a
"today" view that silently drops your recurring standup is worse than no view.

Two one-time costs: `pyobjc-framework-EventKit` (installed by `setup.sh` on
macOS) and a permission prompt, attributed to whatever you launch Hub from,
usually Terminal. If denied, the tile says where to fix it: System Settings →
Privacy & Security → Calendars.

**Any CalDAV account** — IONOS webmail, Fastmail, Nextcloud, a self-hosted
server. The **+** button on the tile adds one. There's no IONOS-specific code:
IONOS publishes a *per-mailbox* CalDAV address you copy out of webmail rather
than one fixed server URL, so a pasted URL covers it and everything else too.

If the calendar belongs to a mailbox you've already added, pick it from the
password dropdown and Hub reuses the password already in your Keychain rather
than asking again. Recurring events are expanded by the server, which is far
more reliable than interpreting RRULE and EXDATE locally.

A source that fails doesn't hide the ones that work — each reports its own
status, and failures show as a warning line above the events. A source whose
calendars all fail to load reports the error rather than quietly showing zero
events, which would look identical to an empty day.

### Connecting a calendar

Calendars are added from the Calendar tile's own **+**, not from +Add Tile, and
they're independent of mail — adding a calendar never adds an inbox.

Three kinds of source:

- **macOS calendars** via EventKit, on by default. Anything in the Mac's
  Calendar app shows up, including accounts you've added in System Settings →
  Internet Accounts with Mail switched off.
- **CalDAV** — IONOS, Fastmail, Nextcloud, anything standard. Needs a URL and
  a password, which can be reused from a mailbox you've already added.
- **A published link** (.ics feed) — read-only, no password.

**Outlook.com and Microsoft 365 need the published link.** Microsoft retired
CalDAV and replaced it with Graph, which needs an Azure app registration, so
CalDAV simply won't connect. To publish: Outlook on the web → Settings →
Calendar → Shared calendars → *Publish a calendar* → pick the detail level →
Publish, then copy the **ICS** link. Publishing gives you two links and the
HTML one is a web page; Hub tells you if that's the one you pasted.

That link is anonymous — anyone holding it can read whatever detail level you
chose, with no sign-in. Pick the least detail that's useful. Unpublishing
revokes it and permanently invalidates the URL.

The alternative, if you'd rather not publish: add the account in System
Settings → Internet Accounts with only Calendars ticked. macOS holds the
credentials and Hub reads it through EventKit like any other Mac calendar.

A published feed hands over recurrence rules unexpanded, unlike CalDAV where
the server expands them. Hub expands them with `recurring-ical-events` rather
than interpreting RRULE itself — RRULE plus EXDATE plus moved instances plus
DST has too many ways to be quietly an hour off.

Adding the same feed twice is refused: it would show every event twice, which
reads as a bug in the calendar rather than a double-add. `webcal://` and
`https://` forms of one URL count as the same feed.

### Which calendars are showing

The Calendar tile's **+** lists every calendar Hub can see, grouped by source,
with a switch for each. Untick one to keep it out of the tile without
disconnecting its account.

This is what answers "the account is connected, so why aren't its events
there". A connected source and a visible event are not the same thing — the
calendar can be switched off here, its source can be erroring (shown in orange
in the same list), or there can simply be nothing in the window.

That window is the other half of it: the tile shows the **next 3 days** by
default, which is short enough that a calendar used for occasional appointments
looks empty. The day range sits above the list; 14 days suits a calendar you
check rather than live in.

Hiding is applied after each source's cache, so it takes effect immediately and
works the same for every source type. A source whose calendars are all hidden
reports "0 event(s), N hidden" rather than looking broken.

### Colors

Each calendar keeps its own color where the source publishes one (EventKit
always does; CalDAV servers often do). Where two calendars would collide — a
server color matching an assigned one, or the same scheme used in two accounts
— the later one moves to a free palette entry, because color-coding only works
if the colors differ. Calendars sharing a name across sources are qualified in
the legend, so "Mac · Lurie Labs" and "Lurie Labs (IONOS) · Lurie Labs" stay
distinguishable.

Adjust the span or hide a calendar via `calendar` in `accounts.json`:

```json
"calendar": {
  "days": 3,
  "sources": [
    { "id": "macos", "type": "macos", "label": "Mac" },
    { "id": "lurie-labs", "type": "caldav", "label": "Lurie Labs",
      "url": "https://…", "username": "you@example.com",
      "secret_ref": "lurie-labs" }
  ]
}
```

---

## Deadlines and renewals

Fixed dates that go overdue and stay overdue until you deal with them. Three
sources, one list sorted by what bites first:

- **Dates you type in** — an annual report, an insurance renewal, a filing fee.
- **TLS certificate expiry**, read straight off the live handshake.
- **Domain registration expiry** via RDAP.

RDAP rather than WHOIS: WHOIS is free text that differs per registrar and needs
a parser per format, while RDAP is the IETF replacement, returns typed JSON, and
needs no key. Dates from every source are normalized to your local timezone —
registries publish the same instant in different offsets, and taking the date off
whatever arrives makes two registrars disagree by a day about the same moment.

Rows are banded: overdue, within 14 days, within 45, and beyond. Anything that
couldn't be dated sorts last with a reason rather than pretending to be urgent.

Each row shows its title, then **Source | Date — Note** underneath. Source
answers "who do I renew this with", which the title never does: `lurielabs.com`
can have a Let's Encrypt certificate and an IONOS registration, renewed in
completely different places. It's filled in automatically where possible — read
off the certificate's issuer, or the registrar from RDAP — and typed in for
anything you add yourself.

Click a row to open it. The list truncates a long note to one line; the reader
shows the whole thing, along with the full date, the countdown, and where the
row came from.

**Retrying.** Certificates are checked on every load. Registration lookups are
cached for six hours, because a renewal date doesn't move — but a *failed*
lookup is only held for two minutes, so a timeout clears itself rather than
pinning the row to an error all day. A timed-out RDAP call is retried once
before it's reported at all. Pressing **↻** forces a fresh lookup of everything,
ignoring the cache entirely, which is usually why you're pressing it.

A domain that neither resolves nor appears in RDAP is reported as "no such
domain — check the spelling", since that combination is nearly always a typo
rather than two coincidental failures.

---

## Reminders

A separate tile, because deadlines and reminders behave differently in the one
way that matters. A deadline is a fixed date that goes overdue and stays there
until you deal with it. A reminder repeats and **rolls forward** to its next
occurrence once the day passes, so it never sits at "47 days overdue". A
certificate expiring is a deadline; invoicing on the 1st is a reminder.

Repeat options are weekly, monthly, every 3 months, and yearly. The date you
pick is the first occurrence — choose the 1st for a monthly reminder — and the
tile shows the next one with a ↻ beside the countdown.

Every occurrence is computed from that first date, never from the previous one.
That matters for month ends: a reminder set for the 31st lands on Feb 28 and
then returns to Mar 31, rather than drifting onto the 28th permanently. Feb 29
on a yearly repeat falls back to Feb 28 in common years and returns to the 29th
in leap years.

Rows show **Source | Date** and, unlike Deadlines, leave the note out of the
list — a reminder's note is often something you'd rather not have sitting on
screen (an invoice amount, a rate), and it's usually detail you only need once
you're acting on it. A row that has a note is marked with a faint `···`; click
to read it.



---

## Renaming tiles

Double-click a tile's name to rename it, the same gesture as the view tabs.
Enter or clicking away commits, Escape cancels, and clearing the field puts
back the name it started with.

Names are display only — nothing keys off them, so renaming a mail tile doesn't
touch the account behind it. They're stored per tile rather than per view: a
tile shown on three views is still one tile, and having it answer to three
different names would be worse than useless.

The name sits inside the header, which is also the drag handle, so dragging is
paused for that tile while you type and resumes when you finish.
---

## Ports

What's listening on this Mac, with a way to stop it. A dev server outliving the
terminal that started it is the usual reason you're here: something already
holds 5173, and finding out what means lsof plus kill plus remembering the
flags.

Each row shows the port, the process, and a hint for ports whose number gives
them away (5173 Vite, 3000 React, 8000 Django/FastAPI). A port bound to `*`
rather than localhost is flagged **reachable from the network** — usually a dev
server started with `--host`, which is worth knowing on shared wifi.

Stopping is deliberately narrow. Hub refuses ports at or below 1024, processes
owned by another user, and its own process — a kill button that can stop
anything on the machine is a worse tool than one that stops the dev server you
were looking for. What it will stop, it stops with SIGTERM first and only
escalates to SIGKILL if the process ignores that, so servers get the chance to
shut down cleanly.

The pid is re-read from lsof at the moment you click, not trusted from the
list. Pids get recycled, and a tile left open for an hour could otherwise aim a
kill at whatever process inherited the number since.

---

## Shopify orders

Recent orders from a connected store, newest first, with a count of what's paid
and still waiting to ship. Click an order to open it in the Shopify admin.

### What the tile shows

Orders still waiting to ship stay listed whatever their age — that's the
actionable part. Fulfilled orders drop off after 7 days, since a shipped order
stops being news.

Age is measured from when the order was **fulfilled**, not when it was placed.
An order from six weeks ago that shipped yesterday is recent activity and stays;
judging by order date would bury it.

Nothing disappears silently: a line at the top says how many are hidden, with a
**show** link that brings them back. The choice sticks per tile across reloads.

To change the 7 days, add `hide_fulfilled_after_days` to the store's entry in
`accounts.json`:

```json
{ "id": "your-store", "shop": "your-store.myshopify.com",
  "hide_fulfilled_after_days": 14 }
```

### Which credentials you'll have

Shopify changed this on January 1, 2026, and which path you're on depends
entirely on when the app was made:

- **App made in the Shopify admin before that date** — it has a permanent
  `shpat_` token you copy once. Settings → Apps and sales channels → Develop
  apps still shows it.
- **Any app made since** — created in the Dev Dashboard, and it shows no token
  at all. You get a **Client ID** and **Client Secret**, and those get exchanged
  for an access token that expires after 24 hours.

Hub handles both. Pick which one you have at the top of the connect dialog.

### Making the app (Dev Dashboard)

The Dev Dashboard is at **dev.shopify.com/dashboard** — a separate site from
your store admin. It isn't linked from the admin, which is the main reason it's
hard to find.

1. **Apps** in the left panel → **Create app** → **Start from Dev Dashboard**.
2. Name it, then **Create**.
3. On the **Versions** page, put `read_orders` in Scopes, fill the remaining
   fields, and **Release**. An app needs at least one released version before it
   can be installed anywhere — this step is easy to skip and nothing works
   without it.
4. Install it on your store.
5. **Settings** → the Credentials card → copy the **Client ID** and
   **Client Secret**.

You need the Organization administrator or App developer role to create apps.

### Protected customer data — the step that isn't scopes

Orders contain personal data, so Shopify gates them behind a second check that
is entirely separate from access scopes. An app with `read_orders` still gets a
403 on orders until this is granted, and the error talks about scopes, which
sends you to the wrong place.

In the Dev Dashboard: open the app → **Settings** → **Access requests** →
**Protected customer data access** → **Manage**. Tick the data you need, then
**Request access**. Custom apps are granted right away, with no review.

There are two levels. Level 1 is customer data excluding name, address, phone,
and email. Level 2 includes them, and each of those four fields is requested
individually. This tile shows the customer's name, so **Name** is the one it
needs — address, phone, and email aren't used, so there's no reason to ask for
them.

Without Name granted, orders still come through with totals and statuses; the
customer column just reads "Guest".

### About the 24-hour expiry

Nothing to do about it. Hub trades the Client ID and Secret for a token on first
use, keeps it in memory only, and fetches a new one when the old is within five
minutes of lapsing. The secret lives in your Keychain; the token is never
written to disk, because something that dies in a day isn't worth persisting.

Pressing ↻ re-fetches orders but deliberately keeps the token — a refresh means
"get the orders again", not "throw away a credential good for another 23
hours". Changing or removing the store's credentials does drop it.

`read_orders` reaches the last 60 days. Going further back needs
`read_all_orders`, which Shopify grants by request — not something a dashboard
of recent orders runs into.

---

## GitHub

Repos by most recently pushed, each with its language and what's open on it.
Click one to open it on GitHub.

**Connecting.** Use ⚙ and paste a personal access token. A fine-grained token
is the right choice: give it the repos you want visible and read-only
permissions for Metadata, Contents, Issues, and Pull requests. A classic token
with `repo` also works but grants write access Hub never uses.

**Expiry.** Set it deliberately. Fine-grained tokens cap at 366 days and the
picker defaults to 30, so accepting the default means re-issuing monthly.
Classic tokens have no expiration requirement.

Hub reads the expiry GitHub reports on every response and shows a warning in
the tile once the token is within 14 days of lapsing, so it doesn't just stop
working one morning. A token with no expiry reports nothing, and no warning
appears — which is the correct answer, not a missing one.

GitHub's repo payload counts issues and PRs together, so the PR count comes
from a single search across all the listed repos and gets subtracted out to
leave real issues. Search is rate-limited more tightly than the rest of the
API; if that call fails, the tile still lists repos and simply shows no PR
counts rather than failing whole.
---

## Views, and adding tiles

A **view** is a virtual desktop: its own set of tiles, its own saved layout. Hub
starts with Main, Comms, and Work, and you can add, rename, or delete your own.

- **+** beside the tabs makes a new view. It starts empty.
- **Double-click a tab** to rename it, or delete it from that dialog. Deleting a
  view never deletes tiles — they stay on whatever other views hold them.
- **+ Add Tile** offers whatever isn't on *the view you're looking at*, so an
  empty view offers everything.
- **✕** on a tile takes it off this view only.
- **⊞** on a tile ticks it onto several views at once — the same membership,
  edited in bulk.

This is what makes views work for demos: build a view with just the tiles you
want to show, switch to it, and your real board is untouched. Privacy mode
covers the other case — hiding a tile you're still using.

## Adding a mailbox

**+ Add Tile → New mail account…** does the whole thing: label, address, host,
password. The password goes straight into your login Keychain and the account id
is slugged from the label, so a label like "Joe's Lurie Labs" becomes the id
`joe-s-lurie-labs` rather than putting spaces and an apostrophe into URL paths.

The same dialog lists your existing mailboxes with **Remove**. Removing one stops
Hub reading it; the mailbox and the Keychain entry are untouched.

You can still edit `accounts.json` by hand — `accounts.example.json` shows every
field — but you no longer have to.

### Microsoft accounts (Graph)

1. Azure Portal → **App registrations** → **New registration**. Free.
2. Account type: *Personal Microsoft accounts only* for live.com/outlook.com;
   *Accounts in this organizational directory* for a work mailbox.
3. **Authentication** → Add a platform → **Mobile and desktop** → enable
   *Allow public client flows*. No secret, no redirect URI.
4. **API permissions** → Microsoft Graph → Delegated → add either
   `Mail.ReadWrite` + `Mail.Send` + `User.Read` (full), or `Mail.Read` +
   `User.Read` (read-only).
5. Copy the **Application (client) ID** — a GUID — into the Add-a-mailbox
   dialog. The company domain goes in **Tenant**, not here.
6. **Tenant**: `consumers` for a personal account; the company domain
   (`contoso.com`) or tenant GUID for work.
7. Open the new tile and sign in — Hub shows a code and a URL.

**On work tenants.** `Mail.ReadWrite` is a high-impact permission and is blocked
from end-user consent under Microsoft's recommended user-consent policy, so on a
tenant you don't administer it usually needs an admin to approve the app.
Registering the app itself is normally fine — by default every user in a tenant
can register applications — it's the consent step that stops you.

So pick **Read-only** in the dialog for a work mailbox. It asks for `Mail.Read`,
which is far more likely to pass on user consent alone, and the tile advertises
only what the token can actually do: you get the inbox and folder browsing, but
no send, move, mark-read, or delete, and no AI drafting. If even that is refused,
only the tenant's admin can grant it — that's a policy decision, not something to
code around.

---

## Project layout

```
hub/
├── main.py                 FastAPI app, SSE, macOS port cleanup
├── config.py               .env + accounts.json
├── credentials.py          Keychain lookup
├── setup.sh / run.sh / restart.sh
├── accounts.example.json
├── providers/
│   ├── base.py             provider interface
│   ├── macos_calendar.py   EventKit reader
│   ├── calendar_sources.py macOS + CalDAV + .ics feed sources, color assignment
│   ├── imap_provider.py    IMAP + SMTP, stdlib only
│   └── graph_provider.py   Microsoft Graph, device-code auth
├── agents/
│   ├── bus.py              SSE pub/sub  (ported from daily-hub)
│   ├── registry.py         tile catalog — instances, not singletons
│   ├── mail_agent.py       per-account poll loops
│   └── ai_drafts.py        draft queue + approval gate
├── routers/                tiles, mail, drafts, launcher, files,
│                           calendar, deadlines, reminders,
│                           ports, shopify, github
└── static/
    ├── style.css           ported from daily-hub (8 themes)
    ├── hub.css             Hub's own component layer
    ├── vendor/             GridStack, vendored so it works offline
    └── js/
        ├── grid.js         ported layout engine — see its header comment
        ├── registry.js     tile registry + default column flow
        ├── privacy.js      per-tile and global blanking
        ├── util.js
        └── tiles/          one module per tile type
```

## What came from daily-hub

`static/style.css` and the layout logic in `static/js/grid.js`. The grid code was
kept because it encodes three bugs that were already paid for once — layout drift
from saving on the wrong event, hidden tiles colliding with visible ones, and the
load-time shuffle. Its header comment explains each.

Everything else is new. daily-hub's backend was Outlook COM, `agency.exe`, and
Copilot CLI, none of which exist off a managed Windows box.
