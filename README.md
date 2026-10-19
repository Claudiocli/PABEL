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

## Quickstart

There are **two roles**, and which machine you are typing on decides which
commands apply:

| Role | Where it runs | What it is |
|---|---|---|
| **Server** | one machine, once per deployment | the three containers: Keycloak, PostgreSQL, the MCP server |
| **Client** | every machine that runs an agent | `pabel-connector`: the hook, the credential, the relay |

Most of the time they are the **same machine**, and every URL below stays
`localhost`. They do not have to be: if the agent runs somewhere else, read
[Server and agents on different machines](#server-and-agents-on-different-machines)
before starting — three things change, and two of them fail silently.

Assumes Rancher Desktop (containerd engine, so `nerdctl` is on PATH) and
Python 3.10+. Everything below the horizontal rule explains these same steps
in the same order.

### Server side — once per deployment

**1. Deploy.**

```bash
cd server
cp .env.example .env                            # then fill in real passwords
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
.venv/Scripts/python admin.py bootstrap         # builds the image, starts 3 containers, creates the ABE authority
.venv/Scripts/python admin.py status            # three containers up, authority present
```

The first `bootstrap` compiles OpenABE from source and is slow. Run it before
you need it.

**2. Register an agent product and create one installation.**

```bash
.venv/Scripts/python admin.py onboard claude-code --grant-to alice,bob
```

This prints one `pabel-connector install …` line holding a `client_id` and a
`client_secret`. **The secret is shown once.** Hand it over out of band — it is
the only *secret* that has to travel from the server machine to the client one.

### Client side — on every machine that runs an agent

**3. Install the enforcement.**

```bash
pip install -e "connector[pdf]"
```

```powershell
# localhost only because the server is on this same machine. If it is not,
# every URL here is the server's address instead - e.g. http://192.168.1.27:8080
$env:PABEL_KEYCLOAK_URL       = "http://localhost:8080"
$env:PABEL_KEYCLOAK_REALM     = "pabel"
$env:PABEL_KEYCLOAK_CLIENT_ID = "pabel"
$env:PABEL_SERVER_URL         = "http://localhost:8001/mcp"
```

```bash
pabel-connector install claude-code --client-id <id> --client-secret <secret>
#   >>> restart the agent here, so it picks up the new hook <<<
pabel-connector login
pabel-connector doctor
```

**4. Try it.** Ask the agent:

> Read `demo/nexora-sales-report.abe` and summarise it. Then state explicitly
> which sections you could not access.

Then log in as a different user and ask the identical question. Same file,
same prompt, a different answer.

## Repository layout

| Path | What it is |
|---|---|
| `server/` | The MCP server: CP-ABE via OpenABE, Keycloak auth, PostgreSQL registry, audit log. Runs in a container. |
| `connector/` | `pabel-connector` — the client-side enforcement installed on each employee machine: one shared policy core plus a thin adapter per agent. |
| `demo/` | Encrypted fixtures to try the system on, plus their own README. |
| `connector/docs/` | `coverage-matrix.md` — which agents actually enforce this. |

---

# Deploying the server, in detail

## Prerequisites

- **Rancher Desktop** with the **containerd** engine, so `nerdctl` is on
  PATH. This project uses `nerdctl`, never `docker`.
- **Python 3.10+** on the host, for the admin scripts.
- Disk and patience for the first image build: the Dockerfile compiles OpenABE
  from source for Linux, because the fork's prebuilt `oabe_*.exe` binaries are
  Windows-only. The three final images come to roughly 1.1 GB, but the build
  stage that compiles OpenABE needs substantially more while it runs, and it
  is slow.

You do **not** need OpenABE installed on the host. Every cryptographic
operation happens inside the container.

## Secrets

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
minted at runtime, one per employee.

## What `bootstrap` actually does

One command does the whole first-time sequence, in an order that is not
obvious and that fails quietly when done wrong:

| Step | What happens |
|---|---|
| 1/6 | `realm-org.json` is generated from `realm-org.template.json` + `.env`. The template is committed; the filled-in realm, holding real secrets, is gitignored. |
| 2/6 | `nerdctl compose up -d --build` builds the MCP server image and starts all three containers: Keycloak, PostgreSQL, mcp-server. |
| 3/6 | Waits until Keycloak actually serves the realm (up to 180 s on a cold start). |
| 4/6 | Declares `abe_attributes` on the Keycloak user profile, **admin-edit only** — so no user can grant themselves an attribute. |
| 5/6 | Creates the PostgreSQL schema: `agents`, `agent_installations`, `agent_keys`, `audit_log`. |
| 6/6 | Creates the ABE authority **inside the container** — the step that matters most, below. |

`admin.py status` should then show three running containers, both authority
files present, four database tables, and no agents yet.

The Keycloak console is at <http://localhost:8080> (`admin` plus whatever you
set as `KC_BOOTSTRAP_ADMIN_PASSWORD`). The MCP server listens on
<http://localhost:8001>.

