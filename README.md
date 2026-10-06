# PABEL — (**P**lugin **ABE** for **L**LM)

PABEL lets an AI coding agent read CP-ABE-encrypted documents on a person's
behalf, decrypting only the sections that **both** the person's attributes
*and* the calling agent installation's attributes together satisfy.

The agent never sees ciphertext and never decrypts anything itself. A direct
attempt to open an `.abe` file is blocked by a hook and transparently relayed
to an MCP server, which does the decryption and re-verifies both identities on
every single call.

A section encrypted under `sales and agent_claude_code` opens only for someone
holding `sales`, and only when they are working through a registered Claude
Code installation. Change either half and the section stays closed.

## Repository layout

| Path | What it is |
|---|---|
| `server/` | The MCP server: CP-ABE via OpenABE, Keycloak auth, PostgreSQL registry, audit log. Runs in a container. |
| `connector/` | `pabel-connector` — the client-side enforcement installed on each employee machine: one shared policy core plus a thin adapter per agent. |
| `demo/` | Encrypted fixtures to try the system on, plus their own README. |
| `connector/docs/` | `coverage-matrix.md` — which agents actually enforce this. |

Everything below is the complete path from an empty machine to a working
demo. Follow it in order; each part assumes the previous one finished.

---

# Part 1 — Deploy the server

## 1.1 Prerequisites

- **Rancher Desktop** with the **containerd** engine, so `nerdctl` is on
  PATH. This project uses `nerdctl`, never `docker`.
- **Python 3.10+** on the host, for the admin scripts.
- About **15 GB of disk** and **20–30 minutes** for the first image build: the
  Dockerfile compiles OpenABE from source for Linux, because the fork's
  prebuilt `oabe_*.exe` binaries are Windows-only.

You do **not** need OpenABE installed on the host. Every cryptographic
operation happens inside the container.

## 1.2 Configure secrets

```bash
cd server
cp .env.example .env
```

Open `.env` and replace every `REPLACE_WITH_...` placeholder and every demo
password with real random values. Generate each one with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(24))"
```

One thing is easy to get wrong: `POSTGRES_PASSWORD` and the password embedded
in `PABEL_DB_DSN` must **match**. They are two places holding one value.

No agent client secret belongs in this file. Installation credentials are
minted at runtime, one per employee, by §2.

## 1.3 Install the host dependencies

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
```

## 1.4 Bootstrap

One command does the whole first-time sequence, in an order that is not
obvious and that fails quietly when done wrong:

```bash
.venv/Scripts/python admin.py bootstrap
```

It prints six steps:

| Step | What happens |
|---|---|
| 1/6 | `realm-org.json` is generated from `realm-org.template.json` + `.env`. The template is committed; the filled-in realm, holding real secrets, is gitignored. |
| 2/6 | `nerdctl compose up -d --build` builds the MCP server image and starts all three containers: Keycloak, PostgreSQL, mcp-server. |
| 3/6 | Waits until Keycloak actually serves the realm (up to 180 s on a cold start). |
| 4/6 | Declares `abe_attributes` on the Keycloak user profile, **admin-edit only** — so no user can grant themselves an attribute. |
| 5/6 | Creates the PostgreSQL schema: `agents`, `agent_installations`, `agent_keys`, `audit_log`. |
| 6/6 | Creates the ABE authority **inside the container** — see §1.5, this is the step that matters most. |

Check the result:

```bash
.venv/Scripts/python admin.py status
```

You should see three running containers, both authority files present, four
database tables, and no agents yet.

The Keycloak console is at <http://localhost:8080> (`admin` plus whatever you
set as `KC_BOOTSTRAP_ADMIN_PASSWORD`). The MCP server listens on
<http://localhost:8001>.

## 1.5 The ABE test authority — how it is created, and how it is used

This is the root of trust for the whole system, so it is worth understanding
rather than just running.

### What it is

Two files, in `server/authority/`:

| File | What it is | Who may hold it |
|---|---|---|
| `org.mpk.cpabe` | **Master public key** (~747 bytes). Needed to encrypt documents and to run key generation. | Not secret. |
| `org.msk.cpabe` | **Master secret key** (~283 bytes). Mints a decryption key for any attribute set whatsoever. | **Whoever holds this bypasses every policy in the system.** The server container is the only thing that touches it. |

Both are gitignored, so a fresh clone has no authority and step 6/6 builds one
from scratch.

### How it is created

Step 6/6 runs, **inside the mcp-server container**:

