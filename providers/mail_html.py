"""Turn an email into something safe to show.

Email is mostly HTML, and a lot of it — marketing mail especially — is *only*
HTML, sometimes only a single image. Flattening that to text leaves you with a
stray alt attribute and a number, which is worse than useless.

So the reader renders the real HTML, with three precautions:

  1. The markup is sanitized here, server-side, with nh3 (Rust's ammonia):
     scripts, event handlers, iframes, forms and unknown tags go.
  2. Remote images are not loaded until you ask. Every mail client does this,
     because a unique image URL in a marketing email is a read receipt — it
     tells the sender when you opened it and roughly where you were.
  3. The result is rendered in a sandboxed iframe with no script permission and
     no same-origin access, so even if something slipped past the sanitizer it
     can't reach Hub or the rest of the page.
"""

import logging
import re

logger = logging.getLogger("hub")

try:
    import nh3
    NH3_AVAILABLE = True
except Exception:                                   # pragma: no cover
    NH3_AVAILABLE = False

# Enough to render ordinary mail, including the table layouts marketing uses.
ALLOWED_TAGS = {
    "a", "abbr", "b", "blockquote", "br", "caption", "center", "code", "col",
    "colgroup", "dd", "div", "dl", "dt", "em", "figcaption", "figure", "font",
    "h1", "h2", "h3", "h4", "h5", "h6", "hr", "i", "img", "li", "ol", "p",
    "pre", "q", "s", "small", "span", "strike", "strong", "sub", "sup",
    "table", "tbody", "td", "tfoot", "th", "thead", "tr", "u", "ul",
}

ALLOWED_ATTRS = {
    "*": {"style", "class", "align", "valign", "dir", "title"},
    # No "rel" here: link_rel below manages it, and nh3 refuses both.
    "a": {"href", "target", "name"},
    "img": {"src", "alt", "width", "height", "border"},
    "table": {"width", "height", "cellpadding", "cellspacing", "border", "bgcolor"},
    "td": {"width", "height", "colspan", "rowspan", "bgcolor"},
    "th": {"width", "height", "colspan", "rowspan", "bgcolor"},
    "tr": {"bgcolor"},
    "div": {"bgcolor"},
    "font": {"color", "face", "size"},
    "col": {"width", "span"},
    "colgroup": {"width", "span"},
}

# Only these schemes may appear in a link. No javascript:, no data: documents.
ALLOWED_SCHEMES = {"http", "https", "mailto", "tel"}

_IMG_SRC = re.compile(r'(<img\b[^>]*?)\ssrc="([^"]*)"', re.I | re.S)
_BG_ATTR = re.compile(r'\sbackground="[^"]*"', re.I)
# style="...url(https://track...)..." fetches just like an <img> does, so it is
# a read receipt by another name. Neutralize the url() but keep the rest of the
# declaration so layout survives.
_STYLE_ATTR = re.compile(r'style="([^"]*)"', re.I)
_CSS_URL = re.compile(r'url\s*\(\s*[^)]*\)', re.I)


def sanitize(html: str) -> tuple[str, int]:
    """Return (safe html with remote images disarmed, number disarmed)."""
    if not html:
        return "", 0
    if not NH3_AVAILABLE:
        # Without a sanitizer, showing the HTML would be reckless. Say so
        # rather than rendering it or silently falling back to nothing.
        return ("<p><em>HTML can't be shown: the nh3 sanitizer isn't installed. "
                "Run ./setup.sh again.</em></p>", 0)

    clean = nh3.clean(
        html,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRS,
        url_schemes=ALLOWED_SCHEMES,
        link_rel="noopener noreferrer",
    )

    # CSS images are another way to phone home; drop them.
    clean = _BG_ATTR.sub("", clean)

    css_blocked = 0

    def strip_css_url(match: re.Match) -> str:
        nonlocal css_blocked
        value = match.group(1)
        if not _CSS_URL.search(value):
            return match.group(0)
        css_blocked += 1
        return f'style="{_CSS_URL.sub("none", value)}"'

    clean = _STYLE_ATTR.sub(strip_css_url, clean)

    # Park remote image URLs where the browser won't fetch them. The reader
    # puts them back when you press Show images.
    blocked = 0

    def disarm(match: re.Match) -> str:
        nonlocal blocked
        prefix, src = match.group(1), match.group(2)
        if src.lower().startswith(("http://", "https://", "//")):
            blocked += 1
            return f'{prefix} data-hub-src="{src}"'
        if src.lower().startswith("cid:"):
            # Inline attachment parts aren't served, so there's nothing to show.
            return f'{prefix} alt="(embedded image)"'
        return match.group(0)

    clean = _IMG_SRC.sub(disarm, clean)
    return clean, blocked + css_blocked


def from_message(msg) -> dict:
    """Pull both representations out of a parsed email.

    Returns {"text", "html", "blocked_images"}. Marketing mail often carries a
    token text/plain part alongside the real HTML, so both are kept and the
    reader prefers HTML when there is any.
    """
    text_part = ""
    html_part = ""

    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            if "attachment" in str(part.get("Content-Disposition") or "").lower():
                continue
            ctype = part.get_content_type()
            if ctype not in ("text/plain", "text/html"):
                continue
            try:
                payload = part.get_payload(decode=True) or b""
                decoded = payload.decode(part.get_content_charset() or "utf-8",
                                         errors="replace")
            except Exception:
                continue
            # Keep the richest of each kind: later parts of a multipart/alternative
            # are the more capable ones by definition.
            if ctype == "text/plain" and len(decoded) > len(text_part):
                text_part = decoded
            elif ctype == "text/html" and len(decoded) > len(html_part):
                html_part = decoded
    else:
        try:
            payload = msg.get_payload(decode=True) or b""
            decoded = payload.decode(msg.get_content_charset() or "utf-8",
                                     errors="replace")
        except Exception:
            decoded = ""
        if msg.get_content_type() == "text/html":
            html_part = decoded
        else:
            text_part = decoded

    safe_html, blocked = sanitize(html_part)
    return {"text": text_part, "html": safe_html, "blocked_images": blocked}