# The ABE authority — how it is created, and how it is used

This is the root of trust for the whole system, so it is worth understanding
rather than just running.

## What it is

Two files, in `server/authority/`:

| File | What it is | Who may hold it |
|---|---|---|
| `org.mpk.cpabe` | **Master public key** (~747 bytes). Needed to encrypt documents and to run key generation. | Not secret. |
| `org.msk.cpabe` | **Master secret key** (~283 bytes). Mints a decryption key for any attribute set whatsoever. | **Whoever holds this bypasses every policy in the system.** The server container is the only thing that touches it. |

Both are gitignored, so a fresh clone has no authority and step 6/6 builds one
from scratch.

## How it is created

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

## How it is used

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

## Rebuilding it from zero

Deliberate, and destructive:

```bash
rm -rf server/authority/
.venv/Scripts/python admin.py bootstrap
```

A new master key **cannot decrypt a single document encrypted under the old
one**. Every existing `.abe` file — including everything in `demo/` — becomes
permanently unreadable. Because `oabe_setup` overwrites without asking,
`bootstrap` skips step 6/6 when an authority is already present and says so;
deleting the directory is the only way to force a new one.

## One thing this authority cannot do

The server is **decrypt-only**. It never runs `oabe_enc`. Producing `.abe`
documents is the deploying company's own job, with its own tooling (ABEditor),
using the *same* authority's `org.mpk.cpabe`. There is no write path here, by
design: `server/abe.py` wraps `oabe_setup`/`oabe_keygen`/`oabe_dec` and never
`oabe_enc`.

# Test accounts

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
client secrets: installations are created at runtime, which mints the Keycloak
client and its database row together.

# Registering an agent (admin, once per agent product)

```bash
.venv/Scripts/python admin.py onboard claude-code --grant-to alice,bob --label "alice's laptop"
```

In one step this: adds the `agents` row with attribute `agent_claude_code`,
creates the Keycloak realm role `agent_claude_code_user` if missing, grants it
to the named users, creates one installation (a Keycloak client plus its
PostgreSQL row), and prints the single line the employee needs.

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

# Installing the plugin, in detail

On Windows `pip install -e .` does not put `pabel-connector.exe` on PATH.
Either activate the venv or call it directly as
`.venv/Scripts/pabel-connector.exe`. The `[pdf]` extra installs PyMuPDF, which
is what rebuilds a protected PDF into a readable one; without it a read still
succeeds but hands back JSON.

The four `PABEL_*` variables must be set in the shell that runs `install`,
**and** in whatever environment later runs the agent itself. Codex CLI and
ChatGPT desktop are the exception: `install` writes them into their own
`config.toml`, so they need no persistent environment variable.

Installs are **machine-wide by default**, and that is a security decision, not
a convenience one: the credential in `~/.pabel/` authenticates from anywhere,
so enforcement confined to one project folder stops applying the moment the
agent starts somewhere else — and missing wiring fails open, silently.
`--dir <path>` confines an install to one project and has to be asked for.

