# Coverage matrix

The current state of every agent this package targets, as of 2026-10-01.
This file is the current-state reference, not the story; the dated history of
how each row got here (bugs found, live tests) is no longer kept in the
repository.

## What PABEL identifies, and what it does not

Three things get called "the agent" in conversation, and only one of them is
what this package authenticates. Keeping them apart is what makes the table
below readable.

- **Harness** - the agent product that owns the tool-call loop and decides
  whether a file read happens: Claude Code, opencode, Codex CLI, Continue.
  This is what PABEL identifies. Each *installation* of a harness holds its
  own Keycloak client_credentials credential, verified fresh on every call
  (`core.resolve_agent()`), and contributes an attribute such as
  `agent_claude_code` to the ABE key. Whether a harness can enforce anything
  is a property of this layer: it is the harness that does or does not offer
  a hook.
- **Surface** - where that harness runs: a terminal, a VS Code extension, a
  desktop app. It changes config file paths, and nothing else. The same
  harness on two surfaces is still one harness, with one credential.
- **Model** - what reasons inside: Opus, Sonnet, GPT, whatever the harness
  is pointed at. **PABEL never sees it, never verifies it, and nothing in a
  policy can name it.** Swapping the model changes no decision this system
  makes.

That last point is the one worth stating out loud in a review: a policy
clause `agent_claude_code` is satisfied by a Claude Code installation whether
Opus or Sonnet is reasoning inside it, and is *not* satisfied by some other
harness driving the very same model. The unit of trust is the installed
product plus the person using it - never the model.

The consequence for this table: enforcement capability is a per-harness fact
and belongs in the first table; the model is a property of a particular test
run and belongs in the second, where it is mostly blank precisely because
nothing depends on it.

## Legend

- **VERIFIED** - confirmed end-to-end against a real install: a direct read
  blocked, and the relayed result observed reaching the model.
- **UNRELIABLE** - the hook exists and has relayed correctly at least once,
  but does not fire dependably enough to build a workflow on. Confidentiality
  is unaffected (the ciphertext is still ciphertext); what cannot be relied
  on is the interception.
- **UNVERIFIED** - built to current vendor docs, never tried live.
- **DEGRADED** - a real vendor limitation caps it regardless of testing.
- **MCP-ONLY** - MCP tool registration exists, but no hook or interception
  mechanism is confirmed to exist for this product at all - zero enforcement.
- **NO ADAPTER** - no enforcement and no install action either; the
  installer module for each says why.

Column notes: **blocking channel** is how a denial travels back - a
structured JSON field the model reads, or an OS-level signal with a
human-only log. **Content channel** is where the relayed, decrypted text
actually lands: in the model's context, folded into a deny reason, or nowhere
the model sees. **`--global`** is whether `install <agent> --global` writes
to a *confirmed* user-level location (`installers/base.py:global_config_path()`);
never guessed - a harness without one is rejected with an error rather than a
wrong path.

## Enforcement capability, per harness

| Harness | Status | Hook config (project) | `--global` | Blocking channel | Content channel | Direct MCP tools |
|---|---|---|---|---|---|---|
| **Claude Code** | VERIFIED | `.claude/settings.json` (nested) | `~/.claude/settings.json` | `hookSpecificOutput.permissionDecision` | `additionalContext` (confirmed delivered) | Yes (`.mcp.json`) |
| **opencode** | **VERIFIED** | `.opencode/plugins/pabel.js` (a JS bridge, not a config entry) + `opencode.json` for MCP | `~/.config/opencode/plugins/pabel.js` + `~/.config/opencode/opencode.json` | `throw` from `tool.execute.before` (no allow/deny field exists) | Folded into the thrown message - **confirmed delivered to the model** | Yes (`opencode.json`) |
| **GitHub Copilot (in VS Code)** | **UNRELIABLE** | `.github/hooks/pabel.json` | Not supported (no confirmed location) | `hookSpecificOutput.permissionDecision` | `additionalContext` | Yes (`.vscode/mcp.json`) |
| **GitHub Copilot CLI** | UNVERIFIED | `.github/hooks/pabel-copilot-cli.json` | `~/.copilot/hooks/pabel-copilot-cli.json` | `hookSpecificOutput.permissionDecision` | Folded into `permissionDecisionReason` (vendor bug: `additionalContext` unreliable, #2585/#2980) | Not wired yet |
| **Cursor** | UNVERIFIED | `.cursor/hooks.json` | `~/.cursor/hooks.json` | `{"permission": "allow"\|"deny"\|"ask"}` | `agent_message` (its only channel) | Not wired yet |
| **Windsurf/Cascade** | DEGRADED | `.windsurf/hooks.json` | `~/.codeium/windsurf/hooks.json` (different shape - not `~/.windsurf/`) | Exit code 2 + stderr (no JSON channel at all) | stderr → human-visible Cascade log **only** - confirmed never reaches the model | Not wired yet |
| **OpenAI Codex CLI** | MCP-ONLY | `~/.codex/config.toml` (shared with ChatGPT desktop, no project-scoped variant) | `~/.codex/config.toml` (global only) | - (no hook on Windows; experimental elsewhere) | - | Yes (no hook underneath) |
| **ChatGPT desktop app** | MCP-ONLY | `~/.codex/config.toml` (same file as Codex CLI above) | `~/.codex/config.toml` (global only) | - (no hook exists) | - | Yes (no hook underneath) |
| **Cline** | NO ADAPTER | - | - | - | - | - |
| **Continue.dev** | NO ADAPTER | - | - | - | - | - |

## Verification evidence

What was actually observed, and on what. "Audited" counts come from the
deployed server's own audit trail, not from a test harness - a row with
activity there is a row that really authenticated, really resolved an
installation, and really decrypted.

| Harness | Surface tested | Model in that test | Live-verified | Audited activity |
|---|---|---|---|---|
| **Claude Code** | VS Code extension | Claude Sonnet 5 | **Yes** - full session: read/write/Bash/grep against the real deployed server | 35 `read_document`, latest 2026-09-25 |
| **opencode** | own terminal client | not recorded | **Yes, 2026-09** - direct `.abe` read blocked, and the relayed sections confirmed reaching the model | 10 `read_document` + 1 `local_deny:DENY_AMBIGUOUS`, latest 2026-09-28 |
| **GitHub Copilot (in VS Code)** | VS Code extension | not recorded | **Partly, 2026-08-03** - one controlled run did block, auto-login, relay and render the correct per-user `[ACCESS DENIED]`. Later use could not get the hook to fire dependably, so the workflow could not be enforced through it | 2 `read_document`, 2026-08-03 |
| **ChatGPT desktop app** | desktop app | GPT (version not recorded) | **Partly, 2026-08-06** - real `read_document` through the chat's own MCP tool, real login, correct per-section enforcement (2 of 3 sections denied: the policy required `agent_claude_code`, which this installation's attributes do not include). Confirms the MCP-tool path; cannot verify blocking, since no hook exists | 2 `read_document`, 2026-09-08 |
| **OpenAI Codex CLI** | VS Code extension and own CLI | GPT (version not recorded) | No - exercised early, before the adapter was withdrawn | 1 each of `whoami`/`read_document`/`list_documents`, 2026-07-29 |
| Cursor, Copilot CLI, Windsurf, Cline, Continue.dev | - | - | No | none |

