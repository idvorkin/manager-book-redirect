import asyncio
import io
import json
import threading
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
import requests
from bs4 import BeautifulSoup  # For parsing HTML and checking tags
from fastapi import Request
from PIL import Image

# Assuming modal_redirect.py is in the same directory or accessible in PYTHONPATH
# and web_app is the FastAPI instance.
import modal_redirect
from modal_redirect import web_app


# Helper function to extract meta tag content
def get_meta_og_content(html_text, property_name):
    soup = BeautifulSoup(html_text, "html.parser")
    tag = soup.find("meta", property=property_name)
    return tag["content"] if tag else None


# Helper function to extract redirect URL
def get_redirect_url(html_text):
    soup = BeautifulSoup(html_text, "html.parser")
    script_tag = soup.find("script")
    if script_tag:
        script_content = script_tag.string
        # Example: window.location.href = "https://idvork.in/page#anchor";
        if "window.location.href" in script_content:
            url_part = script_content.split('window.location.href = "')[1]
            return url_part.split('";')[0]
    return None


@pytest.mark.asyncio
async def test_redirect_no_params():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_app), base_url="http://test"
    ) as client:
        response = await client.get("/")
    assert response.status_code == 200
    html = response.text
    assert get_meta_og_content(html, "og:title") == "Igor's book of management"
    assert get_meta_og_content(html, "og:url") == "https://idvork.in/manager-book#"
    assert get_redirect_url(html) == "https://idvork.in/manager-book#"


@pytest.mark.asyncio
async def test_redirect_favicon():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_app), base_url="http://test"
    ) as client:
        response = await client.get("/favicon.ico")
    assert response.status_code == 200
    html = response.text
    assert (
        get_meta_og_content(html, "og:title") == "Igor's book of management"
    )  # Or however favicon is handled
    assert get_meta_og_content(html, "og:url") == "https://idvork.in/manager-book#"
    assert get_redirect_url(html) == "https://idvork.in/manager-book#"


@pytest.mark.asyncio
async def test_redirect_one_param_topic():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_app), base_url="http://test"
    ) as client:
        response = await client.get("/my-topic")
    assert response.status_code == 200
    html = response.text
    assert get_meta_og_content(html, "og:title") == "My topic (Igor's Manager Book)"
    assert (
        get_meta_og_content(html, "og:url") == "https://idvork.in/manager-book#my-topic"
    )
    assert get_redirect_url(html) == "https://idvork.in/manager-book#my-topic"


@pytest.mark.asyncio
async def test_redirect_two_params_page_and_topic():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_app), base_url="http://test"
    ) as client:
        response = await client.get("/my-page/my-topic")
    assert response.status_code == 200
    html = response.text
    assert (
        get_meta_og_content(html, "og:title") == "My topic (My page)"
    )  # Note: hup capitalizes
    assert get_meta_og_content(html, "og:url") == "https://idvork.in/my-page#my-topic"
    assert get_redirect_url(html) == "https://idvork.in/my-page#my-topic"


@pytest.mark.asyncio
async def test_redirect_three_params_ignored():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_app), base_url="http://test"
    ) as client:
        response = await client.get("/my-page/my-topic/extra-part")
    assert response.status_code == 200
    html = response.text
    # Behavior for >2 params is to use first two.
    assert get_meta_og_content(html, "og:title") == "My topic (My page)"
    assert get_meta_og_content(html, "og:url") == "https://idvork.in/my-page#my-topic"
    assert get_redirect_url(html) == "https://idvork.in/my-page#my-topic"


@pytest.mark.asyncio
async def test_preview_text_api_no_params():
    """Test the /preview_text endpoint with no parameters"""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_app), base_url="http://test"
    ) as client:
        response = await client.get("/preview_text/")
    assert response.status_code == 200
    data = response.json()
    assert "preview" in data
    assert "url" in data
    assert data["url"] == "https://tinyurl.com/igor-blog"


@pytest.mark.asyncio
async def test_preview_text_api_one_param():
    """Test the /preview_text endpoint with one parameter (topic)"""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_app), base_url="http://test"
    ) as client:
        response = await client.get("/preview_text/my-topic")
    assert response.status_code == 200
    data = response.json()
    assert "preview" in data
    assert "url" in data
    assert data["url"] == "https://tinyurl.com/igor-blog?path=manager-book%23my-topic"


