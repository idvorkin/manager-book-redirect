#!python3
import html as html_lib
import io
import json
import re
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from threading import Lock

# import asyncio
from typing import Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup, Tag
from fastapi import FastAPI, Request
from fastapi.responses import (
    HTMLResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from icecream import ic
from modal import App, asgi_app
from modal import Image as ModalImage
from PIL import Image, ImageChops, ImageDraw, ImageFont

# Constants
DEFAULT_PREVIEW_MAX_CHARS = 400
DEFAULT_PREVIEW_IMAGE = "https://github.com/idvorkin/blob/raw/master/idvorkin-bunny-ears-ar-2020-with-motto-1200-628.png"
ALLOWED_DOMAINS = ["idvork.in", "www.idvork.in"]
REQUEST_TIMEOUT = 5
CACHE_TTL_MINUTES = 15  # Cache pages for 15 minutes
CACHE_MAX_PAGES = 200
PUBLIC_BASE_URL = "https://idvorkin--igor-blog-fastapi-app.modal.run"

# The Den (https://idvork.in/the-den), the comic page. See "The Den" below.
DEN_PAGE = "the-den"
DEN_URL = f"https://idvork.in/{DEN_PAGE}"
DEN_ALIASES = [DEN_PAGE, "den", "cartoons", "den-viewer"]
DEN_MAX_IMAGE_BYTES = 8 * 1024 * 1024
DEN_MAX_IMAGE_PIXELS = 25_000_000

# Cache for webpage HTML: key = url, value = (html_content, expiry_time)
page_cache: Dict[str, Tuple[str, datetime]] = {}
# Requests run in several threads
page_cache_lock = Lock()


# Helper functions
def validate_url(url: str) -> bool:
    """Validate that the URL is safe to fetch"""
    try:
        parsed = urllib.parse.urlparse(url)
        # Only allow specific domains
        if parsed.netloc not in ALLOWED_DOMAINS:
            ic(f"URL domain not allowed: {parsed.netloc}")
            return False
        # Only allow HTTP/HTTPS
        if parsed.scheme not in ["http", "https"]:
            ic(f"URL scheme not allowed: {parsed.scheme}")
            return False
        return True
    except Exception as e:
        ic(f"Error validating URL {url}: {e}")
        return False


def truncate_text(text: str, max_chars: int) -> str:
    """Truncate text to max_chars with ellipsis if needed, ending on a word boundary"""
    if len(text) <= max_chars:
        return text

    # Truncate to max_chars
    truncated = text[:max_chars]

    # Find the last space to end on a word boundary
    last_space = truncated.rfind(" ")
    if last_space > 0:
        truncated = truncated[:last_space]

    return truncated + "..."


def fetch_cached_html(url: str) -> Optional[str]:
    """Fetch HTML from cache or from URL if not cached"""
    if not validate_url(url):
        return None

    # The blog is static, so a query never changes the page. Dropping it keeps one
    # cache entry per page.
    url = urllib.parse.urlsplit(url)._replace(query="", fragment="").geturl()

    # Check cache first
    now = datetime.now()
    with page_cache_lock:
        cached_html, expiry_time = page_cache.get(url, (None, now))
    if now < expiry_time:
        return cached_html

    # Cache miss or expired - fetch from URL
    try:
        r = requests.get(url, timeout=REQUEST_TIMEOUT)
        r.raise_for_status()
        html = r.text

        # Cache the result for future use
        expiry_time = now + timedelta(minutes=CACHE_TTL_MINUTES)
        with page_cache_lock:
            page_cache.pop(url, None)  # so a refreshed page counts as the newest
            page_cache[url] = (html, expiry_time)
            while len(page_cache) > CACHE_MAX_PAGES:
                del page_cache[next(iter(page_cache))]

        return html
    except requests.RequestException:
        # Return None on error
        return None
    except Exception:
        # Return None on any other error
        return None


# Embedded shared functions (from Redirect/shared.py)
def humanize_url_part(s):
    if s is None:
        return ""
    text = s.replace("-", " ").capitalize()
    # Keep Igor capitalized
    text = text.replace("igor", "Igor")
    return text


# short alias
def hup(s):
    return humanize_url_part(s)


def param_remap_legacy(param1, param2):
    # excited to code with python 3.10 :)
    # returns title, page, anchor

    no_params = param1 is None and param2 is None
    if no_params:
        # Assume manager book, with no anchor
        return "Igor's book of management", "manager-book", ""

    single_param = param2 is None

    if single_param:
        # Only an anchor is provided, default to manager-book
        anchor = param1
        return f"{hup(anchor)} (Igor's Manager Book)", "manager-book", anchor

    # page and anchor provided
    page, anchor = param1, param2
    return f"{hup(anchor)} ({(hup(page))})", page, anchor


def get_preview_image_from_url(url: str) -> str:
    """Fetch the preview image from a URL"""
    html = fetch_cached_html(url)
    if not html:
        return DEFAULT_PREVIEW_IMAGE

    try:
        soup = BeautifulSoup(html, "html.parser")

        image = soup.find("meta", property="og:image")
        if image and image.get("content"):
            return _resolve_image_url(image["content"], url)
    except Exception as e:
        ic(f"Unexpected error getting preview image from {url}: {e}")

    return DEFAULT_PREVIEW_IMAGE


def get_preview_text_from_url(
    url: str, anchor: Optional[str] = None, max_chars: int = DEFAULT_PREVIEW_MAX_CHARS
) -> Optional[str]:
    """Fetch paragraphs after the title/anchor from the blog post until we reach max_chars."""
    # Get cached or fresh HTML
    html = fetch_cached_html(url)
    if not html:
        return None

    try:
        soup = BeautifulSoup(html, "html.parser")

        collected_text = []
        total_chars = 0

        # If we have an anchor, try to find the content after that specific section
        if anchor:
            # Try to find the heading with this ID
            heading = soup.find(id=anchor)
            if heading:
                # Get the next sibling paragraphs after the heading
                current = heading.find_next_sibling()
                while current and total_chars < max_chars:
                    if current.name == "p" and current.get_text(strip=True):
                        text = current.get_text(separator=" ", strip=True)
                        collected_text.append(text)
                        total_chars += len(text) + 1  # +1 for space between paragraphs
                    # Stop if we hit another heading
                    elif current.name in ["h1", "h2", "h3", "h4", "h5", "h6"]:
                        break
                    current = current.find_next_sibling()

                if collected_text:
                    combined_text = " ".join(collected_text)
                    return truncate_text(combined_text, max_chars)

        # Fallback: find paragraphs in the main content
        # Look for article or main content area
        article = (
            soup.find("article")
            or soup.find("main")
            or soup.find("div", class_="content")
        )

        if article:
            paragraphs = article.find_all("p")
        else:
            # Last resort: find any paragraphs
            paragraphs = soup.find_all("p")

        # Collect paragraphs until we reach max_chars
        for para in paragraphs:
            if total_chars >= max_chars:
                break
            text = para.get_text(separator=" ", strip=True)
            if text:  # Only add non-empty paragraphs
                collected_text.append(text)
                total_chars += len(text) + 1  # +1 for space between paragraphs

        if collected_text:
            combined_text = " ".join(collected_text)
            return truncate_text(combined_text, max_chars)

    except Exception as e:
        ic(f"Error parsing HTML for preview text from {url}: {e}")

    return None


def get_heading_text_from_url(url: str, anchor: Optional[str] = None) -> Optional[str]:
    """Fetch the actual heading text from the document"""
    if not anchor:
        return None

    # Get cached or fresh HTML
    html = fetch_cached_html(url)
    if not html:
        return None

    try:
        soup = BeautifulSoup(html, "html.parser")

        # Try to find the heading with this ID
        heading = soup.find(id=anchor)
        if heading and heading.name in ["h1", "h2", "h3", "h4", "h5", "h6"]:
            text = heading.get_text(strip=True)
            # Return text if non-empty
            if text:
                return text

    except Exception:
        # Silent error - fallback will be used
        pass

    return None


def _resolve_image_url(src: str, page_url: str) -> str:
    """Resolve a potentially relative image URL to an absolute URL."""
    if src.startswith(("http://", "https://")):
        return src
    parsed = urllib.parse.urlparse(page_url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    if src.startswith("/"):
        return base + src
    return base + "/" + src


def get_section_image_from_url(url: str, anchor: Optional[str] = None) -> Optional[str]:
    """Find the first image in the section after the anchor heading."""
    if not anchor:
        return None

    html = fetch_cached_html(url)
    if not html:
        return None

    try:
        soup = BeautifulSoup(html, "html.parser")
        heading = soup.find(id=anchor)
        if not heading:
            return None

        heading_level = (
            int(heading.name[1])
            if heading.name in ["h1", "h2", "h3", "h4", "h5", "h6"]
            else None
        )
        if heading_level is None:
            return None

        current = heading.find_next_sibling()
        while current:
            # Stop at a heading of same or higher level
            if current.name in ["h1", "h2", "h3", "h4", "h5", "h6"]:
                current_level = int(current.name[1])
                if current_level <= heading_level:
                    break

            # Check for img directly or inside this element
            if current.name == "img" and current.get("src"):
                return _resolve_image_url(current["src"], url)
            img = current.find("img")
            if img and img.get("src"):
                return _resolve_image_url(img["src"], url)

            current = current.find_next_sibling()

    except Exception:
        pass

    return None


def generate_title(page, anchor):
    """Generate a title from page and anchor"""
    if page == "manager-book" and not anchor:
        return "Igor's book of management"
    elif page == "manager-book" and anchor:
        # Try to get actual heading text from the document
        actual_heading = get_heading_text_from_url(f"https://idvork.in/{page}", anchor)
        if actual_heading:
            return f"{actual_heading} (Igor's Manager Book)"
        # Fallback to URL-based generation
        anchor_text = hup(anchor)
        return f"{anchor_text} (Igor's Manager Book)"
    elif anchor:
        # Try to get actual heading text from the document
        actual_heading = get_heading_text_from_url(f"https://idvork.in/{page}", anchor)
        if actual_heading:
            page_text = hup(page)
            return f"{actual_heading} ({page_text})"
        # Fallback to URL-based generation
        anchor_text = hup(anchor)
        page_text = hup(page)
        return f"{anchor_text} ({page_text})"
    else:
        # Just the page - keep existing logic
        return hup(page)


@dataclass(frozen=True)
class LinkPreview:
    """What a chat app shows for a link. Raw text: escape it when writing HTML."""

    title: str
    description: str
    image: str
    image_source: str
    is_card: bool = False  # image is a 1200x630 card from /den-card


# --- The Den -----------------------------------------------------------------
#
# The Den is a page of comic strips. Its links end in #strip-N (a <figure>) or
# #play-N (a <video>), not in heading ids, so the heading-based code above can't
# preview them. Everything is read from the live page, so a new strip needs no
# deploy. Strips are square and chat apps crop to about 1.91:1, which cuts off
# speech bubbles, so og:image points at a card this service draws: /den-card.

CARD_SIZE = (1200, 630)
CARD_CREAM = (247, 240, 212)  # the strips' own gutter colour
CARD_BROWN = (62, 36, 20)
CARD_BROWN_SOFT = (112, 74, 46)
FONT_PATH = Path(__file__).parent / "fonts" / "PatrickHandSC-Regular.ttf"


@dataclass(frozen=True)
class DenItem:
    """A strip, or the video of a strip."""

    num: int
    name: str  # "One Moment"
    title: str  # "The Den #28 — One Moment"
    blurb: str
    image: str
    is_video: bool = False


@dataclass(frozen=True)
class DenPage:
    title: str
    description: str
    newest: DenItem
    items: Dict[str, DenItem]  # by anchor: strip-28, play-28, 28--one-moment


def canonical_page(page: str) -> str:
    """Map the Den's old addresses to the-den. They redirect there, but drop the #anchor."""
    return DEN_PAGE if page.strip("/") in DEN_ALIASES else page


def squash(text: str) -> str:
    return " ".join(text.split())


def attr(tag: Tag, name: str) -> str:
    return squash(str(tag.get(name) or ""))


@lru_cache(maxsize=2)
def parse_den(html: str) -> Optional[DenPage]:
    """Read the strips and videos out of the Den page (blog: _includes/den_strip.html)."""
    soup = BeautifulSoup(html, "html.parser")
    items: Dict[str, DenItem] = {}
    strips: List[DenItem] = []
    for figure in soup.find_all("figure", id=re.compile(r"^strip-\d+$")):
        img = figure.find("img", src=True)
        if not img:
            continue
        num = int(attr(figure, "id").removeprefix("strip-"))

        # The heading and the optional blurb sit just above the figure.
        heading, blurb = None, ""
        for above in figure.find_previous_siblings():
            if above.name == "h2":
                heading = above
                break
            if "den-strip__blurb" not in str(above.get("class")):
                break
            blurb = squash(above.get_text())
        heading_text = squash(heading.get_text()) if heading else ""
        name = re.sub(r"^#\d+\s*[—–-]\s*", "", heading_text)
        strip = DenItem(
            num=num,
            name=name or f"Strip #{num}",
            title=f"The Den #{num} — {name}" if name else f"The Den #{num}",
            blurb=blurb,
            image=_resolve_image_url(attr(img, "src"), DEN_URL),
        )
        strips.append(strip)
        items[f"strip-{num}"] = strip
        if heading and heading.get("id"):
            items[attr(heading, "id")] = strip  # the heading's own share link

        video = figure.find("video", id=f"play-{num}")
        if video:
            items[f"play-{num}"] = DenItem(
                num=num,
                name=strip.name,
                title=attr(video, "data-den-title") or strip.title,
                blurb=attr(video, "data-den-blurb") or blurb,
                image=_resolve_image_url(
                    attr(video, "poster") or attr(img, "src"), DEN_URL
                ),
                is_video=True,
            )
        else:
            items[f"play-{num}"] = strip

    if not strips:
        return None

    def meta(prop: str) -> str:
        tag = soup.find("meta", property=prop)
        return attr(tag, "content") if tag else ""

    return DenPage(
        title=meta("og:title") or "The Den",
        description=meta("og:description"),
        newest=max(strips, key=lambda strip: strip.num),
        items=items,
    )


def load_den() -> Optional[DenPage]:
    html = fetch_cached_html(DEN_URL)
    return parse_den(html) if html else None


def get_den_preview(
    page: str, anchor: Optional[str], base_url: str
) -> Optional[LinkPreview]:
    """Preview for a Den link, or None to use the ordinary page preview."""
    if page != DEN_PAGE:
        return None
    try:
        den = load_den()
        if not den:
            return None
        item = den.items.get(anchor or "")
        if item:
            return LinkPreview(
                title=item.title,
                description=item.blurb or den.description,
                image=f"{base_url}/den-card/{'play' if item.is_video else 'strip'}-{item.num}.jpg",
                image_source="Den video card" if item.is_video else "Den strip card",
                is_card=True,
            )
        if anchor and not re.match(r"^(strip|play)-", anchor):
            return None  # some other heading on the page
        return LinkPreview(
            title=den.title,
            description=den.description,
            image=f"{base_url}/den-card/page-{den.newest.num}.jpg",
            image_source="Den page card (newest strip)",
            is_card=True,
        )
    except Exception as e:
        ic(f"Error previewing Den link #{anchor}: {e}")
        return None


def fetch_den_image(url: str) -> Image.Image:
    """Download a strip or poster from idvork.in, refusing anything oversized."""
    if not validate_url(url):
        raise ValueError(f"not a blog image: {url}")
    with requests.get(
        url, timeout=REQUEST_TIMEOUT, stream=True, allow_redirects=False
    ) as r:
        r.raise_for_status()
        data = b""
        for chunk in r.iter_content(64 * 1024):
            data += chunk
            if len(data) > DEN_MAX_IMAGE_BYTES:
                raise ValueError(f"image too big: {url}")
    art = Image.open(io.BytesIO(data), formats=["WEBP", "PNG", "JPEG"])
    if art.width * art.height > DEN_MAX_IMAGE_PIXELS:
        raise ValueError(f"image has too many pixels: {url}")
    return art.convert("RGB")


def trim_margin(art: Image.Image) -> Image.Image:
    """Cut the blank cream or white margin around the art, never the art itself."""
    corner = tuple(art.crop((2, 2, 3, 3)).tobytes())  # one RGB pixel
    if min(corner) < 200:
        return art  # dark corner: the picture runs to the edge
    blank = Image.new("RGB", art.size, corner)
    diff = ImageChops.difference(art, blank).convert("L")
    box = diff.point(lambda value: 255 if value > 40 else 0).getbbox()
    return art.crop(box) if box else art


def wrap_text(
    text: str, font: ImageFont.FreeTypeFont, width: int, max_lines: int
) -> Tuple[List[str], bool]:
    """Wrap text to width. Returns the lines, and whether all of it fit."""
    lines: List[str] = []
    for word in text.split():
        if lines and font.getlength(f"{lines[-1]} {word}") <= width:
            lines[-1] = f"{lines[-1]} {word}"
        else:
            lines.append(word)
    fits = len(lines) <= max_lines and all(font.getlength(x) <= width for x in lines)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] += "…"
    for i, line in enumerate(lines):
        while len(line) > 1 and font.getlength(line) > width:
            line = line.rstrip("…")[:-1] + "…"
        lines[i] = line
    return lines, fits


def fit_text(
    text: str, width: int, max_lines: int, sizes: range
) -> Tuple[List[str], ImageFont.FreeTypeFont]:
    """Wrap text at the largest size that fits, or shorten it at the smallest."""
    for size in sizes:
        font = ImageFont.truetype(str(FONT_PATH), size)
        lines, fits = wrap_text(text, font, width, max_lines)
        if fits:
            break
    return lines, font


def smooth_mask(size: Tuple[int, int], shape: str, radius: int = 0) -> Image.Image:
    """An ellipse or rounded box, drawn at 4x and shrunk: Pillow's own edges are jagged."""
    big = (size[0] * 4, size[1] * 4)
    mask = Image.new("L", big, 0)
    box = (0, 0, big[0] - 1, big[1] - 1)
    if shape == "ellipse":
        ImageDraw.Draw(mask).ellipse(box, fill=255)
    else:
        ImageDraw.Draw(mask).rounded_rectangle(box, radius * 4, fill=255)
    return mask.resize(size, Image.Resampling.LANCZOS)


def draw_play_mark(card: Image.Image, center: Tuple[int, int], size: int) -> None:
    """A cream disc with a brown ring and triangle."""
    for diameter, colour in ((size, CARD_BROWN), (size - size // 8, CARD_CREAM)):
        corner = (center[0] - diameter // 2, center[1] - diameter // 2)
        card.paste(colour, corner, smooth_mask((diameter, diameter), "ellipse"))
    triangle = Image.new("L", (size * 4, size * 4), 0)
    # Nudged right: a triangle centred by its box looks off to the left.
    points = [
        (size * x // 25, size * y // 25) for x, y in ((38, 28), (38, 72), (74, 50))
    ]
    ImageDraw.Draw(triangle).polygon(points, fill=255)
    triangle = triangle.resize((size, size), Image.Resampling.LANCZOS)
    card.paste(CARD_BROWN, (center[0] - size // 2, center[1] - size // 2), triangle)


# ponytail: a picture redrawn under the same file name keeps its old card until
# the container restarts. Key on the image's ETag if that ever matters.
@lru_cache(maxsize=64)
def render_den_card(item: DenItem, is_page: bool = False) -> bytes:
    """Draw the card: the whole picture on the left, what it is on the right."""
    card = Image.new("RGB", CARD_SIZE, CARD_CREAM)
    draw = ImageDraw.Draw(card)
    width, height = CARD_SIZE
    pad = 18

    art = trim_margin(fetch_den_image(item.image))
    scale = min(700 / art.width, (height - 2 * pad) / art.height)
    art = art.resize(
        (max(1, round(art.width * scale)), max(1, round(art.height * scale))),
        Image.Resampling.LANCZOS,
    )
    art_top = (height - art.height) // 2
    card.paste(art, (pad, art_top))
    if item.is_video:
        # Below the middle, where it covers boots and rug, not faces and balloons.
        center = (pad + art.width // 2, art_top + round(art.height * 0.76))
        draw_play_mark(card, center, 156)

    left = pad + art.width + 40
    text_width = width - 44 - left

    label = f"The Den #{item.num}"
    if is_page:
        label = "The Den · newest"
    elif item.is_video:
        label += " · video"
    _, label_font = fit_text(label, text_width - 44, 1, range(46, 20, -2))
    label_height = 66

    # The biggest title that leaves room for the whole blurb. Title only if none does.
    blurb_lines, blurb_font = fit_text(item.blurb, text_width, 5, range(42, 32, -2))
    blurb_step = round(blurb_font.size * 1.14)
    title_gap, blurb_gap = 22, 24
    blurb_height = blurb_gap + blurb_step * len(blurb_lines) if blurb_lines else 0
    for size in range(136, 54, -4):
        title_lines, title_font = fit_text(
            item.name, text_width, 4, range(size, 54, -4)
        )
        title_step = round(title_font.size * 0.98)
        total = label_height + title_gap + title_step * len(title_lines) + blurb_height
        if total <= height - 2 * pad:
            break
    else:
        blurb_lines = []
        total -= blurb_height

    y = (height - total) // 2
    label_width = round(label_font.getlength(label)) + 44
    card.paste(
        CARD_BROWN,
        (left, y),
        smooth_mask((label_width, label_height), "box", radius=16),
    )
    draw.text(
        (left + label_width // 2, y + label_height // 2),
        label,
        font=label_font,
        fill=CARD_CREAM,
        anchor="mm",
    )
    y += label_height + title_gap
    for line in title_lines:
        draw.text(
            (left, y + title_step // 2),
            line,
            font=title_font,
            fill=CARD_BROWN,
            anchor="lm",
            stroke_width=title_font.size // 40,
            stroke_fill=CARD_BROWN,
        )
        y += title_step
    y += blurb_gap
    for line in blurb_lines:
        draw.text(
            (left, y + blurb_step // 2),
            line,
            font=blurb_font,
            fill=CARD_BROWN_SOFT,
            anchor="lm",
        )
        y += blurb_step

    out = io.BytesIO()
    card.save(out, "JPEG", quality=88, optimize=True)
    return out.getvalue()


# --- Previews and HTML -------------------------------------------------------


def public_base_url(request: Request) -> str:
    """Where chat apps can reach this service. Local runs keep their own address."""
    host = request.url.hostname or ""
    if host.endswith(".modal.run"):
        return f"https://{host}"  # TLS ends at Modal's proxy, so ignore the scheme
    if host == "127.0.0.1" or "." not in host:
        return str(request.base_url).rstrip("/")
    return PUBLIC_BASE_URL


def get_link_preview(
    page: str, anchor: Optional[str], base_url: str = PUBLIC_BASE_URL
) -> LinkPreview:
    """Title, text and picture for a link. Every endpoint gets them here."""
    den_preview = get_den_preview(page, anchor, base_url)
    if den_preview:
        return den_preview

    url = f"https://idvork.in/{page}"
    # Use section-specific image if available, otherwise page-level og:image
    section_image = get_section_image_from_url(url, anchor)
    return LinkPreview(
        title=generate_title(page, anchor),
        description=get_preview_text_from_url(url, anchor) or "Description Ignored",
        image=section_image or get_preview_image_from_url(url),
        image_source="Section image" if section_image else "Page-level og:image",
    )


def js_string(text: str) -> str:
    """Quote text as a JavaScript string that is safe inside a <script> element."""
    return json.dumps(text).replace("<", "\\u003c")


def get_html_for_redirect_simple(
    preview: LinkPreview, page: str, anchor: Optional[str]
) -> str:
    """Simplified HTML generation without legacy remapping"""
    # Build the redirect URL
    # Always include # for backwards compatibility
    raw_redirect_url = f"https://idvork.in/{page}#{anchor if anchor else ''}"

    title = html_lib.escape(preview.title)
    description = html_lib.escape(preview.description)
    preview_image = html_lib.escape(preview.image)
    redirect_url = html_lib.escape(raw_redirect_url)
    card_tags = ""
    if preview.is_card:
        card_tags = f"""
    <meta property="og:image:width" content="{CARD_SIZE[0]}" />
    <meta property="og:image:height" content="{CARD_SIZE[1]}" />
    <meta name="twitter:card" content="summary_large_image" />"""

    html = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1, shrink-to-fit=no">
    <!-- Open Graph -->
    <meta property="og:title" content="{title}" />
    <meta property="og:url" content="{redirect_url}" />
    <meta property="og:description" content="{description}" />
    <meta name="description" content="{description}" />
    <meta property="og:image" content="{preview_image}" />{card_tags}

    <!-- Icons -->
    <link rel="apple-touch-icon" sizes="180x180"
    href="https://github.com/idvorkin/blob/raw/master/idvorkin-bunny-ears-ar-2020-180-180.png" />
    <link rel="icon" type="image/png" sizes="32x32"
    href="https://github.com/idvorkin/blob/raw/master/idvorkin-bunny-ears-ar-2020-32-32.png" />
</head>
<body>
    <script>
        window.location.href = {js_string(raw_redirect_url)};
    </script>
    Redirecting to: {redirect_url}
</body>
</html>
"""
    return html


# Keep the old function for backwards compatibility but simplified
def get_html_for_redirect(param1, param2):
    _, page, anchor = param_remap_legacy(param1, param2)
    page = canonical_page(page)
    return get_html_for_redirect_simple(get_link_preview(page, anchor), page, anchor)


web_app = FastAPI()
app = App("igor-blog")  # Note: prior to April 2024, "app" was called "stub"

default_image = (
    ModalImage.debian_slim(python_version="3.10")
    .pip_install(
        ["icecream", "httpx", "requests", "beautifulsoup4", "fastapi", "pillow"]
    )
    # The container runs this file from /root, so FONT_PATH resolves there too.
    .add_local_dir(FONT_PATH.parent, "/root/fonts")
)


# https://modal.com/docs/guide/webhooks
@app.function(image=default_image)
@asgi_app()
def fastapi_app():
    return web_app


# The handlers are plain functions, so FastAPI runs each in a thread. They wait on
# the blog, and in an async function that would hold up every other request.


@web_app.get("/preview_text/{full_path:path}")
def get_preview(request: Request, full_path: str):
    """API endpoint to get just the preview text for a given page/anchor"""
    # Check for path query parameter first
    path_param = request.query_params.get("path")

    if path_param:
        # Parse the path parameter (e.g., "manager-book#leadership")
        if "#" in path_param:
            page, anchor = path_param.split("#", 1)
        else:
            # No anchor, just a page
            page = path_param
            anchor = None
    else:
        # Use the URL path segments as before
        parts = full_path.split("/", 2)
        if len(parts) >= 2:
            page = parts[0]
            anchor = parts[1]
        elif len(parts) == 1 and parts[0]:
            # Single param - for backwards compatibility, treat as manager-book anchor
            page = "manager-book"
            anchor = parts[0]
        else:
            # Default to manager-book if nothing provided
            page = "manager-book"
            anchor = None

    page = canonical_page(page)

    # Fetch the preview text
    den_preview = get_den_preview(page, anchor, public_base_url(request))
    if den_preview:
        preview_text = den_preview.description
    else:
        preview_text = get_preview_text_from_url(f"https://idvork.in/{page}", anchor)

    # Build tinyurl with query parameter for the path
    if anchor:
        path_param = f"{page}#{anchor}"
        url = f"https://tinyurl.com/igor-blog?path={urllib.parse.quote(path_param)}"
    elif page != "manager-book":
        url = f"https://tinyurl.com/igor-blog?path={urllib.parse.quote(page)}"
    else:
        url = "https://tinyurl.com/igor-blog"

    # Check for text_only parameter
    if request.query_params.get("text_only") == "true":
        # Return plain text format for easy copying
        if preview_text:
            plain_text = f"From: {url}\n\n{preview_text}"
        else:
            plain_text = f"From: {url}\n\nNo preview available"
        return PlainTextResponse(content=plain_text)

    if preview_text:
        return {"preview": preview_text, "url": url}
    else:
        return {"preview": "No preview available", "url": url}


@web_app.get("/preview/{full_path:path}")
def preview_og(request: Request, full_path: str):
    """Show a visual preview of how the link will appear across different platforms."""
    # Parse path the same way as the redirect endpoint
    path_param = request.query_params.get("path")

    if path_param:
        if "#" in path_param:
            page, anchor = path_param.split("#", 1)
        else:
            page = path_param
            anchor = None
    else:
        parts = full_path.split("/", 2)
        if not full_path:
            page = "manager-book"
            anchor = None
        elif len(parts) >= 2:
            page = parts[0]
            anchor = parts[1]
        elif len(parts) == 1:
            page = "manager-book"
            anchor = parts[0]
        else:
            page = "manager-book"
            anchor = None

    page = canonical_page(page)
    preview = get_link_preview(page, anchor, public_base_url(request))
    title = html_lib.escape(preview.title)
    description = html_lib.escape(preview.description)
    preview_image = html_lib.escape(preview.image)
    raw_redirect_url = f"https://idvork.in/{page}#{anchor if anchor else ''}"
    redirect_url = html_lib.escape(raw_redirect_url)

    # Build tinyurl for sharing
    if anchor:
        tinyurl_path = f"{page}#{anchor}"
        tinyurl = (
            f"https://tinyurl.com/igor-blog?path={urllib.parse.quote(tinyurl_path)}"
        )
    elif page != "manager-book":
        tinyurl = f"https://tinyurl.com/igor-blog?path={urllib.parse.quote(page)}"
    else:
        tinyurl = "https://tinyurl.com/igor-blog"

    html = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>OG Preview: {title}</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #f5f5f5; padding: 24px; }}
        h1 {{ font-size: 20px; margin-bottom: 8px; color: #333; }}
        .subtitle {{ color: #666; margin-bottom: 8px; font-size: 14px; word-break: break-all; }}
        .share-url {{ margin-bottom: 24px; }}
        .share-url a {{ color: #1264a3; font-size: 14px; word-break: break-all; }}
        .share-url .copy-btn {{ background: #1264a3; color: #fff; border: none; border-radius: 4px; padding: 4px 12px; cursor: pointer; font-size: 13px; margin-left: 8px; }}
        .share-url .copy-btn:hover {{ background: #0d4f82; }}
        .metadata {{ background: #fff; border-radius: 8px; padding: 16px; margin-bottom: 24px; border: 1px solid #e0e0e0; }}
        .metadata dt {{ font-weight: 600; color: #555; font-size: 12px; text-transform: uppercase; margin-top: 8px; }}
        .metadata dt:first-child {{ margin-top: 0; }}
        .metadata dd {{ color: #333; margin-bottom: 4px; word-break: break-all; }}
        .platforms {{ display: flex; flex-wrap: wrap; gap: 24px; }}
        .platform {{ flex: 1; min-width: 320px; max-width: 500px; }}
        .platform-label {{ font-size: 13px; font-weight: 600; color: #888; text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 8px; }}

        /* iMessage style - only shows image, domain, and title (no description) */
        .imessage {{ background: #e9e9eb; border-radius: 18px; padding: 4px; overflow: hidden; }}
        .imessage .card {{ border-radius: 16px; overflow: hidden; background: #fff; }}
        .imessage .card img {{ width: 100%; height: 180px; object-fit: cover; }}
        .imessage .card-body {{ padding: 8px 12px 10px; }}
        .imessage .card-body .domain {{ font-size: 11px; color: #8e8e93; text-transform: uppercase; letter-spacing: 0.3px; }}
        .imessage .card-body .title {{ font-size: 15px; font-weight: 600; color: #000; margin-top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}

        /* WhatsApp style - green left border, image on top, title/desc/domain below */
        .whatsapp {{ background: #e5ddd5; border-radius: 8px; padding: 8px; }}
        .whatsapp .card {{ background: #d9fdd3; border-radius: 8px; overflow: hidden; }}
        .whatsapp .card img {{ width: 100%; height: 160px; object-fit: cover; }}
        .whatsapp .card-body {{ padding: 6px 8px 8px; background: #d9fdd3; }}
        .whatsapp .card-body .title {{ font-size: 13px; font-weight: 600; color: #111b21; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
        .whatsapp .card-body .desc {{ font-size: 12px; color: #667781; margin-top: 2px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
        .whatsapp .card-body .domain {{ font-size: 11px; color: #667781; margin-top: 2px; }}

        /* Slack style - bold site name at top, blue title, image below text */
        .slack {{ background: #fff; border-radius: 8px; padding: 12px; border: 1px solid #e0e0e0; }}
        .slack .card {{ border-left: 4px solid #e0e0e0; padding-left: 12px; }}
        .slack .card .site-icon {{ display: inline-flex; align-items: center; gap: 6px; margin-bottom: 4px; }}
        .slack .card .site-icon img {{ width: 16px; height: 16px; border-radius: 3px; }}
        .slack .card .domain {{ font-size: 13px; font-weight: 700; color: #1d1c1d; display: inline; }}
        .slack .card .title {{ font-size: 15px; font-weight: 700; color: #1264a3; margin-top: 4px; }}
        .slack .card .title:hover {{ text-decoration: underline; }}
        .slack .card .desc {{ font-size: 14px; color: #1d1c1d; margin-top: 4px; line-height: 1.46; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }}
        .slack .card img.preview-img {{ width: 360px; max-width: 100%; height: auto; max-height: 200px; object-fit: cover; border-radius: 4px; margin-top: 8px; }}
        /* Slack thumbnail variant for portrait/square images */
        .slack .card.thumb-layout {{ display: flex; gap: 12px; }}
        .slack .card.thumb-layout .thumb-text {{ flex: 1; min-width: 0; }}
        .slack .card.thumb-layout img.preview-img {{ width: 80px; height: 80px; flex-shrink: 0; margin-top: 4px; object-fit: cover; border-radius: 4px; order: 2; }}

        /* Image dimension warning */
        .img-warning {{ background: #fff3cd; border: 1px solid #ffc107; border-radius: 8px; padding: 12px 16px; margin-bottom: 24px; font-size: 13px; color: #664d03; line-height: 1.5; }}
        .img-warning strong {{ color: #664d03; }}
        .img-dims {{ font-size: 12px; color: #888; margin-top: 4px; }}

        /* Google Chat style - card with image on top */
        .gchat {{ background: #fff; border-radius: 8px; padding: 12px; border: 1px solid #dadce0; }}
        .gchat .card {{ border: 1px solid #dadce0; border-radius: 8px; overflow: hidden; }}
        .gchat .card img {{ width: 100%; height: 160px; object-fit: cover; }}
        .gchat .card-body {{ padding: 12px; }}
        .gchat .card-body .domain {{ font-size: 12px; color: #5f6368; }}
        .gchat .card-body .title {{ font-size: 14px; font-weight: 500; color: #1a73e8; margin-top: 4px; }}
        .gchat .card-body .desc {{ font-size: 13px; color: #5f6368; margin-top: 4px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
    </style>
</head>
<body>
    <h1>Link Preview for: {title}</h1>
    <p class="subtitle">{redirect_url}</p>
    <div class="share-url">
        Share: <a href="{tinyurl}" id="share-link">{tinyurl}</a>
        <button class="copy-btn" onclick="navigator.clipboard.writeText(document.getElementById('share-link').href)">Copy</button>
    </div>

    <div class="metadata">
        <dl>
            <dt>og:title</dt><dd>{title}</dd>
            <dt>og:description</dt><dd>{description}</dd>
            <dt>og:image</dt><dd>{preview_image}</dd>
            <dt>og:url</dt><dd>{redirect_url}</dd>
            <dt>Image source</dt><dd>{preview.image_source}</dd>
            <dt>Share URL (tinyurl)</dt><dd><a href="{tinyurl}">{tinyurl}</a></dd>
        </dl>
    </div>

    <div class="platforms">
        <div class="platform">
            <div class="platform-label">iMessage <span style="font-weight:400;font-size:11px;color:#aaa;">(no description shown)</span></div>
            <div class="imessage"><div class="card">
                <img src="{preview_image}" alt="preview">
                <div class="card-body">
                    <div class="domain">idvork.in</div>
                    <div class="title">{title}</div>
                </div>
            </div></div>
        </div>

        <div class="platform">
            <div class="platform-label">WhatsApp</div>
            <div class="whatsapp"><div class="card">
                <img src="{preview_image}" alt="preview">
                <div class="card-body">
                    <div class="title">{title}</div>
                    <div class="desc">{description}</div>
                    <div class="domain">idvork.in</div>
                </div>
            </div></div>
        </div>

        <div class="platform">
            <div class="platform-label">Slack <span id="slack-layout-note" style="font-weight:400;font-size:11px;color:#aaa;"></span></div>
            <div class="slack">
                <!-- Large image layout (landscape images, ratio > 1.2) -->
                <div class="card" id="slack-large">
                    <div class="site-icon">
                        <img src="https://idvork.in/favicon.ico" alt="">
                        <div class="domain">idvork.in</div>
                    </div>
                    <div class="title">{title}</div>
                    <div class="desc">{description}</div>
                    <img class="preview-img" src="{preview_image}" alt="preview">
                </div>
                <!-- Thumbnail layout (portrait/square images, ratio <= 1.2) -->
                <div class="card thumb-layout" id="slack-thumb" style="display:none;">
                    <div class="thumb-text">
                        <div class="site-icon">
                            <img src="https://idvork.in/favicon.ico" alt="">
                            <div class="domain">idvork.in</div>
                        </div>
                        <div class="title">{title}</div>
                        <div class="desc">{description}</div>
                    </div>
                    <img class="preview-img" src="{preview_image}" alt="preview">
                </div>
            </div>
        </div>

        <div class="platform">
            <div class="platform-label">Google Chat</div>
            <div class="gchat"><div class="card">
                <img src="{preview_image}" alt="preview">
                <div class="card-body">
                    <div class="domain">idvork.in</div>
                    <div class="title">{title}</div>
                    <div class="desc">{description}</div>
                </div>
            </div></div>
        </div>
    </div>

    <div id="img-warning" class="img-warning" style="display:none;"></div>
    <div id="img-dims" class="img-dims"></div>

    <script>
    (function() {{
        var img = new Image();
        img.onload = function() {{
            var w = img.naturalWidth, h = img.naturalHeight;
            var ratio = w / h;
            var dimsEl = document.getElementById('img-dims');
            var warnEl = document.getElementById('img-warning');
            var slackNote = document.getElementById('slack-layout-note');
            dimsEl.textContent = 'Image dimensions: ' + w + 'x' + h + ' (' + ratio.toFixed(2) + ':1)';

            // Slack: portrait/square images show as small thumbnail on the right
            if (ratio <= 1.2) {{
                document.getElementById('slack-large').style.display = 'none';
                document.getElementById('slack-thumb').style.display = 'flex';
                slackNote.textContent = '(thumbnail \u2014 portrait image)';
            }} else {{
                document.getElementById('slack-large').style.display = 'block';
                document.getElementById('slack-thumb').style.display = 'none';
                slackNote.textContent = '(large image)';
            }}

            // Build warnings
            var warnings = [];
            if (w < 1200) warnings.push('Width is ' + w + 'px \u2014 most platforms recommend at least 1200px wide.');
            if (ratio < 1.0) warnings.push('Image is portrait (' + ratio.toFixed(2) + ':1). Slack will show a tiny thumbnail instead of a large preview. Recommended: 1.91:1 landscape (1200x630).');
            else if (ratio < 1.5) warnings.push('Image is nearly square (' + ratio.toFixed(2) + ':1). Slack may show a small thumbnail. Recommended: 1.91:1 landscape (1200x630).');
            if (warnings.length > 0) {{
                warnEl.innerHTML = '<strong>Image dimension issues:</strong><br>' + warnings.join('<br>');
                warnEl.style.display = 'block';
            }}
        }};
        img.src = {js_string(preview.image)};
    }})();
    </script>
</body>
</html>
"""
    return HTMLResponse(content=html, status_code=200)


@web_app.get("/den-card/{name}")
def den_card(name: str):
    """The 1200x630 picture for a Den link: strip-28.jpg, play-28.jpg, page-29.jpg."""
    kind, _, num = name.removesuffix(".jpg").partition("-")
    item = None
    try:
        den = load_den()
        if den:
            # page-N keeps showing strip N after N+1 is out: chat apps cache by URL.
            item = den.items.get(f"{'play' if kind == 'play' else 'strip'}-{num}")
            item = item or den.newest
            jpeg = render_den_card(item, is_page=kind == "page")
            return Response(
                content=jpeg,
                media_type="image/jpeg",
                headers={"Cache-Control": "public, max-age=3600"},
            )
    except Exception as e:
        ic(f"Error making Den card {name}: {e}")
    # Plain picture beats no picture.
    return RedirectResponse(item.image if item else DEFAULT_PREVIEW_IMAGE, 302)


@web_app.get("/{full_path:path}")
def read_all(request: Request, full_path: str):
    # Check for path query parameter first
    path_param = request.query_params.get("path")

    if path_param:
        # Parse the path parameter (e.g., "manager-book#leadership")
        if "#" in path_param:
            page, anchor = path_param.split("#", 1)
        else:
            # No anchor, just a page
            page = path_param
            anchor = None
    else:
        # Use the URL path segments as before
        parts = full_path.split("/", 2)

        if not full_path or full_path == "favicon.ico":
            # Default to manager-book
            page = "manager-book"
            anchor = None
        elif len(parts) >= 2:
            page = parts[0]
            anchor = parts[1]
        elif len(parts) == 1:
            # Single param could be either a page or an anchor for manager-book
            # For backwards compatibility, treat it as an anchor for manager-book
            page = "manager-book"
            anchor = parts[0]
        else:
            page = "manager-book"
            anchor = None

    page = canonical_page(page)
    preview = get_link_preview(page, anchor, public_base_url(request))
    html_content = get_html_for_redirect_simple(preview, page, anchor)
    return HTMLResponse(content=html_content, status_code=200)