`pabel-connector login` opens your system browser at Keycloak's own login page,
MFA included. It is the *human* half of the identity check, entirely separate
from the installation credential. **Both are required together** — neither
substitutes for the other, and the agent sees neither.

# Server and agents on different machines

Nothing in the design assumes one host — the quickstart uses `localhost`
because that is the common case, not because it is required. Three things
change, and the first two give you no error message worth reading.

**1. Point the client at the server.** On each agent machine, the four
variables carry the server's address rather than `localhost`:

```powershell
$env:PABEL_KEYCLOAK_URL = "http://192.168.1.27:8080"
$env:PABEL_SERVER_URL   = "http://192.168.1.27:8001/mcp"
```

**2. Tell the server which address its clients use.** This is the one that
costs an afternoon. Keycloak stamps a token's `iss` claim with the hostname
**the browser used to log in**, and the MCP server compares it against
`KEYCLOAK_ISSUER_URL` with an exact string match. Log in via an IP while the
server still expects `localhost` and every call fails with a bare 401 on a
token that is otherwise perfectly valid. In `compose.yml`, under `mcp-server`:

```yaml
      KEYCLOAK_ISSUER_URL: http://192.168.1.27:8080
      PABEL_PUBLIC_URL:    http://192.168.1.27:8001
```

Leave `KEYCLOAK_URL: http://keycloak:8080` alone — that is the service name on
the compose network, which is how the container reaches Keycloak, a different
question from how clients do.

Then: **one hostname, everywhere.** If anyone logs in through `localhost` on
the server machine while everyone else uses the IP, their tokens carry a
different issuer and fail. Use the IP on both sides.

**3. Make the ports reachable.** Two independent obstacles, and fixing one
without the other still leaves you with a timeout:

- **The published ports are bound to loopback.** On Rancher Desktop under
  Windows, `netstat -an | findstr 8080` shows `127.0.0.1:8080` — unreachable
  from any other machine. The `0.0.0.0:` prefix in a compose `ports:` entry
  applies inside the WSL VM, not to what Windows exposes. The reliable fix is
  a host-side forward (admin):

  ```powershell
  netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport=8080 connectaddress=127.0.0.1 connectport=8080
  netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport=8001 connectaddress=127.0.0.1 connectport=8001
  ```

  It depends on the **IP Helper** service: with `iphlpsvc` stopped the rule is
  accepted and nothing listens. Confirm with `netstat` that `0.0.0.0:8080`
  appears before concluding anything.

- **Windows Firewall blocks inbound by default**, especially with the network
  classified as Public. Allow 8080 and 8001, scoped to the local subnet:

  ```powershell
  New-NetFirewallRule -DisplayName "PABEL-LAN" -Direction Inbound -Protocol TCP `
    -LocalPort 8080,8001 -Action Allow -Profile Any -RemoteAddress 192.168.1.0/24
  ```

Do **not** expose 5432: only the `mcp-server` container talks to the database,
over the compose network. And **8766 needs nothing** — it is the browser-login
callback on the client's *own* loopback, which is why the realm registers
`http://127.0.0.1:8766/callback`.

Two more things that bite in this topology. Tokens carry `iat`/`exp`, so
**clocks more than a few minutes apart** cause failures that look like
anything but a clock problem. And all of this is **plain HTTP**: the bearer
token and the installation secret cross the network in the clear, which is
acceptable on a trusted LAN for a test and nowhere else.

A quick way to tell a network problem from a PABEL one: ask the server's
Keycloak what issuer it advertises, from the client machine.

```bash
curl http://192.168.1.27:8080/realms/pabel/.well-known/openid-configuration
```

A timeout means the ports are not reachable yet. A reply whose `issuer` does
not match `KEYCLOAK_ISSUER_URL` means point 2 is still open.

# Verifying it works