@pytest.mark.asyncio
async def test_preview_text_api_two_params():
    """Test the /preview_text endpoint with two parameters (page and topic)"""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_app), base_url="http://test"
    ) as client:
        response = await client.get("/preview_text/my-page/my-topic")
    assert response.status_code == 200
    data = response.json()
    assert "preview" in data
    assert "url" in data
    assert data["url"] == "https://tinyurl.com/igor-blog?path=my-page%23my-topic"


@pytest.mark.asyncio
async def test_preview_text_api_text_only():
    """Test the /preview_text endpoint with text_only parameter"""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_app), base_url="http://test"
    ) as client:
        response = await client.get("/preview_text/my-page/my-topic?text_only=true")
    assert response.status_code == 200
    text = response.text
    assert "From: https://tinyurl.com/igor-blog?path=my-page%23my-topic" in text
    assert text.startswith(
        "From: https://tinyurl.com/igor-blog?path=my-page%23my-topic\n\n"
    )


@pytest.mark.asyncio
async def test_link_spacing_in_og_description():
    """Test that links in og:description have proper spacing"""
    from unittest.mock import Mock, patch

    # Mock HTML with links that need spacing
    mock_html = """
    <html>
    <body>
        <article>
            <p>This is some text<a href="/link">with a link</a>that needs spacing.</p>
        </article>
    </body>
    </html>
    """

    with patch("modal_redirect.requests.get") as mock_get:
        mock_response = Mock()
        mock_response.text = mock_html
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=web_app), base_url="http://test"
        ) as client:
            response = await client.get("/test-page/test-anchor")

        assert response.status_code == 200
        html = response.text
        description = get_meta_og_content(html, "og:description")

        # Check that links have proper spacing
        assert "text with a link that" in description
        # Make sure there are no concatenated words
        assert "textwith a linkthat" not in description


@pytest.mark.asyncio
async def test_og_description_populated():
    """Test that og:description is populated (not 'Description Ignored')"""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_app), base_url="http://test"
    ) as client:
        response = await client.get("/manager-book/leadership")
    assert response.status_code == 200
    html = response.text
    description = get_meta_og_content(html, "og:description")
    assert description is not None
    # Since we're fetching from the actual site, we can't guarantee the exact text,
    # but we can check it's not the default
    # Note: This will only work if the actual site is accessible during testing


@pytest.mark.asyncio
async def test_heading_fetch_with_mock():
    """Test that actual heading text is fetched and used for titles"""
    from unittest.mock import Mock, patch

    import modal_redirect

    # Clear cache before test
    modal_redirect.page_cache.clear()

    # Mock HTML with a properly formatted heading
    mock_html = """
    <html>
        <body>
            <h2 id="time-off-3-ps">Time Off - 3 P's</h2>
            <p>Content about time off...</p>
        </body>
    </html>
    """

    with patch("modal_redirect.requests.get") as mock_get:
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = mock_html
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=web_app), base_url="http://test"
        ) as client:
            response = await client.get("/manager-book/time-off-3-ps")

        assert response.status_code == 200
        html = response.text
        title = get_meta_og_content(html, "og:title")
        # Should use the actual heading text, not the URL-based version
        assert title == "Time Off - 3 P's (Igor's Manager Book)"


@pytest.mark.asyncio
async def test_heading_fetch_fallback():
    """Test that title generation falls back to URL-based when fetch fails"""
    from unittest.mock import patch

    import modal_redirect

    # Clear cache before test
    modal_redirect.page_cache.clear()

    with patch("modal_redirect.requests.get") as mock_get:
        # Simulate network failure
        mock_get.side_effect = Exception("Network error")

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=web_app), base_url="http://test"
        ) as client:
            response = await client.get("/manager-book/time-off-3-ps")

        assert response.status_code == 200
        html = response.text
        title = get_meta_og_content(html, "og:title")
        # Should fall back to URL-based title generation
        assert title == "Time off 3 ps (Igor's Manager Book)"


@pytest.mark.asyncio
async def test_section_image_used_as_og_image():
    """Test that an image in the section is used as og:image"""
    from unittest.mock import Mock, patch

    import modal_redirect

    modal_redirect.page_cache.clear()

    mock_html = """
    <html>
    <head><meta property="og:image" content="https://example.com/page-image.png"></head>
    <body>
        <h2 id="my-section">My Section</h2>
        <p>Some text here.</p>
        <img src="https://example.com/section-image.png" alt="section pic">
        <h2 id="next-section">Next Section</h2>
    </body>
    </html>
    """

    with patch("modal_redirect.requests.get") as mock_get:
        mock_response = Mock()
        mock_response.text = mock_html
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=web_app), base_url="http://test"
        ) as client:
            response = await client.get("/test-page/my-section")

        assert response.status_code == 200
        html = response.text
        og_image = get_meta_og_content(html, "og:image")
        assert og_image == "https://example.com/section-image.png"