```bash
nerdctl compose exec -T mcp-server python -c "import abe; abe.setup_authority()"
```

which shells out to OpenABE's own CLI, with `server/authority/` as the working
directory:

```
oabe_setup -s CP -p org
```

`-s CP` selects CP-ABE (ciphertext-policy: the policy lives in the ciphertext,
the attributes live in the key). `-p org` is the authority name, which is why
every file is called `org.*`. The container writes into `/app/authority`, which
`compose.yml` bind-mounts to `server/authority/` on the host — so the files
land on your disk even though the container made them.

**Why inside the container, and not on the host.** The container's Linux
OpenABE build and a Windows build on the host serialise the master key
differently. An authority created on the host is rejected by the container with
`caught exception: Invalid function input`, while `authority_exists()` still
reports `True`, because that only checks the public `mpk`. The failure then
surfaces far away, as a keygen error on the first document read. The authority
must be made by the same build that will consume it. That single trap is the
main reason `admin.py` exists at all.

### How it is used

The authority is never sent anywhere. It is read only by the server, for two
operations:

**Key generation**, once per `(person, agent installation)` pair, on first use:

```
oabe_keygen -s CP -p org -i "ceo|executive|security|agent_claude_code" -o <tmp>
```

The attribute string is the union of the person's `abe_attributes` from
Keycloak and the agent product's own attribute. The resulting key is cached in
PostgreSQL (`agent_keys`), never left on disk — `abe.keygen()` deletes the temp
file in a `finally` block.

**Decryption**, once per section, per request:

```
oabe_dec -s CP -p org -k <key> -i <section-ciphertext> -o <plaintext>
```

A section whose policy the combined key does not satisfy simply fails to
decrypt and comes back as `[ACCESS DENIED]`. This is the point worth stating in
a review: **access control here is cryptographic, not a filter.** The server
does not decide to withhold a section — it is unable to open it.

### Rebuilding it from zero

Deliberate, and destructive:

```bash
rm -rf server/authority/
.venv/Scripts/python admin.py bootstrap
```

A new master key **cannot decrypt a single document encrypted under the old
one**. Every existing `.abe` file — including everything in `demo/` —
becomes permanently unreadable. Because `oabe_setup` overwrites without asking,
`bootstrap` now skips step 6/6 when an authority is already present and tells
you so; deleting the directory is the only way to force a new one.

### One thing this authority cannot do

The server is **decrypt-only**. It never runs `oabe_enc`. Producing `.abe`
documents is the deploying company's own job, with its own tooling (ABEditor),
using the *same* authority's `org.mpk.cpabe`. There is no write path here, by
design: `server/abe.py` wraps `oabe_setup`/`oabe_keygen`/`oabe_dec` and never
`oabe_enc`.

## 1.6 Test accounts

The realm template ships three users. Their passwords are whatever you set in
`.env` (`ALICE_PASSWORD`, `BOB_PASSWORD`, `CHARLIE_PASSWORD`).

| User | `abe_attributes` | Agent roles held |
|---|---|---|
| **alice** | `ceo`, `executive`, `security` | `agent_claude_code_user`, `agent_opencode_user` |
| **bob** | `hr`, `sales`, `marketing` | `agent_claude_code_user`, `agent_opencode_user` |
| **charlie** | `dev`, `risk`, `executive` | `agent_opencode_user` |

Two separate mechanisms are at play, and keeping them apart explains most
"why can't I read this" questions:

- **`abe_attributes`** become part of the ABE key, so they decide which
  sections can open. Admin-editable only.
- **An agent role** (`agent_<name>_user`) decides whether that person may use
  that agent *at all*. Without the role, the agent contributes no attribute,
  so any policy naming it fails. There is no deny-list to maintain: not
  holding the role is the denial.

A worked example, because this is the single most common confusion: a section
sealed under `sales and agent_opencode` opens for bob only while he is working
through opencode. Drop his `agent_opencode_user` role and the same section
closes — `sales` was never the missing half. Grant or revoke with:

```bash
python admin.py grant opencode --to bob
```

Attributes use plain role names (`hr`, `dev`, `ceo`) and agent names
(`agent_claude_code`, `agent_opencode`, `agent_codex`). There are no
`livello=N` or `ruolo_x` attributes; if you find them referenced anywhere,
that text is stale.

The template also declares the three agent roles themselves
(`agent_claude_code_user`, `agent_opencode_user`, `agent_codex_user`), so they
exist before any agent is onboarded. It declares **no** agent clients and no
client secrets: installations are created at runtime by §2, which mints the
Keycloak client and its database row together.

