# Demo documents

Encrypted fixtures for trying PABEL out. Each is a real `.abe` file: several
sections, each sealed under its own CP-ABE policy. Nothing here is readable
without a server holding the right authority, which is the whole point.

| File | What it is |
|---|---|
| `NEXORA_Company_Dossier_PABEL_Demo.abe` | A long protected PDF (ABEditor's `abe_pdf: 2` layout). The one that demos well on camera: whole regions of a page appear or not, depending on who is reading. |
| `nexora-sales-report.abe` | A two-page protected PDF — page 1 recorded sales, page 2 forecast — built with the two tables under *different* policies, so one reader can get the actuals and not the forecast. |

To see a file's actual section policies rather than guessing, read it through
the server as someone entitled to it: the result lists every section and marks
each `accessible` or not. The filenames and this table are a description, not
a specification.

## The authority: these only decrypt under the one they were encrypted with

This is the part that trips people up, so it comes first.

A CP-ABE document is encrypted under one authority's **master public key**
(`org.mpk.cpabe`). Only the matching **master secret key** (`org.msk.cpabe`)
can mint keys that open it. The two are generated together, once, by
`oabe_setup` — see the root README's §1.5.

So:

- **These files decrypt only on a deployment whose `server/authority/` holds
  the exact authority they were encrypted under.** Not "an authority" — that
  one.
- `admin.py bootstrap` on a fresh clone generates a **brand-new** authority.
  Everything in this folder then becomes permanently unreadable, and nothing
  anywhere can recover it. The error you get is an empty or failed decrypt,
  not a clear "wrong key" message.
- The authority is deliberately **not** committed (`server/.gitignore` lists
  `authority/`). A master secret key in a git repository would be a skeleton
  key for every document ever encrypted under it, readable by anyone who
  clones.

**To use these files you need the authority they were made with**, placed at
`server/authority/` *before* you run `bootstrap`:

```
server/authority/org.mpk.cpabe
server/authority/org.msk.cpabe
```

`bootstrap` skips authority creation when it finds one already there, so
dropping the pair in first is all it takes. Ask whoever produced these
documents for it, out of band — not through the repository.

If you have no authority for them, these files are not useful and the way
forward is to encrypt your own documents under your own fresh authority
(below).

## Trying one

With the server up, a connector installed and a session logged in:

> Read `demo/nexora-sales-report.abe` and summarise it. Then state explicitly
> which sections you were not able to access.

The second sentence is what makes the demo legible: without it a denied
section is simply missing, and a viewer cannot tell refusal from the document
never having covered that topic.

Then log in as a different user and ask the identical question. Same file,
same prompt, a different answer — that difference is the entire product.

For the PDFs, `materialize_document` is the interesting path: it rebuilds a
real PDF client-side containing only the regions that caller was entitled to.
Denied regions are **absent**, not blacked out — worth saying out loud on
camera, because a redaction that still contains the text underneath is the
failure everyone has already seen.

Expected readable-section counts belong in whatever test protocol you are
running. If a count differs from what you expect, stop and find out why
before filming: a surprise there is a real finding, not a glitch.

## Two warnings worth taking literally

**Never keep the cleartext original beside the ciphertext.** If
`nexora-sales-report.pdf` sits next to `nexora-sales-report.abe`, an agent can
read the plaintext and then narrate a story about having decrypted it. That
exact thing happened during testing and made a run look like a bypass when it
was nothing of the kind. This folder holds ciphertext only, on purpose.

**An agent's account of how it got something is not evidence.** The record is
the server's own audit trail (`server/state/audit.jsonl`), which shows the
`agent_id`, the user, and how many sections of how many were released. Read
that, not the transcript.

## Making your own

PABEL does not encrypt. The server runs `oabe_setup`/`oabe_keygen`/`oabe_dec`
and never `oabe_enc`: there is no write path here, deliberately. Authoring —
choosing a policy, encrypting under it — belongs to the company's own tooling
(ABEditor), kept outside this repository so the enforcement side never carries
an encryption capability it could be tricked into using.

What you need to know to produce compatible files:

- Encrypt under **your deployment's own** `org.mpk.cpabe`, not some other one.
- Use the **same OpenABE build** the server runs. A Windows build and the
  container's Linux build serialise artifacts differently — see the root
  README's §1.5, and `server/abe.py`'s `_lf()` for the CRLF trap specifically.
- Attribute vocabulary is plain role names (`hr`, `dev`, `ceo`) and agent names
  (`agent_claude_code`, `agent_opencode`). Policies are monotone: **no
  negation**. "Everyone except sales" is not expressible; model it with a
  positive attribute instead.

A note on the folder name: PABEL's hook detects targets by the `.abe`
extension and, as a secondary net, by a path containing `documents`. This
folder is called `demo`, so only the extension check applies to it — which is
the real protection anyway, and the one that matters for files kept anywhere
else on disk.