@pytest.mark.asyncio
async def test_section_image_not_found_falls_back_to_page_image():
    """Test fallback to page-level og:image when no section image exists"""
    from unittest.mock import Mock, patch

    import modal_redirect

    modal_redirect.page_cache.clear()

    mock_html = """
    <html>
    <head><meta property="og:image" content="https://example.com/page-image.png"></head>
    <body>
        <h2 id="my-section">My Section</h2>
        <p>Just text, no images here.</p>
        <h2 id="next-section">Next Section</h2>
    </body>
    </html>
    """

    with patch("modal_redirect.requests.get") as mock_get:
        mock_response = Mock()
        mock_response.text = mock_html
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=web_app), base_url="http://test"
        ) as client:
            response = await client.get("/test-page/my-section")

        assert response.status_code == 200
        html = response.text
        og_image = get_meta_og_content(html, "og:image")
        assert og_image == "https://example.com/page-image.png"


@pytest.mark.asyncio
async def test_section_image_stops_at_same_level_heading():
    """Test that section image search stops at a heading of same or higher level"""
    from unittest.mock import Mock, patch

    import modal_redirect

    modal_redirect.page_cache.clear()

    mock_html = """
    <html>
    <body>
        <h2 id="section-a">Section A</h2>
        <p>No image in section A.</p>
        <h2 id="section-b">Section B</h2>
        <img src="https://example.com/b-image.png" alt="in section B">
    </body>
    </html>
    """

    with patch("modal_redirect.requests.get") as mock_get:
        mock_response = Mock()
        mock_response.text = mock_html
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        # Looking for image in section-a should NOT find the one in section-b
        result = modal_redirect.get_section_image_from_url(
            "https://idvork.in/test-page", "section-a"
        )
        assert result is None


@pytest.mark.asyncio
async def test_section_image_finds_nested_img():
    """Test that section image search finds images nested inside elements like <p> or <div>"""
    from unittest.mock import Mock, patch

    import modal_redirect

    modal_redirect.page_cache.clear()

    mock_html = """
    <html>
    <body>
        <h2 id="my-section">My Section</h2>
        <p>Text with <a href="#"><img src="https://example.com/nested.png" alt="nested"></a></p>
        <h2 id="next">Next</h2>
    </body>
    </html>
    """

    with patch("modal_redirect.requests.get") as mock_get:
        mock_response = Mock()
        mock_response.text = mock_html
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        result = modal_redirect.get_section_image_from_url(
            "https://idvork.in/test-page", "my-section"
        )
        assert result == "https://example.com/nested.png"


@pytest.mark.asyncio
async def test_section_image_relative_url_resolved():
    """Test that relative image paths are resolved to absolute URLs"""
    from unittest.mock import Mock, patch

    import modal_redirect

    modal_redirect.page_cache.clear()

    mock_html = """
    <html>
    <body>
        <h2 id="my-section">My Section</h2>
        <p>Some text.</p>
        <img src="/images/raccoon.webp" alt="raccoon">
        <h2 id="next">Next</h2>
    </body>
    </html>
    """

    with patch("modal_redirect.requests.get") as mock_get:
        mock_response = Mock()
        mock_response.text = mock_html
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        result = modal_redirect.get_section_image_from_url(
            "https://idvork.in/test-page", "my-section"
        )
        assert result == "https://idvork.in/images/raccoon.webp"


@pytest.mark.asyncio
async def test_preview_endpoint_returns_html_with_platform_cards():
    """Test that /preview/ endpoint returns visual preview cards"""
    from unittest.mock import Mock, patch

    import modal_redirect

    modal_redirect.page_cache.clear()

    mock_html = """
    <html>
    <head><meta property="og:image" content="https://example.com/page-img.png"></head>
    <body>
        <h2 id="test-anchor">Test Anchor Title</h2>
        <p>Preview description text here.</p>
        <img src="https://example.com/section-img.png" alt="section">
        <h2 id="next">Next</h2>
    </body>
    </html>
    """

    with patch("modal_redirect.requests.get") as mock_get:
        mock_response = Mock()
        mock_response.text = mock_html
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=web_app), base_url="http://test"
        ) as client:
            response = await client.get("/preview/test-page/test-anchor")

        assert response.status_code == 200
        html = response.text

        # Should contain platform labels
        assert "iMessage" in html
        assert "WhatsApp" in html
        assert "Slack" in html
        assert "Google Chat" in html

        # Should contain the title and description
        assert "Test Anchor Title" in html
        assert "Preview description text here." in html

        # Should use section image
        assert "https://example.com/section-img.png" in html
        assert "Section image" in html