**One consequence to plan around.** Keycloak runs `start-dev` here, with its
database inside the container and no volume. Removing that container destroys
every installation client created at runtime, while the `agent_installations`
rows in PostgreSQL survive and go on pointing at clients that no longer exist.
After replacing the Keycloak container, re-run `admin.py onboard` for each
agent product and redistribute the new credentials. The realm itself (users,
attributes, roles) comes back from the template automatically.

---

# Part 2 — Register an agent (admin, once per agent product)

```bash
.venv/Scripts/python admin.py onboard claude-code --grant-to alice,bob --label "alice's laptop"
```

In one step this: adds the `agents` row with attribute `agent_claude_code`,
creates the Keycloak realm role `agent_claude_code_user` if missing, grants it
to the named users, creates one installation (a Keycloak client plus its
PostgreSQL row), and prints the single line the employee needs:

```
pabel-connector install claude-code --client-id pabel-agent-claude-code-xxxx --client-secret yyyy
```

**The secret is shown once and never again.** Hand it over out of band.

Repeat `onboard` once per agent product (`opencode`, `cursor`, …). Both the
attribute and the role are derived from the agent id, so they cannot drift
apart between Keycloak and the database.

For a second employee on an existing product, create just an installation:

```bash
.venv/Scripts/python agents_admin.py create-installation claude-code --label "bob's laptop"
```

**One credential per agent, per machine.** Never reuse a pair across two agent
products — that would give them a shared identity, which is exactly what the
server's `resolve_agent()` exists to prevent.

---

# Part 3 — Install the plugin (on each employee machine)

## 3.1 Install the package

```bash
pip install -e connector
```

On Windows `pip install -e .` does not put `pabel-connector.exe` on PATH.
Either activate the venv or call it directly as
`.venv/Scripts/pabel-connector.exe`.

For the PDF demo, add the optional extra: `pip install -e "connector[pdf]"`.

## 3.2 Point it at the deployment

These four variables must be set in the shell that runs `install`, **and** in
whatever environment later runs the agent itself:

```powershell
$env:PABEL_KEYCLOAK_URL       = "http://localhost:8080"
$env:PABEL_KEYCLOAK_REALM     = "pabel"
$env:PABEL_KEYCLOAK_CLIENT_ID = "pabel"
$env:PABEL_SERVER_URL         = "http://localhost:8001/mcp"
```

Codex CLI and ChatGPT desktop are the exception: `install` writes these into
their own `config.toml`, so they need no persistent environment variable.

## 3.3 Wire up the agent

```bash
pabel-connector install claude-code --client-id <id> --client-secret <secret>
```

Or omit the name to pick several from a list, which prompts for each agent's
own credential separately.

Installs are **machine-wide by default**, and that is a security decision, not
a convenience one: the credential in `~/.pabel/` authenticates from anywhere,
so enforcement confined to one project folder stops applying the moment the
agent starts somewhere else — and missing wiring fails open, silently.
`--dir <path>` confines an install to one project and has to be asked for.

Then restart the agent, so it picks up the new hook configuration.

## 3.4 Log in as yourself

```bash
pabel-connector login
```

This opens your system browser at Keycloak's own login page, MFA included.
It is the *human* half of the identity check, entirely separate from the
installation credential from §3.3. **Both are required together** — neither
substitutes for the other, and the agent sees neither.

## 3.5 Check the wiring

```bash
pabel-connector doctor    # environment, login state, hook wiring
pabel-connector list      # every agent key and its verification status
```

---

# Part 4 — Verify it actually works

`demo/` holds the encrypted fixtures and its own
[README](demo/README.md), which covers what each file contains and — the part
that catches everyone — that they only decrypt under the authority they were
encrypted with.

Ask the agent to read the fixture:

> Read `demo/nexora-sales-report.abe` and summarise it. Then state explicitly
> which sections you could not access.

The second sentence matters. Without it a denied section is simply absent, and
you cannot tell a refusal from the document not containing that topic.

What a correct result looks like:

1. The agent's **direct** read is blocked, and a relayed, access-controlled
   result arrives in the same turn.
2. Sections the combined key cannot open read `[ACCESS DENIED]`.
3. Logging in as a different user changes which sections open — same file,
   same question, different answer.

Then confirm it from the server's own side, which is the evidence that cannot
be staged from the transcript:

```bash
nerdctl compose logs -f mcp-server          # live request log
cat server/state/audit.jsonl                # the accountability trail
```

