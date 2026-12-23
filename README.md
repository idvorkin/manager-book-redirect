# The manager book redirect

A URL redirect service for [idvork.in](https://idvork.in/). When you share a blog link, it generates rich link previews (og:title, og:description, og:image) scraped from the actual blog content, then redirects the browser to the real page.

## Usage

### Sharing a link with rich preview

Hover over any section heading on the blog and click the share icon to copy a rich share link to your clipboard.

![Share link on hover](docs/share-link-hover.png)

The blog generates a redirect URL (via `tinyurl.com/igor-blog`) that passes through this service. When someone clicks the shared link, the service scrapes the section's title, description, and image, embeds them as Open Graph metadata, and redirects to the actual blog page. This gives rich link previews in Slack, iMessage, Twitter, and other chat apps.

### Previewing how a link will look

Before sharing, you can see how the link will render across platforms:

```
https://tinyurl.com/igor-blog-preview?path={page}%23{anchor}
```

**Examples:**

- Preview the manager book: [tinyurl.com/igor-blog-preview](https://tinyurl.com/igor-blog-preview)
- Preview a section: [tinyurl.com/igor-blog-preview?path=manager-book%23managing-and-developing-people](https://tinyurl.com/igor-blog-preview?path=manager-book%23managing-and-developing-people)

The preview page shows the resolved `og:title`, `og:description`, and `og:image` metadata, along with mock-ups of how the link will render on each platform.

![Preview page screenshot](docs/preview-screenshot.png)

### Section-specific preview images

When you share a link with an anchor (e.g., `/manager-book/managing-and-developing-people`), the service automatically finds the first image within that section and uses it as the `og:image`. If no section image is found, it falls back to the page-level `og:image`.

For example, `managing-and-developing-people` contains a career conversation image — verify it at:
[tinyurl.com/igor-blog-preview?path=manager-book%23managing-and-developing-people](https://tinyurl.com/igor-blog-preview?path=manager-book%23managing-and-developing-people)

### The Den: strips and videos

Links to [The Den](https://idvork.in/the-den), the comic page, get a 1200x630 card: the whole strip next to its title, since chat apps crop square pictures and cut off the speech bubbles.

![Card for a Den video](docs/den-card.jpg)

| Link                                             | Preview                                              |
| ------------------------------------------------ | ---------------------------------------------------- |
| `the-den#strip-28` (or the strip's heading)      | That strip, its title and blurb                      |
| `the-den#play-28`                                | The video's poster with a play mark, title and blurb |
| `the-den`, or a strip number that does not exist | The newest strip, with the page's title and intro    |

Titles, blurbs and pictures are read from the live page, so a new strip needs no deploy. Cards are drawn on request at `/den-card/strip-28.jpg`, `/den-card/play-28.jpg` and `/den-card/page-29.jpg`. If a card can't be drawn, that address redirects to the plain picture. The font is Patrick Hand SC, in `fonts/` with its SIL Open Font License.

### Preview text API

```
https://idvorkin--igor-blog-fastapi-app.modal.run/preview_text/{page}/{anchor}
```

Returns scraped preview text as JSON (or plain text with `Accept: text/plain`).

---

## How it works

### Markdown anchor conversion

Markdown editors create a table of contents by changing headers to anchors. So `### Section title` becomes `https://base-url#section-title`.

### Redirect flow

The service converts a path to an HTML page with dynamic `og:title`, `og:description`, and `og:image`, then does a JS redirect to the real blog URL.

![UML rendered](https://www.plantuml.com/plantuml/proxy?idx=0&format=svg&src=https://raw.githubusercontent.com/idvorkin/manager-book-redirect/master/system-design.puml&c=1)

## Deployment

**Live service**: https://idvorkin--igor-blog-fastapi-app.modal.run

**Short URLs**:

- Share links: https://tinyurl.com/igor-blog
- Preview pages: https://tinyurl.com/igor-blog-preview

```bash
just deploy    # Deploy to Modal
just serve     # Run locally with Modal
just logs      # View deployment logs
```

### Legacy: Azure Functions (Deprecated)

The old Azure Functions service at https://idvorkin.azurewebsites.net is still available for backwards compatibility.

## Development Setup

This project uses `just` as a command runner and `uv` for Python environment and package management. Pre-commit hooks are configured for automated linting and formatting.

### Initial Setup

1.  Ensure you have `just` and `uv` installed.
    - `just`: See [installation instructions](https://github.com/casey/just#installation).
    - `uv`: See [installation instructions](https://github.com/astral-sh/uv#installation).
2.  Set up the Python virtual environment and install dependencies (defined in `pyproject.toml`):
    ```bash
    just install
    ```
3.  Activate the virtual environment:
    ```bash
    source .venv/bin/activate
    ```
4.  Install pre-commit hooks:
    ```bash
    pre-commit install
    ```

### Running Tests

- **Unit tests**: `just test`
- **E2E tests** (against deployed service): `just e2e-test`
- **All tests**: `just test-all`
- **Fast tests** (used by pre-commit): `just fast-test`

All tests run in parallel using `pytest-xdist`.

### Pre-commit Hooks

Pre-commit hooks run Ruff (Python), Biome (JSON), and Prettier (Markdown/HTML) automatically on commit. Run manually:

```bash
pre-commit run --all-files
```