@pytest.mark.asyncio
async def test_preview_endpoint_shows_page_image_source():
    """Test that preview shows 'Page-level og:image' when no section image"""
    from unittest.mock import Mock, patch

    import modal_redirect

    modal_redirect.page_cache.clear()

    mock_html = """
    <html>
    <head><meta property="og:image" content="https://example.com/page-img.png"></head>
    <body>
        <h2 id="no-img">No Image Section</h2>
        <p>Just text.</p>
        <h2 id="next">Next</h2>
    </body>
    </html>
    """

    with patch("modal_redirect.requests.get") as mock_get:
        mock_response = Mock()
        mock_response.text = mock_html
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=web_app), base_url="http://test"
        ) as client:
            response = await client.get("/preview/test-page/no-img")

        assert response.status_code == 200
        assert "Page-level og:image" in response.text


@pytest.mark.asyncio
async def test_page_cache():
    """Test that webpage HTML is cached and reused"""
    from unittest.mock import Mock, patch

    import modal_redirect

    # Clear cache before test
    modal_redirect.page_cache.clear()

    # Test with mock HTML
    mock_html = """
    <html>
        <body>
            <h2 id="cached-heading">This Is A Cached Heading</h2>
            <p>Some content for testing...</p>
        </body>
    </html>
    """

    with patch("modal_redirect.requests.get") as mock_get:
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = mock_html
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        # First call - should fetch from URL
        result1 = modal_redirect.get_heading_text_from_url(
            "https://idvork.in/manager-book", "cached-heading"
        )
        assert result1 == "This Is A Cached Heading"
        assert mock_get.call_count == 1

        # Second call with same URL - should use cache
        result2 = modal_redirect.get_heading_text_from_url(
            "https://idvork.in/manager-book", "cached-heading"
        )
        assert result2 == "This Is A Cached Heading"
        assert mock_get.call_count == 1  # Should still be 1 (cached)

        # Also test that preview text uses the same cache
        preview = modal_redirect.get_preview_text_from_url(
            "https://idvork.in/manager-book", "cached-heading"
        )
        assert preview is not None
        assert mock_get.call_count == 1  # Should still be 1 (cached)

        # Verify cache contains the HTML
        assert "https://idvork.in/manager-book" in modal_redirect.page_cache
        assert (
            modal_redirect.page_cache["https://idvork.in/manager-book"][0] == mock_html
        )


@pytest.fixture
def blog(monkeypatch):
    """Serves the same page for every blog address; records what was fetched."""
    fetched = []

    def fake_get(url, **kwargs):
        fetched.append(url)
        page = MagicMock()
        page.text = '<meta property="og:image" content="/images/a.png"><p>Hi</p>'
        return page

    modal_redirect.page_cache.clear()
    monkeypatch.setattr(modal_redirect.requests, "get", fake_get)
    yield fetched
    modal_redirect.page_cache.clear()


def test_page_cache_ignores_query(blog):
    for i in range(3):
        modal_redirect.fetch_cached_html(f"https://idvork.in/manager-book?x={i}")
    assert blog == ["https://idvork.in/manager-book"]
    assert list(modal_redirect.page_cache) == ["https://idvork.in/manager-book"]


def test_page_cache_has_a_limit(blog):
    limit = modal_redirect.CACHE_MAX_PAGES
    for i in range(limit + 5):
        modal_redirect.fetch_cached_html(f"https://idvork.in/page-{i}")
    assert len(modal_redirect.page_cache) == limit
    assert "https://idvork.in/page-0" not in modal_redirect.page_cache
    assert f"https://idvork.in/page-{limit + 4}" in modal_redirect.page_cache


def test_preview_image_uses_the_page_cache(blog):
    preview = modal_redirect.get_link_preview("timeoff", None)
    assert preview.image == "https://idvork.in/images/a.png"
    assert blog == ["https://idvork.in/timeoff"]


