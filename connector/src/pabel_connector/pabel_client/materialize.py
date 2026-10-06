"""Local, one-shot materialized copies of a read_document result. Deliberately
NOT kept fresh after being written: once on disk, a copy is an ordinary local
file PABEL no longer governs - no re-verification on later access, no write
protection, no tracking of the source it came from. The only guarantee this
module provides is disposal (purge_all(), called unconditionally by Claude
Code's SessionEnd hook - see adapters/claude_code.py), not staleness detection.

This is a deliberate scope decision, not an oversight: real mid-session
freshness enforcement would need the server to start keeping a document store
of its own (today explicitly stateless) plus an always-on local process able to
receive a push notification even between sessions (nothing like that exists in
this package - every process here is short-lived: the hook runs once per tool
call, this MCP server runs only for one session's duration).

The mitigation is bounding a copy's lifetime instead: purge_all() runs
unconditionally on SessionEnd, whatever the termination reason.
"""

import json
import os
import shutil
import uuid
from pathlib import Path

from . import recompose
from .relay import read_document_with_login_async

CACHE_ROOT = Path(os.environ.get("PABEL_PLUGIN_DATA_DIR") or Path.home() / ".pabel") / "materialized"


def cache_dir(agent_id: str) -> Path:
    """Per-agent-product subdirectory - never shared across products
    installed side by side on the same machine (same reasoning as
    agent_session.py's own per-product credential keying): two different
    products' combined ABE keys can legitimately decrypt different sections
    of the same source document, so mixing their output in one namespace
    would be a correctness risk, not just tidiness."""
    return CACHE_ROOT / agent_id


async def create_async(source_path: str, name: str, agent_id: str) -> dict:
    """Read `source_path` through the normal relay (full re-verification of
    both the human session and this installation's credential, same as any
    other read) and write the result locally under this agent product's own
    cache directory.

    A protected PDF is rebuilt into a real PDF containing exactly the regions
    this caller was entitled to (see recompose.py), with its text written
    beside it as a fallback for agents whose file reading cannot open a PDF -
    a per-harness fact, like hooks. Anything else is written as the JSON
    result.

    The JSON is written either way: it carries the section list and the
    denials, which neither the PDF nor the text can show, since a denied
    region is simply not present in them.

    Returns {"materialized_path", "format", "result"}, plus "text_path" and
    "result_path" when a PDF was rebuilt, and "recompose_note" when one was
    recognized but could not be."""
    result = await read_document_with_login_async(source_path, name, agent_id)
    directory = cache_dir(agent_id)
    directory.mkdir(parents=True, exist_ok=True)

    json_path = directory / f"{uuid.uuid4().hex}.json"
    json_path.write_text(json.dumps(result, indent=2), encoding="utf-8")

    response = {"materialized_path": str(json_path), "format": "json",
                "result": result}
    if not recompose.looks_like_pdf(result):
        return response

    pdf_path, text, reason = recompose.write_pdf(result, directory)
    if pdf_path is None:
        # Still a successful, correctly access-controlled read - say why the
        # convenience copy is missing rather than failing the call.
        response["recompose_note"] = reason
        return response

    text_path = pdf_path.with_suffix(".txt")
    text_path.write_text(text or "", encoding="utf-8")
    response.update(materialized_path=str(pdf_path), format="pdf",
                    text_path=str(text_path), result_path=str(json_path))
    return response


def purge_all(agent_id: str) -> None:
    """Delete every materialized copy for this agent product - called
    unconditionally on SessionEnd, regardless of the termination reason.
    Best-effort: never raises on a missing or locked directory."""
    shutil.rmtree(cache_dir(agent_id), ignore_errors=True)