The model column is blank for most rows because nothing was ever pinned to
it: the same enforcement held across every model these harnesses were
pointed at, which is the expected result given that no part of the system
reads it. It is recorded where known only so a reviewer can see the claim
was not tested against a single model.

## Per-agent open questions

Only what doesn't fit a cell above.

- **Claude Code** - none open; this is the reference implementation.
- **opencode** - promoted from UNVERIFIED on 2026-09-28. The upstream
  question this row carried for a month - whether a message thrown from
  `tool.execute.before` reaches the model rather than only the human - is
  answered yes, observed live. Note what remains specific to this harness:
  it is the only one for which this package ships **executable JavaScript**
  (`plugins/opencode/pabel.js`), because opencode loads plugins as modules
  into its own runtime instead of invoking an external command from a config
  file. That bridge holds no policy of its own and fails closed; it is
  protected by `DENY_CONFIG_TAMPER` like any other hook config, since
  rewriting it would replace enforcement wholesale without touching a
  credential. Re-weigh it if it ever starts growing logic.
- **GitHub Copilot (in VS Code)** - downgraded from VERIFIED on 2026-10-01,
  not because the August run was wrong but because it did not generalise:
  the hook could not be made to fire dependably in ordinary use. Worth
  re-testing against current VS Code, since the hook surface itself is
  young - and note that the exact tool name for a plain file *read* is still
  unconfirmed (no official source names one), as is whether `mcp_target`'s
  naming matches Claude Code's `mcp__<server>__<tool>`. Neither blocks the
  relay path, which did work when the hook fired.
- **GitHub Copilot CLI** - tool-name assumptions (`Write`/`Edit`/`Bash`) are
  borrowed from Claude Code, unconfirmed for this product specifically.
- **Cursor** - no pre-write-block hook exists (accepted: `core/decide.py`'s
  `DENY_MUTATING` already covers writes at the shared-core level regardless
  of which hook fired); `mcp_target` is inferred heuristically from known
  tool names, since no explicit MCP-server-name field was found in its
  `beforeMCPExecution` payload - a real fragility if another MCP server ever
  exposes a same-named tool.
- **Windsurf** - unconfirmed whether Windows specifically needs the command
  under a documented `"powershell"` per-hook field instead of (or as well
  as) `"command"`; this package writes only `"command"` today. The
  content-channel ceiling itself is not an open question - it is confirmed,
  permanent, and DEGRADED reflects that.
- **Codex CLI / ChatGPT desktop app** - confirmed via OpenAI's own docs that
  both share one `~/.codex/config.toml`; installers register distinct
  per-product MCP server names so one product's install cannot silently
  overwrite the other's (`installers/codex_family.py`). Codex CLI's hooks
  feature is documented as experimental, disabled by default and **not
  available on Windows**; the desktop app has no interception mechanism on
  any platform. Both get `whoami`/`read_document`/`materialize_document` as
  directly callable tools, and an informational Skill - guidance, not a gate.
- **Cline / Continue.dev** - neither has any adapter or install action.
  Cline's hooks are a JS/TS plugin SDK and are macOS/Linux-only; Continue has
  no pre-tool-use hook primitive at all, only a static allow/ask/disable
  policy that cannot substitute a blocked call's content. Each installer
  module carries the full reasoning.