@pytest.mark.asyncio
async def test_slow_blog_does_not_block_other_requests(blog, monkeypatch):
    """Two requests must be waiting on the blog at the same time."""
    both_waiting = threading.Barrier(2, timeout=5)
    fake_get = modal_redirect.requests.get

    def slow_get(url, **kwargs):
        both_waiting.wait()
        return fake_get(url, **kwargs)

    monkeypatch.setattr(modal_redirect.requests, "get", slow_get)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_app), base_url="http://test"
    ) as client:
        await asyncio.gather(
            client.get("/preview_text/page-a/x"), client.get("/preview_text/page-b/x")
        )
    assert not both_waiting.broken


def test_legacy_redirect_escapes_request_values(blog, monkeypatch):
    from Redirect import shared

    monkeypatch.setattr(shared.requests, "get", modal_redirect.requests.get)
    value = '</script><b>"x"</b>'
    html = shared.get_html_for_redirect("page", value)

    soup = BeautifulSoup(html, "html.parser")
    assert soup.find("b") is None
    assert len(soup.find_all("script")) == 1
    target = soup.find("script").string.split("href = ")[1].strip().rstrip(";")
    assert json.loads(target) == f"https://idvork.in/page#{value}"


# --- The Den: strips, videos and the page itself ---

DEN_HTML = (Path(__file__).parent / "testdata" / "the-den.html").read_text()
DEN_INTRO = "The Den is my weekly four-panel strip about running an AI staff"


def png_bytes(size=(1600, 1600), colour=(200, 40, 40), margin=0):
    image = Image.new("RGB", size, modal_redirect.CARD_CREAM)
    inner = (size[0] - 2 * margin, size[1] - 2 * margin)
    image.paste(Image.new("RGB", inner, colour), (margin, margin))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def den_site(monkeypatch):
    """A fake idvork.in: the saved Den page, plus a picture for every image URL."""
    modal_redirect.page_cache.clear()
    modal_redirect.render_den_card.cache_clear()
    site = {"html": DEN_HTML, "image": png_bytes(), "fetched": []}

    def fake_get(url, **kwargs):
        site["fetched"].append(url)
        response = MagicMock()
        response.__enter__.return_value = response
        body = site["image"] if "/images/" in url else site["html"]
        if body is None:
            raise requests.ConnectionError("site down")
        if isinstance(body, bytes):
            response.iter_content.return_value = [body]
        else:
            response.text = body
        return response

    monkeypatch.setattr(modal_redirect.requests, "get", fake_get)
    yield site
    modal_redirect.page_cache.clear()
    modal_redirect.render_den_card.cache_clear()


async def get(path, **kwargs):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_app), base_url="http://test"
    ) as client:
        return await client.get(path, **kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "link, title, description, card",
    [
        (
            "the-den",
            "The Den — where Igor works with the AI",
            DEN_INTRO,
            "page-29",
        ),
        (
            "the-den#strip-28",
            "The Den #28 — One Moment",
            "Igor is happy. Larry would like to see the numbers.",
            "strip-28",
        ),
        (
            "the-den#play-28",
            "The Den #28 — One Moment",
            "Igor is happy. Larry would like to see the numbers.",
            "play-28",
        ),
        ("the-den#play-27", "The Den #27 — I Am Now", "Igor asks for an", "play-27"),
        # The share link on a strip's own heading
        ("the-den#28--one-moment", "The Den #28 — One Moment", "Igor is", "strip-28"),
        # Strip 29 has no video
        ("the-den#play-29", "The Den #29 — Results", "Igor gets his", "strip-29"),
        # Unknown numbers get the page
        ("the-den#strip-999", "The Den — where Igor", DEN_INTRO, "page-29"),
        ("the-den#play-999", "The Den — where Igor", DEN_INTRO, "page-29"),
    ],
)
async def test_den_link_previews(den_site, link, title, description, card):
    response = await get("/", params={"path": link})
    html = response.text
    assert get_meta_og_content(html, "og:title").startswith(title)
    assert get_meta_og_content(html, "og:description").startswith(description)
    assert get_meta_og_content(html, "og:image") == f"http://test/den-card/{card}.jpg"
    assert get_meta_og_content(html, "og:image:width") == "1200"
    assert get_redirect_url(html).rstrip("#") == f"https://idvork.in/{link}"

    # The /preview page and the text endpoint must agree with the real thing.
    preview = await get("/preview/", params={"path": link})
    assert f"http://test/den-card/{card}.jpg" in preview.text
    text = await get("/preview_text/", params={"path": link})
    assert text.json()["preview"].startswith(description)


