"""Generates the exact `managed-settings.json`/`managed-mcp.json` content an
admin deploys to a managed machine - built from this package's own
`installers.base`/`installers.claude_code` source of truth (the same
`hook_command()`/`mcp_server_command()` calls `install()` itself uses), not
hand-typed JSON that could silently drift from what the hook/MCP
registration actually expect after a future change here.

Deployment targets, both machine-wide and admin-only:
`HKLM\\SOFTWARE\\Policies\\ClaudeCode\\Settings` (a string value holding the
settings JSON) or `C:\\Program Files\\ClaudeCode\\managed-settings.json`, plus
`C:\\Program Files\\ClaudeCode\\managed-mcp.json`, which cannot be delivered
through the admin-console channel at all.

The failure mode to verify against: invalid JSON makes Claude Code ignore the
*entire* managed layer silently, falling back to the user's own settings with
no error - enforcement disappears while appearing to work. Check `/status`
inside Claude Code for the managed source after every deployment.

This module only ever *generates* file content, in the current working
directory or wherever `--out-dir` points - it never writes to a registry
key or to `C:\\Program Files\\ClaudeCode\\`. Those are machine-wide,
admin-only destinations reachable only with elevated privileges, on
whichever machine is actually being managed (not necessarily this one) -
deliberately left as a manual step the admin runs themselves (see
`deploy/Deploy-ManagedSettings.ps1`), the same "admin action, run locally,
never automated" split `server/agents_admin.py` already draws for
installation credentials.

Claude Code only - it is the only agent with a confirmed managed-settings
mechanism at all. VS Code's analogous "Copilot managed settings" channel is
confirmed to exist but not confirmed to cover hooks specifically, so nothing
is generated for it rather than guessing.
"""

import sys

from .installers import base, claude_code

DEFAULT_SERVER_URL = "${PABEL_SERVER_URL}"
"""Matches `.mcp.json`'s own existing convention (see claude_code.install) -
expands from each managed machine's own environment, so no PABEL secret or
per-deployment value needs to live in a file every user on the machine can
read."""


def _resolve_python_path(python_path: str = None) -> str:
    """`sys.executable` (this interpreter) is correct for a single
    developer's own `pabel-connector install`, but almost certainly wrong
    for a fleet-wide managed-settings deployment: a per-developer venv path
    does not exist on the other machines. Passing `python_path` explicitly is
    the normal case for real deployment; the default is only a convenience
    for previewing the shape of the output, not a value to actually ship."""
    return python_path or sys.executable


def generate_managed_settings(python_path: str = None) -> dict:
    """The full `managed-settings.json` content: `allowManagedHooksOnly` +
    `allowManagedPermissionRulesOnly`, plus one nested hook entry per key in
    `installers.claude_code.HOOK_KEYS` (currently PreToolUse + SessionEnd) -
    whatever that list contains, not a value hardcoded here twice."""
    resolved = _resolve_python_path(python_path)
    hooks = {}
    for key in claude_code.HOOK_KEYS:
        event = "SessionEnd" if key.endswith(":session-end") else "PreToolUse"
        command = base.hook_command(key).replace(f'"{sys.executable}"', f'"{resolved}"')
        hooks.setdefault(event, []).append({
            "hooks": [{
                "type": "command",
                "command": command,
                "timeout": base.HOOK_TIMEOUT_SECONDS,
            }]
        })
    return {
        "allowManagedHooksOnly": True,
        "allowManagedPermissionRulesOnly": True,
        "hooks": hooks,
    }


def generate_managed_mcp(python_path: str = None, server_url: str = DEFAULT_SERVER_URL) -> dict:
    """The full `managed-mcp.json` content, exclusive-control mode - pins
    exactly the two servers `claude_code.install()` itself would have
    registered (`pabel`/`pabel-connector`), same reasoning as
    `generate_managed_settings` above. Deliberately does NOT use the softer
    `allowedMcpServers` allowlist shape: that one has a confirmed CLI-flag
    bypass (`claude --mcp-config ./other.json --allowedTools "mcp__x__*"`
    loads an unapproved server anyway), closed upstream as "not planned"
    rather than queued for a fix - `anthropics/claude-code#31508`. Exclusive
    control mode is confirmed unaffected."""
    resolved = _resolve_python_path(python_path)
    command, *args = base.mcp_server_command(claude_code.name)
    command = resolved if command == sys.executable else command
    return {
        "mcpServers": {
            "pabel": {"type": "http", "url": server_url},
            "pabel-connector": {"type": "stdio", "command": command, "args": args},
        }
    }
