"""Rebuild a protected PDF from what the server released.

This is the one place in this package that knows a document *format*. The
server deliberately does not: `server/document.py` carries only whether a
payload is gated, never what it contains, which is why ABEditor could invent
its protected-PDF layout without a server change. Recomposition still has to
happen somewhere, though - a model handed base64 page fragments and region
rectangles can do nothing with them - so it happens here, on the client,
where a PDF parser is not sitting in the same process as the ABE keys and
the authority.

The format (ABEditor's `abe_pdf: 2`): one ungated "layout" section carrying
the document with every protected region genuinely removed, plus one
"region" per area the caller was entitled to, each a one-page PDF to be
drawn back at its own rectangle, plus any "art" that crossed a region border
and is drawn underneath.

Sections still denied simply stay missing. That is the point: the output is
what this person, through this agent, may see - not the original with
something painted over it, which would still contain it.
"""

import base64
import json
import uuid

LAYOUT, REGION, ART = "layout", "region", "art"


def _payloads(result):
    """The readable sections' payloads, as dicts - or None if this is not a
    protected PDF at all. A text document's sections are prose, and json
    rejects them; that is not a failure, just a different document."""
    found = []
    for section in result.get("sections", []):
        if not section.get("accessible"):
            continue
        try:
            payload = json.loads(section["text"])
        except (ValueError, TypeError, KeyError):
            return None
        if not isinstance(payload, dict) or "abe_pdf" not in payload:
            return None
        found.append(payload)
    return found or None


def looks_like_pdf(result):
    return _payloads(result) is not None


def write_pdf(result, directory):
    """Write the recomposed PDF into `directory`.

    Returns (path, text, None) on success, or (None, None, reason) - never
    raises, because failing to rebuild a convenience copy must not turn a
    successful, correctly access-controlled read into an error.

    `text` is the rebuilt document's text, extracted here because the PDF
    alone is awkward to work from: Claude Code reads PDFs directly but caps a
    request at 20 pages, and the dossier this was built against is 45 - three
    paged reads to answer one question. Writing the text costs two lines and
    removes that. The PDF is the artifact a person opens; both carry the same
    released content, and what was denied is absent from each.
    """
    payloads = _payloads(result)
    if payloads is None:
        return None, None, "not a protected PDF"

    # Entitlement is settled before the dependency is: a caller who may not
    # see the layout deserves to be told that, not that a library is missing.
    layout = next((p for p in payloads if p.get("kind") == LAYOUT), None)
    if layout is None:
        # Not a malfunction: a caller entitled to no layout is a caller who
        # may not see even the redacted page.
        return None, None, ("no readable layout section - this caller cannot "
                            "see even the redacted document")

    try:
        import pymupdf
    except ImportError:
        return None, None, ("PyMuPDF is not installed, so the PDF could not "
                            "be rebuilt - install the 'pdf' extra "
                            "(pip install 'pabel-connector[pdf]')")

    regions = [p for p in payloads if p.get("kind") == REGION]
    art = [p for p in payloads if p.get("kind") == ART]

    try:
        doc = pymupdf.open(stream=base64.b64decode(layout["pdf"]), filetype="pdf")

        def place(payload, overlay):
            source = pymupdf.open(stream=base64.b64decode(payload["pdf"]),
                                  filetype="pdf")
            index = payload["page"]
            # The format documents 0-based pages; tolerate a 1-based writer
            # rather than failing a whole document on an off-by-one.
            if not 0 <= index < doc.page_count:
                index -= 1
            box = payload.get("clip") or payload.get("rect")
            doc[index].show_pdf_page(pymupdf.Rect(*box), source, 0, overlay=overlay)

        for payload in art:          # under the layout
            place(payload, overlay=False)
        for payload in regions:      # over it
            place(payload, overlay=True)

        path = directory / f"{uuid.uuid4().hex}.pdf"
        doc.save(str(path), garbage=3, deflate=True)
        text = "\n".join(page.get_text() for page in doc).strip()
    except Exception as e:                      # noqa: BLE001 - see docstring
        return None, None, f"could not rebuild the PDF: {type(e).__name__}: {e}"

    return path, text, None