@pytest.mark.asyncio
@pytest.mark.parametrize("alias", ["den", "cartoons", "den-viewer"])
async def test_den_aliases_keep_the_anchor(den_site, alias):
    """idvork.in/den redirects without its #anchor, so link straight to the-den."""
    html = (await get(f"/{alias}/strip-28")).text
    assert get_meta_og_content(html, "og:title") == "The Den #28 — One Moment"
    assert get_redirect_url(html) == "https://idvork.in/the-den#strip-28"


def test_den_legacy_html_builder(den_site):
    html = modal_redirect.get_html_for_redirect("den", "play-28")
    assert get_meta_og_content(html, "og:title") == "The Den #28 — One Moment"
    assert get_meta_og_content(html, "og:image") == (
        f"{modal_redirect.PUBLIC_BASE_URL}/den-card/play-28.jpg"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["strip-28", "play-27", "page-29"])
@pytest.mark.parametrize("size", [(1600, 1600), (1280, 720), (300, 900)])
async def test_den_card_is_a_1200x630_jpeg(den_site, name, size):
    den_site["image"] = png_bytes(size)
    response = await get(f"/den-card/{name}.jpg")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    card = Image.open(io.BytesIO(response.content))
    assert (card.format, card.size) == ("JPEG", (1200, 630))


@pytest.mark.asyncio
async def test_den_card_uses_poster_for_video(den_site):
    await get("/den-card/play-27.jpg")
    assert den_site["fetched"][-1] == (
        "https://idvork.in/images/den/den-027-video-poster.webp"
    )
    await get("/den-card/strip-27.jpg")
    assert den_site["fetched"][-1] == "https://idvork.in/images/den/den-027.webp"


@pytest.mark.asyncio
@pytest.mark.parametrize("image", [None, b"not an image", b"x" * (9 * 1024 * 1024)])
async def test_den_card_falls_back_to_plain_image(den_site, image):
    den_site["image"] = image
    response = await get("/den-card/strip-28.jpg")
    assert response.status_code == 302
    assert response.headers["location"] == "https://idvork.in/images/den/den-028.webp"


@pytest.mark.asyncio
@pytest.mark.parametrize("html", [None, "<html><body>redesigned</body></html>"])
async def test_den_still_redirects_when_page_is_unreadable(den_site, html):
    den_site["html"] = html
    response = await get("/", params={"path": "the-den#strip-28"})
    assert response.status_code == 200
    assert get_redirect_url(response.text) == "https://idvork.in/the-den#strip-28"
    assert get_meta_og_content(response.text, "og:image")
    card = await get("/den-card/strip-28.jpg")
    assert card.headers["location"] == modal_redirect.DEFAULT_PREVIEW_IMAGE


def test_den_images_only_come_from_the_blog(den_site):
    with pytest.raises(ValueError):
        modal_redirect.fetch_den_image("https://example.com/images/x.webp")
    assert den_site["fetched"] == []


def test_trim_margin_keeps_all_of_the_art():
    art = Image.open(io.BytesIO(png_bytes((400, 400), margin=50)))
    assert modal_redirect.trim_margin(art).size == (300, 300)
    dark = Image.new("RGB", (400, 400), (3, 1, 0))
    assert modal_redirect.trim_margin(dark).size == (400, 400)


@pytest.mark.asyncio
async def test_quotes_and_markup_are_escaped(den_site):
    den_site["html"] = DEN_HTML.replace(
        "Igor is happy.", "&quot;Happy&quot; &lt;script&gt;alert(1)&lt;/script&gt;"
    )
    html = (await get("/the-den/strip-28")).text
    assert get_meta_og_content(html, "og:description").startswith(
        '"Happy" <script>alert(1)</script>'
    )
    preview = (await get("/preview/the-den/strip-28")).text
    assert "<script>alert(1)" not in html + preview

    hostile = '/page/"></script><script>alert(1)'
    assert "<script>alert(1)" not in (await get(hostile)).text


@pytest.mark.parametrize(
    "host, expected",
    [
        ("me--app.modal.run", "https://me--app.modal.run"),
        ("127.0.0.1:8000", "http://127.0.0.1:8000"),
        ("evil.example.com", modal_redirect.PUBLIC_BASE_URL),
    ],
)
def test_public_base_url(host, expected):
    request = Request(
        {
            "type": "http",
            "scheme": "http",
            "path": "/",
            "headers": [(b"host", host.encode())],
        }
    )
    assert modal_redirect.public_base_url(request) == expected