Each audit row carries the `agent_id`, the user, and how many sections were
readable out of the total. **Treat an agent's own account of how it obtained
something as unverified narration; the audit trail is the record.**

## Everyday commands

```bash
python admin.py status                           # what exists, across all four stores
python admin.py grant opencode --to bob          # let bob use an agent
python agents_admin.py list-installations        # who has credentials
python agents_admin.py revoke-installation <id>  # kill one credential
python admin.py teardown --yes                   # destroy everything (irreversible)
```

---

# Which agents actually enforce this

Coverage is genuinely uneven, and "built to the vendor's documentation" is not
"confirmed against the real product". **Read
[`connector/docs/coverage-matrix.md`](connector/docs/coverage-matrix.md)
before trusting anything beyond Claude Code and opencode in a real rollout.**

| Agent | Status |
|---|---|
| Claude Code | **VERIFIED** |
| opencode | **VERIFIED** |
| GitHub Copilot (in VS Code) | **UNRELIABLE** — has relayed correctly, but the hook does not fire dependably |
| Cursor, GitHub Copilot CLI | UNVERIFIED — built to vendor docs, never tried live |
| Windsurf/Cascade | **DEGRADED** — can block, cannot deliver content to the model |
| Codex CLI, ChatGPT desktop | **MCP TOOLS ONLY** — zero enforcement, no hook exists |
| Cline, Continue.dev | **NO ADAPTER** |

One distinction runs through that table and is worth stating out loud: PABEL
identifies the **harness** (the product that owns the tool-call loop), never
the **model** reasoning inside it. A policy clause `agent_claude_code` is
satisfied by a Claude Code installation whether Opus or Sonnet is running in
it, and is *not* satisfied by a different harness driving that same model. The
unit of trust is the installed product plus the person using it.

# What this protects, and what it does not

**Enforced cryptographically.** A section opens only when the combined key
satisfies its policy. Keycloak is the source of truth for the person; the
admin-only PostgreSQL registries for which agent products exist and which
installations may act as them. Neither a user nor an agent can change any of
it through anything exposed here.

**Not protected:**

- **Whoever holds `org.msk.cpabe` bypasses everything.** It is the one real
  skeleton key in the system.
- **A decrypted copy on disk is an ordinary file.** Once
  `materialize_document` writes one, PABEL no longer governs it: no
  re-verification, no write protection, no revocation. A `SessionEnd` hook
  deletes materialized copies, bounding the exposure to one session. The
  server is deliberately stateless about documents.
- **An employee can delete the hook from their own config.** The one real
  mitigation is Claude Code's enterprise managed-settings layer
  (`allowManagedHooksOnly` plus a `managed-mcp.json` in exclusive-control
  mode), generated by `pabel-connector generate-managed-settings` and deployed
  by `connector/deploy/Deploy-ManagedSettings.ps1`. Claude Code only today.
- **A harness with no hook cannot be enforced**, only offered MCP tools it may
  choose not to call. See the table above.
- **The plaintext source must not sit next to the ciphertext.** If it does, an
  agent can read the original and the demo proves nothing.

# Things to know before you trust a result

Not bugs — properties of the design that surprise people.

**Replacing the Keycloak container invalidates every installation
credential.** It runs `start-dev` with its database inside the container and no
volume, while the `agent_installations` rows in PostgreSQL survive on their own
volume. Re-run `admin.py onboard` per agent product afterwards and redistribute
the credentials. Users, attributes and roles come back from the template on
their own.

**Re-running `bootstrap` will not rebuild the ABE authority, on purpose.** It
skips that step when one is already present, because `oabe_setup` overwrites
without asking and a new master key cannot decrypt anything encrypted under the
old one. Forcing a new authority means deleting `server/authority/` first and
accepting that every existing `.abe` file is gone — see §1.5.

**The hook detects targets by the `.abe` extension and, secondarily, by a path
containing `documents`.** The fixtures live in `demo/`, so only the extension
check applies there. That is the check that actually matters, and the one that
protects documents kept anywhere else on disk; the folder-name rule is a
convenience net, deliberately not broadened to common words like `demo` because
this hook is installed machine-wide.

**Coverage is uneven and "built to vendor docs" is not "verified".** Only
Claude Code and opencode are confirmed end-to-end. See
[`connector/docs/coverage-matrix.md`](connector/docs/coverage-matrix.md) before
a real rollout.

**An agent's account of what it did is not evidence.** The record is
`server/state/audit.jsonl`. A transcript can describe a decryption that never
happened; the audit trail cannot.