`demo/` holds the encrypted fixtures and its own [README](demo/README.md),
which covers what each file contains and — the part that catches everyone —
that they only decrypt under the authority they were encrypted with.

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
python admin.py teardown --yes                   # destroy everything, authority included
```

## Running the tests

```bash
pip install -e "./connector[test,pdf]"
pytest connector -q
pip install -r server/requirements.txt -r server/requirements-dev.txt
cd server && pytest tests -q
```

Neither suite needs a container, a database or an OpenABE binary. CI runs both
on Linux and Windows (`.github/workflows/tests.yml`); Windows is in the matrix
because this project's worst bug was a line-ending difference between the two.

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

**`teardown` deletes the ABE authority.** That is correct for a real
deployment, where leaving a master secret key behind would be the mistake, and
wrong for anything holding documents you want to keep. Back the pair up first.

**Re-running `bootstrap` will not rebuild the authority, on purpose** — see
above.

**Detection is by `.abe` extension first, folder name second.** The extension
check is what protects a document wherever it sits. A path segment named
`documents` or `demo` is also caught, so that *enumerating* a known document
folder cannot be used to probe it; `demos/`, `demo-notes/` and the bare word
pass through, since this hook installs machine-wide and false positives there
cost more than the net gains.

**An agent's account of what it did is not evidence.** The record is
`server/state/audit.jsonl`. A transcript can describe a decryption that never
happened; the audit trail cannot.

# License, attribution and third-party code

PABEL is licensed under the **Apache License 2.0** (see `LICENSE`).
Copyright 2026 Claudio Lucisano.

Use it, modify it, deploy it commercially. What the license asks in return,
if you redistribute it or a derivative work: ship a copy of the license,
mark the files you changed, keep the copyright and attribution notices that
are already in the source, and reproduce the contents of `NOTICE` wherever
your distribution puts its third-party notices.

## How to cite

PABEL is a thesis project. If you build on it or describe it, cite the thesis
as well as the repository - `CITATION.cff` has the machine-readable form, and
GitHub renders it as "Cite this repository" on the project page.

## Third-party licenses

Run-time dependencies, none of which constrain the license above:

| Component | License |
|---|---|
| `mcp`, `PyJWT`, `anyio`, `tomlkit` | MIT |
| `requests` | Apache-2.0 |
| `cryptography` | Apache-2.0 OR BSD-3-Clause |
| `psycopg[binary]` | LGPL-3.0-only |
| Keycloak, PostgreSQL (container images) | Apache-2.0, PostgreSQL |

`psycopg` is used as an unmodified library installed from PyPI, which is what
keeps its LGPL confined to itself. Vendoring or patching it would change that.

**OpenABE is AGPL-3.0-or-later, and that matters for anyone deploying this.**
Copyright (c) 2020 Zeutro LLC. PABEL contains no OpenABE code and links against
nothing: `server/abe.py` runs the `oabe_*` command-line tools as separate
processes, located through `PATH` or `OPENABE_BIN_DIR`, exchanging OpenABE's own
documented file formats. That process boundary is why this project can carry a
different license. It is not a loophole for the deployer, though:
`server/Dockerfile` builds OpenABE from the fork at
<https://github.com/Claudiocli/openabe>, which stays AGPL-3.0, so publishing
that image means distributing AGPL software - offer the fork's source, keep
Zeutro's copyright, include the AGPL text. Zeutro's own terms also require a
commercial license for commercial activity that does not comply with the AGPL.
Settle that question before productizing PABEL; the Apache license here does
not answer it for you.

**PyMuPDF is AGPL-3.0 or an Artifex commercial license.** It is deliberately an
optional extra (`pip install pabel-connector[pdf]`), needed only to rebuild a
protected PDF into a readable one; a read works without it. Installing that
extra is what creates an AGPL-covered combination, on the machine that installs
it. `pypdf` (BSD-3-Clause) covers the same page-composition need if you want
the question gone entirely.
