# How extraction decides

Extraction is hybrid: plain HTTP first, browser only when the page needs it.
The flow below is the one implemented in `app/extract.py`.

## Decision flow

1. **Domain override / request wins.** A matching `extract.domain_overrides`
   entry or request parameters (`force_render`, `wait_for`) can send the URL
   straight to the browser. Request-level values beat the override.
2. **Target and robots gates.** The outbound target policy
   (`extract.allow_private_targets`) is checked before any fetch, and
   `robots.txt` when `extract.respect_robots` is on. A refused target returns
   a `Blocked by policy` error; metadata endpoints are always refused.
3. **Documents.** PDF, DOCX, XLSX, PPTX and RTF (by URL extension or
   Content-Type) are extracted from raw bytes, never through the browser.
   If the bytes do not parse as the expected document, extraction falls back
   to the hybrid flow below.
4. **Static fetch.** Plain `httpx` GET, following redirects by hand so each
   hop is re-checked against the target policy. Transient statuses
   (429, 500, 502, 503, 504) get one short retry; a `Retry-After` header is
   honored only while it fits inside the request budget.
5. **Browser fallback triggers.** Any of these sends the page to the browser:
   - HTTP 403 or 429.
   - The static body looks like an anti-bot challenge page.
   - `needs_browser_render` fires (any one of):
     - SPA framework markers in the static HTML (React/Next/Vue/Angular/
       Svelte/Gatsby/YouTube shells).
     - Content density too low: at least 50 KB of HTML whose extracted text
       is at most `max(500, 1% of HTML)`.
     - A `<main>` element exists but holds at most 100 characters of visible
       text (a placeholder awaiting client-side rendering).
     - Extracted text below `extract.min_content_chars` (default 200).
6. **HTTP 401 fails clean.** A browser has no credentials to present either,
   so a 401 returns an error instead of burning a pool slot on a login page.
7. **Challenge handling.** Browser results run through the challenge
   detector (challenge page titles are the primary signal; a few structural
   markers are secondary). When a challenge is detected and
   `browser.fallback_solver` is on, the page is retried once with the
   Scrapling built-in solver (`method: "browser+solver"` on success).

## Native markdown negotiation

With `extract.prefer_markdown: true` (default), the static fetch asks for
`Accept: text/markdown` first. A server that implements markdown negotiation
and answers `text/markdown` has its body used directly as markdown
(`method: "markdown"`), skipping HTML conversion. Servers without
negotiation return `text/html` and the normal flow continues.

## Extract engines

The `readability` / `trafilatura` choice only applies once a page already
needs a browser render; it never forces one.

- `trafilatura`: the static path's extractor. Main-content markdown with
  headings, bold, lists and tables. The static path always uses it.
- `readability` (default): Mozilla Readability.js runs inside the rendered
  page and its article HTML is converted to markdown. This keeps blocks that
  trafilatura's main-content heuristic drops as non-main (for example a
  product buybox), as structured markdown rather than plain text. Results
  from this path report `method: "browser+readability"`.

Output length is capped by `extract.max_content_chars`. A fetch or document
download is capped by `extract.max_download_bytes` (128 MiB).

## Documents

| Format | Detection | Parser |
|---|---|---|
| PDF | `.pdf` extension or `application/pdf` | Text layer only (PyMuPDF). Scanned PDFs with no text layer produce an error, not OCR output. |
| DOCX | `.docx` or its Office Open XML content type | Paragraphs and tables. |
| XLSX | `.xlsx` or its Office Open XML content type | Cell values per sheet, sheet titles as headings. |
| PPTX | `.pptx` or its Office Open XML content type | Text frames per slide. |
| RTF | `.rtf` or `application/rtf` / `text/rtf` | Stripped to plain text. |

Document results report `method: "pdf"` for PDFs and `"document"` for the
Office formats. When the URL has no document extension but the Content-Type
declares one, the parsers are tried in order until one succeeds.
