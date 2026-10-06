"""pabel_client/recompose.py: rebuilding a protected PDF client-side.

This is the only module in the package that knows a document format, and it
exists because the server deliberately does not - so the tests that matter
most here are the ones proving it stays out of the way for everything else,
and degrades rather than failing when it cannot do its job. A read that was
correctly access-controlled must never come back as an error because a
convenience copy could not be built.
"""

import base64
import json

import pytest

from pabel_connector.pabel_client import recompose


def section(text, accessible=True):
    return {"name": "s", "accessible": accessible, "text": text}


def pdf_result(*payloads, denied=0):
    sections = [section(json.dumps(p)) for p in payloads]
    sections += [section("[ACCESS DENIED]", accessible=False)] * denied
    return {"sections": sections}


def test_a_text_document_is_not_mistaken_for_a_pdf():
    result = {"sections": [section("Ordinary prose, not JSON at all.")]}
    assert recompose.looks_like_pdf(result) is False
    assert recompose.write_pdf(result, None) == (None, None, "not a protected PDF")


def test_json_that_is_not_the_pdf_format_is_not_claimed_either():
    # A future format could also carry JSON payloads; only abe_pdf is ours.
    result = {"sections": [section(json.dumps({"kind": "layout"}))]}
    assert recompose.looks_like_pdf(result) is False


def test_denied_sections_do_not_stop_recognition():
    result = pdf_result({"abe_pdf": 2, "kind": "layout", "pdf": ""}, denied=3)
    assert recompose.looks_like_pdf(result) is True


def test_a_document_with_nothing_readable_is_not_a_pdf():
    result = {"sections": [section("[ACCESS DENIED]", accessible=False)]}
    assert recompose.looks_like_pdf(result) is False


def test_no_readable_layout_is_reported_as_entitlement_not_failure():
    """A caller entitled to regions but not the layout cannot see even the
    redacted page. That is the access control working, so the reason says so
    rather than suggesting something broke."""
    result = pdf_result({"abe_pdf": 2, "kind": "region", "page": 0,
                         "clip": [0, 0, 1, 1], "pdf": ""})
    path, text, reason = recompose.write_pdf(result, None)
    assert (path, text) == (None, None)
    assert "cannot see even the redacted document" in reason


def test_a_broken_payload_degrades_instead_of_raising(tmp_path):
    """The read already succeeded by this point; the copy is a convenience."""
    result = pdf_result({"abe_pdf": 2, "kind": "layout", "pdf": "not-base64!!"})
    path, text, reason = recompose.write_pdf(result, tmp_path)
    assert (path, text) == (None, None)
    assert reason and "could not rebuild" in reason or "PyMuPDF" in reason


def test_rebuilds_a_real_pdf_and_extracts_its_text(tmp_path):
    """The end-to-end shape: a layout plus one region, rebuilt into a PDF,
    with the same content also available as text for agents that cannot open
    one."""
    pymupdf = pytest.importorskip("pymupdf")

    def one_page(message):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.insert_text((20, 50), message)
        data = doc.tobytes()
        return base64.b64encode(data).decode("ascii")

    result = pdf_result(
        {"abe_pdf": 2, "kind": "layout", "pdf": one_page("PUBLIC SPINE")},
        {"abe_pdf": 2, "kind": "region", "page": 0, "clip": [10, 90, 290, 150],
         "pdf": one_page("RELEASED REGION")},
        denied=2,
    )

    path, text, reason = recompose.write_pdf(result, tmp_path)

    assert reason is None
    assert path.exists() and path.suffix == ".pdf"
    assert "PUBLIC SPINE" in text
    assert "RELEASED REGION" in text
